# Connect the two GPU PCs

How to make the two RTX 4000 PCs scan the rooms for the app. The same steps add a third
PC or a rented one later.

```
seller's phone  →  the app (the main PC)  ←  GPU PC 1
                                          ←  GPU PC 2
```

Each GPU PC runs a small program, the **worker**. It asks the app for a room to scan and
sends the scan back. It connects out to the app, so nothing changes on your router. It
needs no Postgres, and it removes each photo from its storage folder when the scan is done.

| PC | What runs there |
|---|---|
| Main PC | the app, Postgres, the Cloudflare tunnel, the backup |
| GPU PC 1 and 2 | only the worker |

## Before you start

- The app must have its public `https://` address
  ([README](../README.md), "Keeping it online from this PC").
- The code with the worker must be on GitHub, so the GPU PCs can download it. Until it is
  merged into `main`, it is on the branch `gpu-workers`.
- Each GPU PC needs Windows, a current NVIDIA driver, and about 20 GB of free disk.

## Part 1: the main PC (once)

**1. Make a key.** It is the password of your workers.

```powershell
cd D:\tile_fit\backend
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**2. Keep it** somewhere safe. Never put it in git, an email or a chat: whoever has it
receives the sellers' room photos.

**3. Do not switch the app over yet.** Set up the GPU PCs first (Part 2), then do Part 3.

## Part 2: each GPU PC

Do this on both. Open PowerShell (a normal one, not as administrator).

**1. Check the graphics card.** This must show the RTX 4000:

```powershell
nvidia-smi
```

**2. Install Git and uv**, then close PowerShell and open it again:

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
```

**3. Get the code.** Any folder will do; this guide uses `C:\tile_fit`.

```powershell
git clone https://github.com/nitish-sah-js/tile_fit C:\tile_fit
cd C:\tile_fit
git switch gpu-workers
cd backend
```

**4. Install Python and the models' packages.** Run these one at a time, in this order.
The versions are the ones the app was tested with: keep them the same on both PCs.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv -r requirements.txt setuptools wheel
uv pip install --python .venv transformers==5.27.1 diffusers==0.43.0 accelerate==1.16.0 huggingface_hub
uv pip install --python .venv --no-build-isolation "git+https://github.com/facebookresearch/sam2.git@2b90b9f5ceec907a1c18123530e92e794ad901a4"
uv pip install --python .venv "git+https://github.com/microsoft/MoGe.git@7ff472ddecc2f05fa2efc5396337b3e0de5f7247"
```

**5. Check that Python sees the card.** It must print `True` and the card's name:

```powershell
.venv\Scripts\python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

**6. Write the settings.** Open the file:

```powershell
notepad C:\tile_fit\.env.local
```

Say **Yes** to making a new file, put in these two lines, and save:

```
MARBLE_SERVER=https://your-app-address
MARBLE_WORKER_KEY=the-key-from-part-1
```

**7. Start the worker by hand:**

```powershell
.venv\Scripts\python -m app.worker
```

The first start downloads about 5 GB of models, so it takes a while. It is ready when it
says `models loaded in ...; asking https://... for work`.

Until Part 3 is done it then says `the app does not know this key`. That is expected:
leave it running, it asks again every 30 seconds.

## Part 3: switch the app over (the main PC)

**1.** Add these two lines to `D:\tile_fit\.env.local`:

```
MARBLE_GPU=workers
MARBLE_WORKER_KEY=the-same-key
```

**2.** Make sure the main PC runs the same version of the code, then restart the app. The
simplest way is to restart the PC.

From now on the main PC does not scan. If no worker is connected, an upload is told that
the scanner is not connected; rooms scanned before still open, and their tiles can be
changed.

## Part 4: check that it works

1. Both worker windows have stopped complaining about the key (`connected again`).
2. Upload a room in the app. One of the two windows shows `room done in ...s`. Write the
   number down: it is how fast that card is.
3. Upload two rooms at the same moment, from two devices. Each window should do one.
4. Close one worker window with Ctrl+C and upload again. The other PC does it.

## Part 5: start the worker with the PC

On each GPU PC, when Part 4 works:

**1.** Stop the worker in the window with Ctrl+C.

**2.** Open PowerShell **as administrator**, signed in as the same Windows user, and run:

```powershell
cd C:\tile_fit
powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1 -Worker
powercfg /change standby-timeout-ac 0
```

The worker now starts with the PC, also when nobody signs in to Windows, and starts again
if it stops. Its messages are in `C:\tile_fit\backend\worker.log`. To see the last ones:

```powershell
Get-Content C:\tile_fit\backend\worker.log -Tail 20
```

## When something is wrong

| What you see | What to do |
|---|---|
| `the app does not know this key` | The key is not the same on both sides, is shorter than 24 characters, or the app was not restarted after Part 3 |
| `this worker speaks version ...: update it` | The PCs have different versions of the code: see "Updating" |
| `the app does not answer` | Open the app's address in a browser on that PC. If it opens there, Cloudflare may be blocking the worker: look at the security events in its dashboard |
| `This worker cannot start without ...` | A model did not load. The reason is a few lines above; usually a step of Part 2.4 was missed, or a download failed |
| Step 2.5 prints `False` | Update the NVIDIA driver, restart, and run the `torch` line of step 2.4 again |
| The seller sees "The scanner is not connected" | No worker is connected: look at `worker.log` on both PCs |
| The seller sees "Many rooms are being scanned" | Nobody could finish the room within 110 seconds: one PC is off, or it is time for another worker |

## Updating

Update the main PC and both GPU PCs together. On a GPU PC:

```powershell
cd C:\tile_fit
git pull
```

Then restart the PC. If `requirements.txt` or the versions in this guide changed, run
step 2.4 again before that.

## Taking a PC away, or going back

- **A PC leaves:** on it, as administrator, run `install_tasks.ps1 -Remove`. The other
  PC goes on. If you give the PC away or stop renting it, make a new key and put it on the
  main PC and the workers that stay.
- **The main PC scans again:** remove the line `MARBLE_GPU=workers` from its `.env.local`
  and restart the app.

## Not tried yet

The worker was tested with the real models as a separate program on the main PC. It has
not run on an RTX 4000 or through Cloudflare yet, so do Part 4 before sellers depend on it.
