# Train the countertop model on another GPU

How to teach the label model (the one that says what is floor, wall, countertop or object)
from your hand-corrected kitchens, on a PC other than the one with the app.

```
app PC                              GPU PC                   app PC
finish 100 kitchens  →  pack  →  train, pick the best  →  judge  →  switch the app
      (Part 1)        (Part 2)        (Part 3)            (Part 4)      (Part 5)
```

The GPU PC needs only Python and the packed files: no Postgres, no app, no MoGe or SAM 2.

**Do you need another PC?** Not for the normal training: it was tried on the app laptop's
RTX 4050 (6 GB): about 3.2 GB used, and a full run on 20 photos took a little over a minute.
A bigger card is for training the *whole* model (run B below), which 6 GB probably cannot hold.

| | Normal training (run A) | Whole model (run B) |
|---|---|---|
| Graphics card | NVIDIA, 6 GB or more | NVIDIA, 16 GB or more (an estimate, not measured) |
| Free disk | 15 GB | 15 GB |
| System | Windows 10/11 or Ubuntu 22.04 / 24.04, a current NVIDIA driver, internet | the same |

The Windows commands were run on the app laptop, in a clean folder with a new Python
environment. The Ubuntu ones are the same steps and have not been run.

## Part 1: finish the kitchens (app PC, in the browser)

For each photo, signed in as the admin:

1. Upload it.
2. *Fix a surface*: correct **every** surface, floor and walls too.
3. *Menu* → **This room is correct**, or the tick on the room's photo (admin page, *Rooms*, the
   seller's name): green is saved. Only rooms saved this way are used. If you fix a room again
   later its tick turns amber: tick it again (or *Save again*), until then it is left out.

**Mark every part of the countertop you can see**: every arm, the front edge, and the bare
parts between things standing on it. Leave out the things, the sink and the hob. A part you
forget is taught as "not a countertop".

Half of the photos or more should show bare concrete or stone slabs: the model misses those.

**Finish at least 96 kitchens.** 20 become the test, and the training wants 100 rooms: the other
76 and the 24 older ones.

**After the first 20 kitchens, stop and check.** In PowerShell:

```powershell
cd C:\Users\NITISH\coding\projects\marbe_image\backend
.venv\Scripts\python scripts/export_training.py --finished --out storage/datasets/check
```

Open `preview.jpg` in each folder of `backend\storage\datasets\check`. Floor is green, wall
blue, countertop orange. Red is ignored in training, and no colour means object or ceiling. A
countertop, or a part of one, that is not orange must be fixed.

## Part 2: choose the test kitchens and pack (app PC, once, when all photos are in)

**1. Draw the test kitchens.** About 20 kitchens are kept out of the training, to judge the
new model on photos it has never seen.

If some photos show the same kitchen, write their room ids in a file `groups.json` first, one
list per kitchen. Include older rooms of the app if a new photo shows one of them again. The id
is in the address of an open room, after `#room=`. If no two photos show the same kitchen, leave
out `--same-kitchen groups.json`.

```json
[["id-of-photo-1", "id-of-photo-2"], ["id-of-photo-3", "id-of-photo-4"]]
```

```powershell
.venv\Scripts\python scripts/split_countertop.py --size 20 --same-kitchen groups.json
```

This works once. It writes `scripts\countertop_holdout.json` and refuses to draw again, because
a test chosen again after a training is no test. Keep that file. If it names kitchens that were
fixed again after saving, press *Save again* on them and run it once more: nothing was drawn yet.

**2. Make the dataset**, without the test rooms:

```powershell
.venv\Scripts\python scripts/export_training.py --finished --exclude-rooms scripts/benchmark_holdout.json --exclude-rooms scripts/countertop_holdout.json --out storage/datasets/countertop
```

It says how many rooms it wrote, and names any fixed again after saving. **Check here that it wrote
100 or more**: the training refuses fewer.

**3. Pack the code and the dataset** into one file:

```powershell
cd ..
tar --exclude=__pycache__ -czf train-kit.tar.gz backend/app backend/scripts backend/storage/datasets/countertop
```

Copy `train-kit.tar.gz` to the GPU PC (USB stick, network, `scp`). It holds photos of people's
homes: do not put it on a public link. It holds no password and no database.

## Part 3: train (GPU PC)

**1. Check the card.** `nvidia-smi` must show it. If not, install the NVIDIA driver first.

**2. Install uv** (it installs Python too), then close the terminal and open it again.

Windows: `winget install --id astral-sh.uv -e`
Ubuntu: `curl -LsSf https://astral.sh/uv/install.sh | sh`

**3. Unpack and install.** Keep these versions: they are the app PC's, so the trained model
opens there.

Windows (PowerShell, in the folder with `train-kit.tar.gz`):

```powershell
mkdir C:\train
tar -xzf train-kit.tar.gz -C C:\train
cd C:\train\backend
uv venv --python 3.12 .venv
uv pip install --python .venv torch==2.6.0 --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv transformers==5.22.1 numpy==2.5.4 opencv-python-headless==5.0.0.93 scipy==1.18.1
```

Ubuntu:

