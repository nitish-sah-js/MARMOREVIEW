"""Fine-tune the room labeller on customers' surface fixes (export_training.py output).

What it does:
1. Reads the exported dataset (samples with a corrected label map, labels_fixed.png)
   and holds some rooms back for validation (never trained on).
2. Scores the current model on those rooms (the app's own `labels.label` path).
3. Trains the model, starting from its current weights. The model keeps its ADE20K
   classes: the loss is taken on the 6 codes the app folds them into, following the app's
   own rule (`code_loss`), so the result plugs into the app unchanged. Pixels marked 255 are ignored; pixels near
   a surface's edge weigh `--edge-weight` times more. By default the image backbone is
   frozen (fits a 6 GB GPU, overfits less on a few hundred photos); --no-freeze trains it.
4. Saves the model (and OneFormer's tokenizer) to <out>, loads it back exactly as the
   server would, scores it on the same rooms and writes report.json.

    cd backend
    .venv/Scripts/python scripts/export_training.py --finished --out storage/datasets/latest
    .venv/Scripts/python scripts/finetune_labeler.py storage/datasets/latest

On another machine: docs/train-on-another-gpu.md.

Both holdout files (`HOLDOUT_FILES`: the benchmark's and the test kitchens', `--holdout`) are
read here too: a sample of one of their rooms is never trained on, even in a dataset exported
without `--exclude-rooms`, because those rooms judge the result (`scripts/benchmark.py --split
holdout` / `--split countertop`). New kitchens are not trained on at all before the test
kitchens are drawn (`scripts/split_countertop.py`).

Then try it: set MARBLE_LABEL_MODEL=<out> and restart the server (the folder name keeps
the model family, which picks the labeller class). Unset it to go back. Use the new model
only if report.json shows it better than the base on the held-out rooms, and
`scripts/benchmark.py --gate` passes it (the old and the new model, each run with `--split
countertop` and `--split holdout`) for the whole scan: a fix can correct what the steps after the label model did, so a
better label map does not have to make a better scan.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
import zlib
from pathlib import Path

import cv2
import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from app.pipeline import labels as L  # noqa: E402

IGNORE = 255
HOLDOUT_FILE = BACKEND / "scripts" / "benchmark_holdout.json"
# The second is written by scripts/split_countertop.py when the test kitchens are drawn.
HOLDOUT_FILES = (HOLDOUT_FILE, BACKEND / "scripts" / "countertop_holdout.json")
KIND_CODES = {"floor": L.FLOOR, "wall": L.WALL, "countertop": L.COUNTERTOP}
# The image backbone of OneFormer / Mask2Former (Swin).
BACKBONE_PREFIXES = ("model.pixel_level_module.encoder.",)


# ------------------------------------------------------------------ data

def _read(p: Path, flags=cv2.IMREAD_COLOR) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(p, np.uint8), flags)
    if img is None:
        raise FileNotFoundError(p)
    return img


def load_samples(dataset: Path) -> list[dict]:
    """Manifest rows that have a corrected label map, with their folder as `dir`."""
    out = []
    for line in (dataset / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        d = dataset / row["sample"]
        if row.get("has_labels") and (d / "labels_fixed.png").exists() and (d / "image.jpg").exists():
            out.append({**row, "dir": d})
    return out


def _rooms_of(paths, key: str) -> set[str]:
    """The room ids under `key` of the holdout files that exist (one path, or several)."""
    paths = [paths] if isinstance(paths, (str, Path)) else paths
    return {r for p in map(Path, paths) if p.exists() for r in json.loads(p.read_text(encoding="utf-8")).get(key, [])}


def without_holdout(samples: list[dict], paths=HOLDOUT_FILES) -> list[dict]:
    """The samples whose room is in none of the holdout files."""
    held = _rooms_of(paths, "holdout")
    return [s for s in samples if s["room_id"] not in held]


def refuse_undrawn_kitchens(samples: list[dict], paths) -> None:
    """New kitchens are trained on only once the test kitchens are drawn from them: drawn
    afterwards, the test would hold rooms the model has learned."""
    if all(Path(p).exists() for p in paths):
        return
    known = _rooms_of(paths, "rooms")
    new = sorted({s["room_id"] for s in samples if s["kind"] == "room" and s["room_id"] not in known
                  and s.get("truth_px", {}).get("countertop", 0) > 0})
    if new:
        sys.exit(f"{len(new)} new kitchen(s) in the dataset ({', '.join(new[:3])}...) and no test kitchens drawn: "
                 "run scripts/split_countertop.py first (once, when all the photos are in)")


def kitchen_groups(paths) -> list[list[str]]:
    """The photos of one kitchen, as named when the test kitchens were drawn (`groups` of the
    holdout files that exist)."""
    return [g for p in map(Path, paths) if p.exists()
            for g in json.loads(p.read_text(encoding="utf-8")).get("groups", [])]


def split(samples: list[dict], val_pct: float, groups=()) -> tuple[list[dict], list[dict]]:
    """By room (a room's fixes never sit on both sides), and by kitchen where `groups` names
    the rooms that show one; deterministic; at least one validation room when there are two
    or more kitchens."""
    kitchen = {r: min(g) for g in groups for r in g}
    rooms: dict[str, set[str]] = {}
    for s in samples:
        rooms.setdefault(kitchen.get(s["room_id"], s["room_id"]), set()).add(s["room_id"])
    want = max(1, math.ceil(sum(map(len, rooms.values())) * val_pct / 100))
    val_rooms: set[str] = set()
    for k in sorted(rooms, key=lambda r: zlib.crc32(r.encode()))[:-1]:  # one kitchen at least is trained on
        if len(val_rooms) >= want:
            break
        val_rooms |= rooms[k]
    return [s for s in samples if s["room_id"] not in val_rooms], [s for s in samples if s["room_id"] in val_rooms]


def edge_band(target: np.ndarray, px: int) -> np.ndarray:
    """Pixels within `px` of a boundary between two known codes (255 = unknown, no edge)."""
    t = target.astype(np.int16)
    known = target != IGNORE
    edge = np.zeros(target.shape, bool)
    for a, b in ((np.s_[:, 1:], np.s_[:, :-1]), (np.s_[1:, :], np.s_[:-1, :])):
        diff = (t[a] != t[b]) & known[a] & known[b]
        edge[a] |= diff
        edge[b] |= diff
    if px <= 0 or not edge.any():
        return edge
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(edge.astype(np.uint8), k) > 0


def training_crop(img: np.ndarray, target: np.ndarray, crop: int, rng: np.random.Generator,
                  edge_px: int, edge_weight: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Normalised CHW image, target codes and per-pixel loss weight of one random crop,
    at about the scale the app labels at (short side INPUT_SHORT_SIDE, +-25 %)."""
    h, w = target.shape
    s = L.INPUT_SHORT_SIDE / min(h, w) * rng.uniform(0.8, 1.25)
    nh, nw = max(1, round(h * s)), max(1, round(w * s))
    img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    target = cv2.resize(target, (nw, nh), interpolation=cv2.INTER_NEAREST)
    ph, pw = max(0, crop - nh), max(0, crop - nw)
    if ph or pw:
        img = cv2.copyMakeBorder(img, 0, ph, 0, pw, cv2.BORDER_CONSTANT, value=0)
        target = cv2.copyMakeBorder(target, 0, ph, 0, pw, cv2.BORDER_CONSTANT, value=IGNORE)
    y = int(rng.integers(0, target.shape[0] - crop + 1))
    x = int(rng.integers(0, target.shape[1] - crop + 1))
    img, target = img[y:y + crop, x:x + crop], target[y:y + crop, x:x + crop]
    if rng.random() < 0.5:
        img, target = img[:, ::-1], target[:, ::-1]
    img = np.clip(img.astype(np.float32) * rng.uniform(0.8, 1.2) + rng.uniform(-20, 20), 0, 255)
    weight = np.where(edge_band(target, edge_px), edge_weight, 1.0).astype(np.float32)
    weight[target == IGNORE] = 0
    rgb = cv2.cvtColor(img.astype(np.uint8), cv2.COLOR_BGR2RGB)
    x_arr = ((rgb.astype(np.float32) / 255 - L._MEAN) / L._STD).transpose(2, 0, 1)
    return np.ascontiguousarray(x_arr), np.ascontiguousarray(target), weight


# ------------------------------------------------------------------ metrics

def _iou(pred: np.ndarray, target: np.ndarray, code: int) -> float:
    valid = target != IGNORE
    p, t = (pred == code) & valid, (target == code) & valid
    return float((p & t).sum() / max((p | t).sum(), 1))


def sample_metrics(pred: np.ndarray, target: np.ndarray, code: int | None, edge_px: int = 6) -> dict:
    """Accuracy on the known pixels, IoU of the fixed surface's code (`code` None, a finished
    room: the mean over the surfaces it has), accuracy near edges, and the countertop's IoU
    where there is one."""
    valid = target != IGNORE
    right = pred == target
    band = edge_band(target, edge_px) & valid
    codes = [code] if code is not None else [c for c in KIND_CODES.values() if (target == c).any()]
    return {
        "pixel_acc": float(right[valid].mean()) if valid.any() else float("nan"),
        "surface_iou": float(np.mean([_iou(pred, target, c) for c in codes])) if codes else float("nan"),
        "edge_acc": float(right[band].mean()) if band.any() else float("nan"),
        "countertop_iou": _iou(pred, target, L.COUNTERTOP) if (target == L.COUNTERTOP).any() else float("nan"),
    }


def evaluate(labeler, samples: list[dict]) -> dict:
    per = []
    for s in samples:
        img = _read(s["dir"] / "image.jpg")
        target = _read(s["dir"] / "labels_fixed.png", cv2.IMREAD_GRAYSCALE)
        per.append(sample_metrics(labeler.label(img), target, KIND_CODES.get(s["kind"])))  # "room": None
    out = {}
    for k in ("pixel_acc", "surface_iou", "edge_acc", "countertop_iou"):
        known = [m[k] for m in per if not math.isnan(m[k])]
        out[k] = float(np.mean(known)) if known else float("nan")
    return out


def better(base: dict, tuned: dict) -> bool:
    """Whether the tuned model did better on the validation rooms: the countertop's IoU rose
    (without a countertop there: the accuracy near edges), and the pixels did not get worse."""
    k = "edge_acc" if math.isnan(base["countertop_iou"]) else "countertop_iou"
    return tuned[k] > base[k] and tuned["pixel_acc"] >= base["pixel_acc"] - 0.005


# ------------------------------------------------------------------ training

def query_logits(lab, x):
    """The class and mask logits of the labeller's queries for a batch of images."""
    kw = {}
    if getattr(lab, "task_inputs", None) is not None:  # OneFormer: the task's text, once per image
        kw["task_inputs"] = lab.task_inputs.to(x.device).expand(x.shape[0], -1)
    out = lab.model(pixel_values=x, **kw)
    return out.class_queries_logits, out.masks_queries_logits


def soft_top1_scores(class_logits, mask_logits, lut: np.ndarray, beta: float = 4.0):
    """The app's "top1" code scores (`labels.query_code_scores`) with its hard choice made
    smooth: a query votes for each class's code in proportion to p^beta, not only for its best
    class. The larger `beta`, the closer to the app's rule; at any finite one there is a slope
    from "cabinet" to "counter" to learn along."""
    import torch

    p = class_logits.float().softmax(-1)[..., :-1].clamp_min(1e-8)  # (B, Q, C)
    codes = torch.as_tensor(np.asarray(lut)[: p.shape[-1]].astype(np.int64), device=p.device)
    is_obj = codes == L.OBJECT
    obj_mass = (p * is_obj).sum(-1, keepdim=True)  # an object class votes with the whole object mass
    votes = (beta * p.log()).softmax(-1) * torch.where(is_obj, obj_mass, p)
    per_code = torch.zeros((*p.shape[:2], L.OBJECT + 1), device=p.device).index_add_(2, codes, votes)
    return torch.einsum("bqk,bqhw->bkhw", per_code, mask_logits.float().sigmoid())


def code_loss(class_logits, mask_logits, lut: np.ndarray, target, weight, rule: str):
    """Weighted NLL of the target codes, upsampled to the target's size, under the app's
    folding `rule`. "sum": the classes of a code added up. "top1": the mean of the sum's and
    the smooth top1's (`soft_top1_scores`). The app's hard rule alone gives a missed
    countertop nothing to learn from (its score there is 0 while every query prefers
    "cabinet"); the sum alone does not ask for the best class to be the countertop's."""
    import torch.nn.functional as F

    def nll(scores):
        codes = F.interpolate(scores, size=target.shape[-2:], mode="bilinear", align_corners=False)
        logp = (codes / codes.sum(1, keepdim=True).clamp_min(1e-6)).clamp_min(1e-6).log()
        per_px = -logp.gather(1, target.long().clamp(max=L.OBJECT)[:, None])[:, 0]
        return (per_px * weight).sum() / weight.sum().clamp_min(1.0)

    summed = nll(L.code_scores(L.semantic_scores(class_logits, mask_logits), lut))
    if rule != "top1":
        return summed
    return (summed + nll(soft_top1_scores(class_logits, mask_logits, lut))) / 2


def _trainable(model_id: str, device):
    """The model as the app builds it (its `_load` and `_scores`), in float32 for training."""
    import torch

    cls = L.labeler_class(model_id)
    lab = cls.__new__(cls)
    lab.torch = torch
    lab.model = lab._load(model_id, torch.float32).to(device)
    return cls, lab


def train(lab, samples: list[dict], a, device, log) -> list[float]:
    import torch

    model = lab.model
    lut = L.class_lut({int(k): v for k, v in model.config.id2label.items()})
    rule = L.folding_rule()
    frozen = 0
    if a.freeze:
        for n, p in model.named_parameters():
            if n.startswith(BACKBONE_PREFIXES):
                p.requires_grad_(False)
                frozen += p.numel()
        if not frozen:
            log("warning: no backbone found to freeze; training the whole model")
    params = [p for p in model.parameters() if p.requires_grad]
    log(f"training {sum(p.numel() for p in params) / 1e6:.1f}M parameters ({frozen / 1e6:.1f}M frozen)")
    model.train()
    for prefix in BACKBONE_PREFIXES if frozen else ():
        try:
            model.get_submodule(prefix.rstrip(".")).eval()  # no dropout / drop-path in the frozen part
        except AttributeError:
            pass

    steps = max(1, math.ceil(len(samples) / a.batch) * a.epochs // a.accum)
    opt = torch.optim.AdamW(params, lr=a.lr, weight_decay=0.01)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda i: min(1.0, (i + 1) / max(1, steps // 20)) * 0.5 * (1 + math.cos(math.pi * min(i, steps) / steps)))
    cuda = device.type == "cuda"
    amp_dtype = torch.bfloat16 if cuda and torch.cuda.is_bf16_supported() else torch.float16
    scaler = torch.amp.GradScaler("cuda", enabled=cuda and amp_dtype == torch.float16)
    rng = np.random.default_rng(a.seed)
    cache = {}
    losses = []
    for epoch in range(1, a.epochs + 1):
        order = rng.permutation(len(samples))
        total, n = 0.0, 0
        opt.zero_grad(set_to_none=True)
        for b, start in enumerate(range(0, len(order), a.batch)):
            xs, ts, ws = [], [], []
            for i in order[start:start + a.batch]:
                s = samples[i]
                if s["sample"] not in cache:
                    cache[s["sample"]] = (_read(s["dir"] / "image.jpg"),
                                          _read(s["dir"] / "labels_fixed.png", cv2.IMREAD_GRAYSCALE))
                x, t, w = training_crop(*cache[s["sample"]], a.crop, rng, a.edge_px, a.edge_weight)
                xs.append(x), ts.append(t), ws.append(w)
            x = torch.from_numpy(np.stack(xs)).to(device)
            t = torch.from_numpy(np.stack(ts)).to(device)
            w = torch.from_numpy(np.stack(ws)).to(device)
            with torch.autocast(device.type, dtype=amp_dtype, enabled=cuda):
                cls, masks = query_logits(lab, x)
            with torch.autocast(device.type, enabled=False):  # the loss in float32
                loss = code_loss(cls, masks, lut, t, w, rule)
            scaler.scale(loss / a.accum).backward()
            if (b + 1) % a.accum == 0 or start + a.batch >= len(order):
                scaler.unscale_(opt)
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                scaler.step(opt)
                scaler.update()
                sched.step()
                opt.zero_grad(set_to_none=True)
            total, n = total + float(loss), n + 1
        losses.append(total / max(n, 1))
        log(f"epoch {epoch}/{a.epochs}: loss {losses[-1]:.4f}")
    model.eval()
    return losses


# ------------------------------------------------------------------ main

def _fmt(m: dict | None) -> str:
    if not m:
        return "-"
    return ", ".join(f"{k} {v:.3f}" for k, v in m.items())


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dataset", type=Path, help="folder written by export_training.py")
    ap.add_argument("--base", default=L.LABEL_MODEL_ID, help="model to start from (default: the app's)")
    ap.add_argument("--out", type=Path, help="output folder (default storage/models/<family>-finetuned-<time>)")
    ap.add_argument("--epochs", type=int, default=10)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--batch", type=int, default=1)
    ap.add_argument("--accum", type=int, default=4, help="batches per optimiser step")
    ap.add_argument("--crop", type=int, default=512, help="training crop side in px (lower it on a CUDA OOM)")
    ap.add_argument("--edge-px", type=int, default=6, help="width of the edge band, px")
    ap.add_argument("--edge-weight", type=float, default=3.0, help="loss weight of edge-band pixels")
    ap.add_argument("--no-freeze", dest="freeze", action="store_false", help="also train the image backbone")
    ap.add_argument("--val-pct", type=float, default=15, help="share of rooms held out")
    ap.add_argument("--min-samples", type=int, default=100, help="refuse to train on fewer (overfits)")
    ap.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--holdout", type=Path, action="append",
                    help="a holdout file, its rooms are never trained on; may be given more than once "
                         "(default: the benchmark's and the test kitchens')")
    a = ap.parse_args(argv)
    a.holdout = a.holdout or list(HOLDOUT_FILES)

    if not a.holdout[0].exists():
        sys.exit(f"no holdout file at {a.holdout[0]}: the benchmark's rooms must stay out of training")
    loaded = load_samples(a.dataset)
    refuse_undrawn_kitchens(loaded, a.holdout)
    import torch

    random.seed(a.seed)
    torch.manual_seed(a.seed)
    device = torch.device("cuda" if a.device == "auto" and torch.cuda.is_available() else
                          (a.device if a.device != "auto" else "cpu"))
    try:
        family = L.labeler_class(a.base).name
    except ValueError as e:
        sys.exit(str(e))
    out = a.out or BACKEND / "storage" / "models" / f"{family}-finetuned-{time.strftime('%Y%m%d-%H%M%S')}"
    if family not in out.name.lower():
        sys.exit(f"the output folder name must contain '{family}' (the app picks the model class by name)")
    out.mkdir(parents=True, exist_ok=True)
    log_f = open(out / "train.log", "a", encoding="utf-8")

    def log(msg: str) -> None:
        print(msg, flush=True)
        log_f.write(msg + "\n")

    samples = without_holdout(loaded, a.holdout)
    if len(samples) < len(loaded):
        log(f"left out {len(loaded) - len(samples)} sample(s) of the holdout rooms "
            f"({', '.join(p.name for p in a.holdout if p.exists())})")
    train_s, val_s = split(samples, a.val_pct, kitchen_groups(a.holdout))
    log(f"{len(samples)} samples: {len(train_s)} train, {len(val_s)} validation "
        f"({len({s['room_id'] for s in val_s})} held-out rooms); base {a.base}; device {device}")
    if len(samples) < a.min_samples:
        sys.exit(f"only {len(samples)} samples (< --min-samples {a.min_samples}): collect more fixes first")
    if not train_s:
        sys.exit("no training samples")
    if not val_s:
        log("warning: only one room, nothing held out: the scores below can't tell if it helped")

    base_scores = None
    if val_s:
        base = L.labeler_class(a.base)(a.base)
        base_scores = evaluate(base, val_s)
        del base
        torch.cuda.empty_cache()
        log(f"base on held-out rooms:  {_fmt(base_scores)}")

    _, lab = _trainable(a.base, device)
    try:
        losses = train(lab, train_s, a, device, log)
    except torch.cuda.OutOfMemoryError:
        sys.exit("CUDA out of memory: try a smaller --crop (e.g. 384) or keep the backbone frozen")
    lab.model.save_pretrained(out)
    if family == "oneformer":
        from transformers import AutoTokenizer

        AutoTokenizer.from_pretrained(a.base).save_pretrained(out)
    del lab
    torch.cuda.empty_cache()

    tuned_scores = None
    tuned = L.labeler_class(str(out))(str(out))  # loaded as the server will load it
    if val_s:
        tuned_scores = evaluate(tuned, val_s)
        log(f"tuned on held-out rooms: {_fmt(tuned_scores)}")
    report = {"base": a.base, "out": str(out), "samples": len(samples), "train": len(train_s),
              "validation": len(val_s), "losses": losses, "base_scores": base_scores,
              "tuned_scores": tuned_scores,
              "args": {k: v if v is None or isinstance(v, (bool, int, float, str)) else str(v)
                       for k, v in vars(a).items()}}
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    if base_scores and tuned_scores:
        log("better than the base: judge it (scripts/benchmark.py --gate)" if better(base_scores, tuned_scores)
            else "NOT better than the base on held-out rooms: don't use it")
    log(f"model saved to {out}\nto try it: set MARBLE_LABEL_MODEL={out} and restart the server")
    log_f.close()
    return report


if __name__ == "__main__":
    main()
