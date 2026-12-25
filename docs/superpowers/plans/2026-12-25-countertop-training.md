# Countertop Training Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status (2026-12-25):** Tasks 1 to 5 are built, reviewed and fixed. The training on Nitish's ~100 kitchens is still to do, on another PC's GPU (Nitish's decision): `docs/train-on-another-gpu.md` is the way, step by step.

**Goal:** Turn hand-corrected rooms into a clean dataset, fine-tune the label model on it, and decide with fixed rules whether the app may use the result.

**Architecture:** Rooms saved with *This room is correct* (`storage/benchmark/rooms/`) become one training sample each. A test set of kitchens is drawn once into a file that the export, the fine-tune and the benchmark all read. The fine-tune's loss follows the app's "top1" rule in a smooth form, and the benchmark gets a pass / fail gate.

**Tech Stack:** Python 3.12, PyTorch, transformers (OneFormer Swin-L), OpenCV, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-25-countertop-training-design.md` (approved 2026-12-25). Planned against `1a945fa`.

## Global Constraints

- **No git commits or branches** unless Nitish asks: the usual commit steps are left out on purpose.
- Nothing under `backend/app/` changes. All code is in `backend/scripts/` and `backend/tests/`.
- `scripts/benchmark_holdout.json` never changes; its 12 rooms are never trained on.
- Depth points (`geometry.npz`) are never written to a dataset: they are MoGe's output.
- The per-fix export and its tests keep working unchanged.
- Codes: OTHER 0, FLOOR 1, WALL 2, CEILING 3, COUNTERTOP 4, OBJECT 5, ignore 255.
- `read_text` / `write_text` always get `encoding="utf-8"`.
- Customers' photos: datasets and models stay under `backend/storage/` (gitignored).
- Run tests from `backend/` with `.venv/Scripts/python -m pytest -q -p no:warnings <files>`. No GPU work while a server or another test uses the card.

## Review Focus

1. A room fixed again after *This room is correct*: its saved copy is old. Expect it left out and named. (Task 1)
2. A room whose training log is gone: no automatic labels. Expect the person's surfaces kept and everything else ignored, not a crash. (Task 1)
3. Two photos of one kitchen: expect both on the same side of the split. (Task 2)
4. Training on new kitchens before the test set is drawn: expect a refusal that names the command to run. (Task 2)
5. A room that failed to scan in one benchmark run: expect the gate to fail and name it, not skip it. (Task 4)

## Files

| File | Change |
|---|---|
| `backend/scripts/export_training.py` | `--finished`, previews, `--exclude-rooms` given more than once |
| `backend/scripts/split_countertop.py` | new: draws the test kitchens once |
| `backend/scripts/countertop_holdout.json` | written by that script when all photos are in, not in this build |
| `backend/scripts/finetune_labeler.py` | both holdout files, the smooth loss, scores for whole-room samples |
| `backend/scripts/benchmark.py` | `--split countertop`, `--gate A B` |
| `backend/tests/test_countertop_training.py` | new: every test below |
| `README.md`, `CLAUDE.md` | the commands |

---

### Task 1: Export one sample per finished room

**Files:** Modify `backend/scripts/export_training.py`. Test `backend/tests/test_countertop_training.py`.

**Interfaces, produces:**
- `room_labels(auto: np.ndarray | None, truth: dict[str, np.ndarray]) -> np.ndarray` (uint8; `truth` has bool masks `floor`, `wall`, `countertop`)
- `export_finished(storage: Path, out: Path, exclude: set[str] | None = None) -> list[dict]`
- A manifest row: `{"sample": room_id, "room_id", "kind": "room", "has_labels": True, "has_auto": bool, "truth_px": {kind: int}, "source": "finished"}`
- A sample folder: `image.jpg`, `labels_fixed.png`, `labels_auto.png` (when known), `preview.jpg`, `meta.json`

- [ ] **Step 1: Write the failing tests.** The file loads scripts with a `_script(name)` helper, as `tests/test_finetune.py` `_module()` does. A `_finished(storage, room, truth, auto, fingerprint)` helper writes a room as `app/benchmark.py` `freeze` lays it out, plus `training/<room>/auto/labels.png`.

```python
def test_a_finished_room_is_one_label_map():
    auto = np.array([[4, 2, 5, 5, 3, 0]], np.uint8)
    t = {"floor": [[0, 0, 0, 0, 0, 0]], "wall": [[0, 1, 1, 0, 0, 0]], "countertop": [[0, 0, 1, 0, 0, 0]]}
    truth = {k: np.array(v, bool) for k, v in t.items()}
    # left-out countertop -> ignored; wall; countertop over wall and over OBJECT; the rest as scanned
    assert ex.room_labels(auto, truth).tolist() == [[255, 2, 4, 5, 3, 0]]