```bash
mkdir -p ~/train
tar -xzf train-kit.tar.gz -C ~/train
cd ~/train/backend
uv venv --python 3.12 .venv
uv pip install --python .venv torch==2.6.0 --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv transformers==5.22.1 numpy==2.5.4 opencv-python-headless==5.0.0.93 scipy==1.18.1
```

**RTX 50 series:** use this `torch` line instead (NVIDIA driver 570 or newer):

```bash
uv pip install --python .venv torch==2.7.1 --index-url https://download.pytorch.org/whl/cu128
```

**4. Check that Python sees the card.** It must print `True` and the card's name. On Ubuntu,
here and below, write `.venv/bin/python` for `.venv\Scripts\python`.

```powershell
.venv\Scripts\python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

**5. Run A, the normal training.** It teaches the last part of the model and keeps the rest,
which suits about 100 photos. The first run downloads the base model (about 1 GB).

```powershell
.venv\Scripts\python scripts/finetune_labeler.py storage/datasets/countertop --out storage/models/oneformer-countertop-a
```

**6. Run B, the whole model** (only on a big card). It can learn more, and with 100 photos it
can also learn them by heart, so it is a second try, not a replacement for run A.

```powershell
.venv\Scripts\python scripts/finetune_labeler.py storage/datasets/countertop --no-freeze --lr 5e-6 --out storage/models/oneformer-countertop-b
```

The name of the `--out` folder must contain `oneformer`: the app reads the model's kind from it.

**7. Pick one.** Each run ends with two lines of scores, `base` (today's model) and `tuned`
(the new one), on rooms it did not train on. They are also in `report.json` in its folder.

- `countertop_iou`: how well the countertop is found, 0 to 1. The one that matters.
- `pixel_acc`: how much of the photo is right. It must not fall by more than 0.005.

Take the run with the higher tuned `countertop_iou` among those that end with `better than the
base`. If neither does, stop here: the app keeps today's model.

**8. Copy the chosen folder back** to `backend\storage\models\` on the app PC, about 0.9 GB.
Then delete `C:\train` and `train-kit.tar.gz`: they hold the photos. On a rented PC do this
before you give it back.

## Part 4: judge it (app PC)

Stop the app first: the judge needs the graphics card to itself. In `backend`, with `-a` or
`-b` for the run you picked:

```powershell
.venv\Scripts\python scripts/benchmark.py --run --split countertop
.venv\Scripts\python scripts/benchmark.py --run --split holdout
$env:MARBLE_LABEL_MODEL = "storage/models/oneformer-countertop-a"
.venv\Scripts\python scripts/benchmark.py --run --split countertop
.venv\Scripts\python scripts/benchmark.py --run --split holdout
Remove-Item Env:MARBLE_LABEL_MODEL
```

Each run ends with `-> ...json`, its result file, named by the time: note the four names as they
come. Give them to the gate, each old one with its new one:

```powershell
.venv\Scripts\python scripts/benchmark.py --gate OLD-countertop.json NEW-countertop.json --gate OLD-holdout.json NEW-holdout.json
```

It prints both models' names and the counts, then **PASS**, or **FAIL** with the reasons. It refuses
files that are mixed up. PASS means all of these:

- at least one missed countertop is found now;
- none that was found is lost, and their mean score fell by at most 0.05;
- none appears in a room without one;
- the floors' and the walls' mean scores each fell by at most 0.01, in the test kitchens and in
  the older test rooms.

Judge one model, once. Trying one after the other until one passes would make the test worthless.

## Part 5: use it (only after a PASS)

Look at a few of your own rooms with it before a seller does. Add this line to `.env.local` in
the project's folder and start the app again:

```
MARBLE_LABEL_MODEL=C:/Users/NITISH/coding/projects/marbe_image/backend/storage/models/oneformer-countertop-a
```

To go back, delete the line and start the app again. Rooms scanned before keep their old scan.
If GPU PCs scan for the app ([connect-gpu-pcs.md](connect-gpu-pcs.md)), each needs the model's
folder and this setting too.

**Before selling with it:** the base model learned from ADE20K, whose terms say non-commercial
research. Training it further does not change that. Ask a lawyer (README, the licence questions).

## If something goes wrong

| It says | Do this |
|---|---|
| `CUDA out of memory` | Add `--crop 384`. For run B, use run A instead. |
| `no kernel image is available` | An RTX 50 card: install the other `torch` line of step 3. |
| `torch.cuda.is_available()` prints `False` | Update the NVIDIA driver, then install the `torch` line again. |
| `only N samples (< --min-samples 100)` | Finish more kitchens. If only a few are missing, `--min-samples 90` is fine: the gate still decides. |
| `no test kitchens drawn` | Part 2, step 1 was skipped: do it on the app PC and pack again. |
| `already drawn` | Right: the test kitchens stay as they are. |
| `fixed again after they were saved` | Open those rooms, check them, press *Save again*, run the command again. |
| `--gate: ... wrong way round` | In each pair the old model's file comes first. |
| `--gate: the two runs differ in ...` | A setting changed between the runs. Run both again with the same settings. |
