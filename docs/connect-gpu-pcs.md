# Connect the two GPU PCs

How to make the two RTX 4000 PCs scan the rooms for the app. The same steps add a third
PC or a rented one later. A GPU PC can run **Windows or Ubuntu**: every step below has
both commands. The main PC (the app) stays on Windows.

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
- The GPU PCs download the code from GitHub, so what the main PC runs must be pushed there.
- Each GPU PC needs Windows 10/11 or Ubuntu 22.04 / 24.04, a current NVIDIA driver, and
  about 20 GB of free disk. On Ubuntu you also need a user with `sudo`.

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

Do this on both. On Windows open PowerShell (a normal one, not as administrator). On
Ubuntu open a terminal. Take the block for your system.

**1. Check the graphics card.** This must show the RTX 4000:

```powershell
nvidia-smi
```

On Ubuntu the same command. If it is not found, install the driver, restart, and check
again:

```bash
sudo ubuntu-drivers install
sudo reboot
```

**2. Install Git and uv.**

Windows: then close PowerShell and open it again.

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
```

Ubuntu: `build-essential` is for the SAM 2 package, which compiles a small extension.
Then close the terminal and open it again.

```bash
sudo apt update
sudo apt install -y git curl build-essential
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**3. Get the code.** Any folder will do; this guide uses `C:\tile_fit` on Windows and
`~/tile_fit` on Ubuntu.

Windows:

```powershell
git clone https://github.com/nitish-sah-js/tile_fit C:\tile_fit
cd C:\tile_fit
cd backend
```

Ubuntu:

```bash
git clone https://github.com/nitish-sah-js/tile_fit ~/tile_fit
cd ~/tile_fit/backend
```

**4. Install Python and the models' packages.** Run these one at a time, in this order.
The versions are the ones the app was tested with: keep them the same on both PCs.

Windows:

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv -r requirements.txt setuptools wheel
uv pip install --python .venv transformers==5.27.1 diffusers==0.43.0 accelerate==1.16.0 huggingface_hub
uv pip install --python .venv --no-build-isolation "git+https://github.com/facebookresearch/sam2.git@2b90b9f5ceec907a1c18123530e92e794ad901a4"
uv pip install --python .venv "git+https://github.com/microsoft/MoGe.git@7ff472ddecc2f05fa2efc5396337b3e0de5f7247"
```

Ubuntu (the same, with `.venv/bin/python` and the shell's quotes):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv -r requirements.txt setuptools wheel
uv pip install --python .venv transformers==5.27.1 diffusers==0.43.0 accelerate==1.16.0 huggingface_hub
uv pip install --python .venv --no-build-isolation "git+https://github.com/facebookresearch/sam2.git@2b90b9f5ceec907a1c18123530e92e794ad901a4"
uv pip install --python .venv "git+https://github.com/microsoft/MoGe.git@7ff472ddecc2f05fa2efc5396337b3e0de5f7247"
```

**RTX 50 series (5060, 5070, 5080, 5090) and other new cards:** the `torch==2.6.0` line
above does not run on them: its build stops at `sm_90`, and these cards are `sm_120`. The
worker then says `no kernel image is available for execution on the device` and
`This worker cannot start without the label model, SAM 2, the lighting model`. On such a
PC install this PyTorch (CUDA 12.8) in place of the `torch` line, then do the rest of the
step. It needs NVIDIA driver 570 or newer.

```bash
uv pip install --python .venv torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cu128
```

If it is installed after the `sam2` line, install `sam2` again afterwards (the same line
with `--reinstall` after `--python .venv`).

**5. Check that Python sees the card.** It must print `True` and the card's name:

```powershell
.venv\Scripts\python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Ubuntu:

```bash
.venv/bin/python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

