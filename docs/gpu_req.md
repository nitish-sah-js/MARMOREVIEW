# GPU requirements

**Minimum: an NVIDIA GPU with 6 GB of VRAM.** The project was built and measured on an
RTX 4050 Laptop (6 GB). Anything marked *untested* below has not been run on this project.

| | Minimum | Comfortable (an estimate, not measured) |
|---|---|---|
| VRAM | 6 GB, with nothing else using the card | 8 GB or more |
| Card | NVIDIA with CUDA; RTX 30 or 40 series is safest | RTX 3060 12 GB, RTX 4060 or better |
| Software | current NVIDIA driver, PyTorch 2.6 (CUDA 12.4 build) | same |
| Free disk | about 20 GB (about 5 GB of it is model downloads) | same |

## Why 6 GB

Four models share the card:

| Model | Job |
|---|---|
| MoGe-2 ViT-L | depth |
| OneFormer Swin-L | labels (floor, wall, countertop, object) |
| SAM 2.1 small | clicks and object outlines |
| Marigold IID Lighting | lighting |

They fit in 6 GB only because MoGe-2 waits on the CPU between photos (`MARBLE_MOGE_PARK`,
on by default) and Marigold's text encoder leaves the GPU after its first use.

When they do not fit, nothing fails: Windows moves GPU memory into system RAM, and Marigold
goes from about 2.5 s to 16-90 s per photo. If scans are suddenly slow, look for another
program using the card (`nvidia-smi`).

## Speed on the 6 GB card

- Upload to first result: about 4-7 s (a 1.8-5.0 s benchmark from before Marigold, plus the
  1.5-2 s Marigold adds).
- Switching tiles: 0.5-2.2 s.
- Loading the models when the server starts: about 30 s, once they are downloaded.

## Other cards

- **4 GB:** untested. `MARBLE_INTRINSIC=off` drops Marigold, for simpler and less accurate
  lighting.
- **8 GB or more:** `MARBLE_MOGE_PARK=off` keeps MoGe-2 on the GPU and saves about 1 s per
  photo. Check with `nvidia-smi` that everything still fits.
- **RTX 50 series:** not supported by the pinned PyTorch build. It needs a newer one
  (CUDA 12.8 or later), untested.
- **GTX, RTX 20 series:** untested. SAM 2 runs in bfloat16, which these cards do not support
  natively.
- **AMD, Intel:** the code only looks for CUDA, so the models run on the CPU.

## Without a GPU

The app runs, but scanning on the CPU is slow. The PC that serves the app needs no GPU when
another PC does the scanning: set `MARBLE_GPU=workers` and follow
[connect-gpu-pcs.md](connect-gpu-pcs.md).

## Check a PC

```powershell
nvidia-smi
cd backend
.venv\Scripts\python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

The first shows the card, its memory and what is using it. The second must print `True` and
the card's name.