def test_without_automatic_labels_only_the_persons_surfaces_are_taught():
    # room_labels(None, truth): the truth's codes, 255 everywhere else

def test_a_missed_countertop_is_never_taught_as_something_else(tmp_path):
    # auto calls the whole countertop OBJECT; the room also has wall fixes in training/<room>/fixes
    # -> export_finished gives exactly 1 row, and labels_fixed == 4 on every countertop truth pixel

def test_a_room_fixed_again_after_saving_is_left_out_and_named(tmp_path, capsys):
    # scans/<room>/scan.json whose sha1 differs from meta["scan_fingerprint"]
    # -> no row; the output holds the room id and "Save again"

def test_a_room_without_a_fingerprint_or_a_scan_is_still_exported(tmp_path):
    # fingerprint None (added by the script), and scan.json missing (room deleted): 1 row each

def test_no_depth_leaves_with_the_dataset(tmp_path):
    assert not list(out.rglob("*.npz"))

def test_exclude_rooms_may_be_given_twice(tmp_path):
    # main([... "--finished", "--exclude-rooms", a, "--exclude-rooms", b]) leaves out the rooms of both
```

- [ ] **Step 2: Run them.** Expected: FAIL, `module 'export_training' has no attribute 'room_labels'`.
- [ ] **Step 3: Implement.** `room_labels`: start from `auto` (or all 255), set 255 where `auto` is 1, 2 or 4, then paint floor, wall, countertop in that order. The fingerprint is the sha1 of `scans/<room>/scan.json`, compared only when both it and the meta's value exist. Read only rooms with a `meta.json`. `preview.jpg` is the photo with floor green, wall blue, countertop orange and ignored pixels red at 45 %, longest side 1200 px. `--finished` refuses `--kind` and `--since` (`ap.error`).
- [ ] **Step 4: Run** the new file plus `tests/test_benchmark.py -k export` and `tests/test_api.py -k "export_training or fixed_labels"`. Expected: PASS.
- [ ] **Step 5: Check on the real rooms.** `.venv/Scripts/python scripts/export_training.py --finished --exclude-rooms scripts/benchmark_holdout.json --out storage/datasets/trial-20261225`. Expected: 24 rows, or fewer with each missing room named. Open the previews of `6d5a1b02722a48d3` and `cf4c7cb817204e06`: the whole countertop is orange.

---

### Task 2: The test kitchens, drawn once

**Files:** Create `backend/scripts/split_countertop.py`. Modify `finetune_labeler.py` (`without_holdout`, `--holdout`, `main`) and `benchmark.py` (`SPLITS`, `split_rooms`). Test: same file.

**Interfaces, produces:**
- `split_countertop.missed(auto: np.ndarray | None, countertop: np.ndarray) -> bool`: IoU of `auto == 4` with the truth below 0.6; `None` counts as missed
- `split_countertop.choose(kitchens: dict[str, bool], groups: list[list[str]], size: int, seed: int) -> list[str]` (room id -> missed)
- `countertop_holdout.json`: `{"rule", "created", "seed", "size", "holdout": [...], "rooms": [...], "missed_kitchens": [...], "groups": [...]}`
- CLI: `--size 20 --seed 20261225 --same-kitchen groups.json --out scripts/countertop_holdout.json`
- `finetune_labeler.HOLDOUT_FILES: tuple[Path, ...]` (the old file, the new one)
- `benchmark.COUNTERTOP_HOLDOUT_FILE`; `split_rooms("countertop")` gives its `holdout` list

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_draw_is_repeatable_and_balanced():
    kitchens = {f"k{i:03}": i < 60 for i in range(100)}   # 60 missed, 40 found
    a = sc.choose(kitchens, [], 20, 20261225)
    assert a == sc.choose(kitchens, [], 20, 20261225) and len(a) == 20
    assert sum(kitchens[r] for r in a) == 12

def test_photos_of_one_kitchen_stay_on_one_side():
    # groups [["k000", "k001", "k002"]]: for seeds 0..49 all three are drawn, or none

def test_the_old_benchmark_rooms_are_never_drawn(tmp_path):
    # finished rooms include ids from benchmark_holdout.json's "rooms": none is in "rooms" of the new file

def test_the_split_is_never_drawn_twice(tmp_path):
    # the --out file exists -> SystemExit matching "already drawn"; the file is unchanged

def test_the_fine_tune_leaves_out_both_holdouts(tmp_path):
    # a room from each file is dropped by ft.without_holdout(samples, [old, new]); a single Path still works

def test_new_kitchens_cannot_be_trained_on_before_the_split(tmp_path):
    # a "room" sample with truth_px countertop > 0, not in the old file's "rooms", and no new file
    # -> SystemExit matching "split_countertop.py"

def test_the_benchmark_scores_the_test_kitchens(tmp_path, monkeypatch):
    # split_rooms("countertop") == the file's holdout; without the file: SystemExit "split_countertop.py"
```