`True` is not enough on a new card: `torch` can see it and still have no kernels for it.
This line also runs something on the card, and prints the architectures the build
supports (the card's own, `sm_120` for a 50 series, must be in the list):

```bash
.venv/bin/python -c "import torch; print(torch.cuda.get_arch_list()); print((torch.ones(1).cuda() + 1).item())"
```

**6. Write the settings.** Windows: open the file, say **Yes** to making a new file, put
in these two lines, and save:

```powershell
notepad C:\tile_fit\.env.local
```

Ubuntu: `nano` makes the file; paste the two lines, then Ctrl+O, Enter, Ctrl+X:

```bash
nano ~/tile_fit/.env.local
```

```
MARBLE_SERVER=https://your-app-address
MARBLE_WORKER_KEY=the-key-from-part-1
```

On Ubuntu keep the key private to your user:

```bash
chmod 600 ~/tile_fit/.env.local
```

**7. Start the worker by hand:**

```powershell
.venv\Scripts\python -m app.worker
```

Ubuntu:

```bash
.venv/bin/python -m app.worker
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

On each GPU PC, when Part 4 works. First stop the worker in its window with Ctrl+C.

### Windows

Open PowerShell **as administrator**, signed in as the same Windows user, and run:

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

### Ubuntu

The Windows task does not exist here; a systemd service does the same. It starts with
the PC, also when nobody signs in, and starts again 10 seconds after it stops.

**1.** Make the service file. `$USER` and `$HOME` are filled in by the shell, so run it
as it is, as the user that did Part 2:

```bash
sudo tee /etc/systemd/system/marble-worker.service >/dev/null <<EOF
[Unit]
Description=Marble Visualizer GPU worker
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$HOME/tile_fit/backend
Environment=PYTHONUTF8=1
ExecStart=$HOME/tile_fit/backend/.venv/bin/python -m app.worker
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
```

**2.** Start it, and keep the PC from sleeping:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now marble-worker
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Its messages are in the journal. The last ones, or live (Ctrl+C leaves the live view and
does not stop the worker):

```bash
journalctl -u marble-worker -n 20 --no-pager
journalctl -u marble-worker -f
```

Other commands: `systemctl status marble-worker`, `sudo systemctl restart marble-worker`,
`sudo systemctl stop marble-worker`.

## When something is wrong

| What you see | What to do |
|---|---|
| `the app does not know this key` | The key is not the same on both sides, is shorter than 24 characters, or the app was not restarted after Part 3 |
| `this worker speaks version ...: update it` | The PCs have different versions of the code: see "Updating" |
| `the app does not answer` | Open the app's address in a browser on that PC. If it opens there, Cloudflare may be blocking the worker: look at the security events in its dashboard |
| `This worker cannot start without ...` | A model did not load. The reason is a few lines above; usually a step of Part 2.4 was missed, or a download failed |
| Step 2.5 prints `False` | Update the NVIDIA driver (Ubuntu: `sudo ubuntu-drivers install`), restart, and run the `torch` line of step 2.4 again |
| `sm_120 is not compatible with the current PyTorch installation`, or `no kernel image is available for execution on the device` | The card is newer than the PyTorch of step 2.4 (an RTX 50 series). Install the CUDA 12.8 PyTorch from the note in step 2.4, then start the worker again |
| Ubuntu: step 2.4 fails building `sam2` | `build-essential` is missing: run step 2.2 again, then the `sam2` line |
| Ubuntu: the service stops at once | `journalctl -u marble-worker -n 50`; usually `.env.local` is missing, or the paths in the service file are not the ones of this PC |
| The seller sees "The scanner is not connected" | No worker is connected: look at the log of both PCs (`worker.log`, or `journalctl -u marble-worker`) |
| The seller sees "Many rooms are being scanned" | Nobody could finish the room within 110 seconds: one PC is off, or it is time for another worker |

## Updating

Update the main PC and both GPU PCs together. On a GPU PC:

```powershell
cd C:\tile_fit
git pull
```

Ubuntu:

```bash
cd ~/tile_fit
git pull
sudo systemctl restart marble-worker
```

Then restart the PC (Windows). If `requirements.txt` or the versions in this guide
changed, run step 2.4 again before that.

## Taking a PC away, or going back

- **A PC leaves:** on Windows, as administrator, run `install_tasks.ps1 -Remove`. On
  Ubuntu:

  ```bash
  sudo systemctl disable --now marble-worker
  sudo rm /etc/systemd/system/marble-worker.service
  sudo systemctl daemon-reload
  ```

  The other PC goes on. If you give the PC away or stop renting it, make a new key and put
  it on the main PC and the workers that stay.
- **The main PC scans again:** remove the line `MARBLE_GPU=workers` from its `.env.local`
  and restart the app.

## Not tried yet

The worker was tested with the real models as a separate program on the main PC. It has
not run on an RTX 4000 or through Cloudflare yet, so do Part 4 before sellers depend on it.

The RTX 50 series fix (`torch==2.7.1`, CUDA 12.8) is what PyTorch's own release notes
call for, but it has not been run on a 5060 Ti with this app yet: the first start on such a
PC tells. The other PCs stay on `torch==2.6.0` until it is checked.

The Ubuntu commands were written from the Windows ones and the worker's code, which has
nothing Windows-only in it, but they have not been run on an Ubuntu PC yet. If a step
fails there, tell us which one and the guide gets fixed.