- [ ] **Step 2: Run them.** Expected: FAIL, the script does not exist.
- [ ] **Step 3: Implement.** Candidates are finished rooms with countertop truth that are not in the old file's `rooms`. `choose`: put grouped rooms together as one unit (missed if any is), sort and shuffle the units per stratum with `np.random.default_rng(seed)`, and fill each stratum's share (`round(size * stratum / total)`, the rest to the other), skipping a unit that would overshoot. Refuse when `size` is more than a third of the candidates. The "before the split" refusal applies only to rooms outside the old 36, so the trial run in Task 5 works.
- [ ] **Step 4: Run** the new file, `tests/test_benchmark.py` and `tests/test_finetune.py`. Expected: PASS.

---

### Task 3: Train for the decision the app makes

**Files:** Modify `backend/scripts/finetune_labeler.py` (`code_loss`, `train`, `sample_metrics`, `evaluate`, the final verdict). Test: same file.

Why not simply "top1": it gives a countertop pixel a score of zero while every query there prefers "cabinet", so nothing pulls it over. "sum" gives that pull but ignores the best-class rule. The loss is the mean of the two.

**Interfaces, produces:**
- `query_logits(lab, x) -> tuple[Tensor, Tensor]`: class logits (B, Q, C+1) and mask logits (B, Q, h, w) of either family; passes `task_inputs` when `lab` has them
- `soft_top1_scores(class_logits, mask_logits, lut, beta: float = 4.0) -> Tensor` (B, 6, h, w)
- `code_loss(class_logits, mask_logits, lut, target, weight, rule: str) -> Tensor`
- `evaluate(...)` also returns `countertop_iou` (mean over samples that have countertop; NaN with none)

- [ ] **Step 1: Write the failing tests.**

```python
def test_the_smooth_rule_becomes_the_apps_rule():
    # random logits, seed 0, 5 queries, 4 classes (wall, cabinet, counter, floor), beta=200
    assert torch.allclose(ft.soft_top1_scores(c, m, lut, beta=200.0),
                          labels.query_code_scores(c, m, lut, "top1"), atol=1e-3)

def test_the_loss_turns_a_cabinet_into_a_countertop():
    # one query: cabinet 0.80, counter 0.05, covering every pixel; target all COUNTERTOP
    # before: the app's top1 rule says OBJECT. Adam(lr=0.1) on the logits, 200 steps of code_loss(rule="top1")
    assert app_code(c, m) == labels.COUNTERTOP

def test_ignored_pixels_do_not_move_the_loss():
    # changing the logits only under target 255 (weight 0) leaves code_loss equal

def test_a_room_sample_scores_every_kind_in_it():
    # kind "room": surface_iou is the mean IoU over the codes 1, 2, 4 present in the target

def test_the_sum_folding_still_trains_as_before():
    # rule="sum": equal to the NLL of code_scores(semantic_scores(c, m), lut)
```

- [ ] **Step 2: Run them.** Expected: FAIL, `no attribute 'soft_top1_scores'`.
- [ ] **Step 3: Implement.** With `p` = softmax over C+1 classes without the last, and `q = p**beta / sum_c p**beta`: class `c` of a query adds `q_c * p_c` to its code, or `q_c * (the query's total object mass)` when `c` is an object class, times the sigmoid mask. Compute in float32, with `p` clamped to at least 1e-8. `rule` is `labels.folding_rule()`: "top1" averages the NLL of the sum and smooth scores, "sum" uses the sum alone. Keep today's normalising, upsampling and weights. The final verdict: `pixel_acc` falls by at most 0.005, and `countertop_iou` rises when the validation rooms have countertops, else `edge_acc` rises.
- [ ] **Step 4: Run** the new file and `tests/test_finetune.py` (update only its expected set of score names). Expected: PASS.

---

### Task 4: The gate

**Files:** Modify `backend/scripts/benchmark.py`. Test: same file.

**Interfaces, produces:** `gate(old: list[dict], new: list[dict]) -> tuple[bool, list[str]]` over `--run` reports, and the CLI `--gate OLD NEW`, given once per split. Exit code 0 on pass, 1 on fail.

- [ ] **Step 1: Write the failing tests** on small hand-made reports.

```python
def test_the_gate_passes_a_model_that_finds_more_kitchens(): ...      # one 0.10 -> 0.70, the rest equal: True
def test_no_more_kitchens_found_fails(): ...                          # identical reports: False, "found"
def test_a_kitchen_that_worked_and_dropped_below_0_6_fails(): ...     # 0.80 -> 0.55: False, names the room
def test_a_countertop_in_a_room_without_one_fails(): ...              # truth_px 0, only in new: False, names the room
def test_a_floor_or_wall_that_falls_more_than_0_01_fails(): ...       # mean 0.920 -> 0.909 False; 0.920 -> 0.911 passes
def test_a_room_that_failed_or_is_missing_in_one_run_fails(): ...     # in "failed", or absent: False, names the room
def test_reports_with_other_switches_are_refused(): ...               # any switch but MARBLE_LABEL_MODEL differs: SystemExit
```

- [ ] **Step 2: Run them.** Expected: FAIL, `no attribute 'gate'`.
- [ ] **Step 3: Implement.** Found means countertop IoU at least 0.6 in a room with countertop truth. Found and dropped are counted over all the reports given. Floor and wall means are taken over the rooms that have that kind. Each printed line gives counts ("found 6 of 12 missed, before 0"), then PASS or FAIL with the reasons.
- [ ] **Step 4: Run** the new file and `tests/test_benchmark.py`. Expected: PASS.

---

### Task 5: Trial run and docs

**Files:** Modify `README.md` (the `MARBLE_TRAINING_LOG` and benchmark items) and `CLAUDE.md` (Commands; the `training.py` item).

- [ ] **Step 1:** Check that the GPU is free (`nvidia-smi`). If a server is running, ask Nitish before stopping it.
- [ ] **Step 2: Trial fine-tune.** `.venv/Scripts/python scripts/finetune_labeler.py storage/datasets/trial-20261225 --min-samples 20 --epochs 2 --out storage/models/oneformer-trial-20261225`. Expected: finite losses, no CUDA out-of-memory error, `report.json` written. If memory runs out, repeat with `--crop 384` and record it. This proves the pipeline, not the model.
- [ ] **Step 3: Trial gate.** Run `scripts/benchmark.py --run --split tuning` twice, without and then with `MARBLE_LABEL_MODEL=storage/models/oneformer-trial-20261225`, then `--gate` on the two results. Expected: a verdict with counts. These rooms were trained on, so it says nothing about quality.
- [ ] **Step 4: Docs.** For each new command: what it does, why it is needed, how to run it. Run `graphify update .`.
- [ ] **Step 5: Full check.** `.venv/Scripts/python -m pytest -q -p no:warnings`. Expected: no failures (database tests skip or fail only if `MARBLE_TEST_DATABASE_URL` is unset; say which).

---

## After the build: with Nitish's photos

1. **At 20 finished kitchens:** export with `--finished` and look at every `preview.jpg`. Report wrong or missing surfaces by room. Nitish corrects them and presses *Save again* before editing the other 80.
2. **When all are in:** ask which photos show the same kitchen, run `split_countertop.py` once, then export with both `--exclude-rooms` files.
3. **Train on the other PC** (`docs/train-on-another-gpu.md`, parts 2 and 3): `finetune_labeler.py` with its defaults (at least 100 samples: about 80 kitchens and the 24 older rooms).
4. **Judge:** `--run --split countertop` and `--run --split holdout`, each with the old and the new model, then `--gate` on both pairs.
5. **PASS:** show Nitish the counts and ask before setting `MARBLE_LABEL_MODEL`. **FAIL:** the app keeps today's model; report which rule failed and in which rooms.
