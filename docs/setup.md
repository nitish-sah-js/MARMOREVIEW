# Set up the project (the main app)

How to get the **main app** running on a new PC: the backend, the database, the frontend and
the first account. Part A is every step on **Ubuntu**, Part B is every step on **Windows**
(Postgres included). Do one of them, not both.

**The main app has no GPU and loads no AI model.** The rooms are scanned on other PCs with
an NVIDIA card (the GPU PCs). They connect to the app, send the scans back, and need no
database. So this guide installs only the app; the GPU PCs are set up with
[connect-gpu-pcs.md](connect-gpu-pcs.md), after this guide (the app's key, step A6 / B6,
is the one they use).

## What gets installed

| Piece | What it is | Used for |
|---|---|---|
| Git | version control | getting the code |
| uv | Python package and version manager | Python 3.12 and the backend's packages |
| Python 3.12 | installed by uv, not by you | the backend |
| Postgres 14 or newer | the database | every row (users, products, rooms); the app makes its own tables |
| Node.js 20 or newer | JavaScript runtime | building the frontend |

The app has three parts that you set up in this order: **database, backend, frontend**. At
the end the backend serves the built frontend, so one address (`http://127.0.0.1:8000`) is
the whole app.

**Where the scanning happens.** The app is started with `MARBLE_GPU=workers`: it never
loads a model itself (no PyTorch, no model downloads, no NVIDIA driver on this PC). An
upload waits for a GPU PC to take it. Until one is connected, an upload is told that the
scanner is not connected; everything else works (sign-in, catalogue, rooms already scanned).
The GPU PCs need an NVIDIA card with 6 GB or more: see [gpu_req.md](gpu_req.md).

## The settings file (both systems)

Everything the app needs to know goes in one file, **`.env.local` in the repository root**
(next to `README.md`, not in `backend/`). It holds `KEY=VALUE` lines, one per line, `#` for
a comment. It is gitignored: never commit it. What the shell already says wins over the
file.

This is the file you will write in step A6 / B6:

```
MARBLE_DATABASE_URL=postgresql://marble:YOUR_DB_PASSWORD@localhost:5432/marble
MARBLE_TEST_DATABASE_URL=postgresql://marble:YOUR_DB_PASSWORD@localhost:5432/marble_test
MARBLE_ADMIN_EMAIL=you@example.com
MARBLE_ADMIN_PASSWORD=a-password-of-at-least-10-characters
MARBLE_GPU=workers
MARBLE_WORKER_KEY=a-long-random-key-of-at-least-24-characters
```

- `MARBLE_DATABASE_URL` is required. Without it, or with a database that does not answer,
  the server does not start and says why.
- `MARBLE_TEST_DATABASE_URL` is only for the backend tests. The tests fill and empty that
  database: **never** point it at the real one.
- `MARBLE_GPU=workers` sends the scanning to the GPU PCs. `MARBLE_WORKER_KEY` is their
  password: make it with the command in step A6 / B6, and put the **same** key in each GPU
  PC's `.env.local`. Whoever has it receives the sellers' room photos: never put it in git,
  an email or a chat.
- Use letters and digits in the database password. A `@`, `:`, `/` or `#` in it would have
  to be percent-encoded in the address.

---

# Part A: Ubuntu

Tested for Ubuntu 22.04 and 24.04. You need a user with `sudo`. Open a terminal.

## A1. Install Git, build tools and uv

`build-essential` is for the SAM 2 package, which compiles a small extension.

```bash
sudo apt update
sudo apt install -y git curl build-essential
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Close the terminal and open it again, so `uv` is found. Check:

```bash
git --version
uv --version
```

## A2. Install Node.js

Ubuntu's own `nodejs` package is too old for the frontend's tools. Use the NodeSource build
(Node 22):

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version
npm --version
```

`node --version` must print `v20` or higher.

## A3. Install Postgres and make the databases

```bash
sudo apt install -y postgresql postgresql-client
sudo systemctl enable --now postgresql
sudo systemctl status postgresql --no-pager
```

It listens on `localhost:5432`. Make the login and the two databases (the second is for the
tests). Change `YOUR_DB_PASSWORD` first, and use the same one in A6:

```bash
sudo -u postgres psql -c "create role marble login password 'YOUR_DB_PASSWORD';"
sudo -u postgres psql -c "create database marble owner marble;"
sudo -u postgres psql -c "create database marble_test owner marble;"
```

Check that the login works over the network address the app uses (it asks for the
password, then prints `1`):

```bash
psql "postgresql://marble@localhost:5432/marble" -c "select 1;"
```

If it says `password authentication failed`, the password is not the one from the first
command. Reset it with
`sudo -u postgres psql -c "alter role marble password 'NEW_PASSWORD';"`.

## A4. Get the code

Any folder will do; this guide uses `~/tile_fit`.

```bash
git clone https://github.com/nitish-sah-js/tile_fit ~/tile_fit
cd ~/tile_fit
```

## A5. Install the backend

```bash
cd ~/tile_fit/backend
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
```

uv downloads Python 3.12 itself if the PC has none. That is all the
backend needs: there is no PyTorch and no model to install on this PC.

## A6. Write the settings file

First make the worker key and copy what it prints:

```bash
cd ~/tile_fit/backend
.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Then open the file:

```bash
nano ~/tile_fit/.env.local
```

Paste the six lines from "The settings file" above with your own values (the key you just
made in `MARBLE_WORKER_KEY`), then Ctrl+O, Enter, Ctrl+X. Keep it private to your user:

```bash
chmod 600 ~/tile_fit/.env.local
```

Keep the key somewhere safe: the GPU PCs need it (step A13).

## A7. Build the frontend

```bash
cd ~/tile_fit/frontend
npm ci
npm run build
```

`npm run build` type-checks and writes `frontend/dist`, which the backend serves. Build it
**before** the first server start: the backend mounts `dist` only if it exists when the
server starts. Later builds are served without a restart.

## A8. Start the server

```bash
cd ~/tile_fit/backend
.venv/bin/python -m uvicorn app.main:app --port 8000
```

It is ready in a few seconds, when the log says `Uvicorn running on http://127.0.0.1:8000`
(no model is loaded). On the first start the server also creates the tables (the Alembic
revisions in `backend/migrations`).

In a second terminal check it:

```bash
curl http://127.0.0.1:8000/api/health
```

Open `http://127.0.0.1:8000` in a browser. Without `--reload` the server does not see
backend edits: stop it with Ctrl+C and start it again.

## A9. Make the admin account

The admin is the account that sees every seller's catalogue. With the email and password
already in `.env.local` this needs no arguments (the server does not have to be stopped):

```bash
cd ~/tile_fit/backend
.venv/bin/python scripts/create_admin.py
```

Sign in at `http://127.0.0.1:8000/#login`. The sellers sign themselves up at
`/#signup`.

## A10. Run the tests (optional)

```bash
cd ~/tile_fit/backend
.venv/bin/python -m pytest -q -p no:warnings
```

The tests that use the database need `MARBLE_TEST_DATABASE_URL` (A6). The whole suite takes
a while: for a quick check run `tests/test_database.py` alone, which proves the Postgres
login and the revisions. The tests load no GPU model either. The frontend's tests:

```bash
cd ~/tile_fit/frontend
npm run test
```

## A11. Frontend development (optional)

For working on the screens, run the Vite dev server beside the backend. It reloads on every
edit and sends `/api` and `/files` to the backend on port 8000:

```bash
cd ~/tile_fit/frontend
npm run dev
```

Open `http://localhost:5173`. The backend must be running too.

## A12. Keep it running (optional)

A systemd service starts the app with the PC, also when nobody signs in, and starts it
again 10 seconds after it stops. Run as the user that did the steps above:

```bash
sudo tee /etc/systemd/system/marble-app.service >/dev/null <<EOF
[Unit]
Description=Marble Visualizer app
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$HOME/tile_fit/backend
Environment=PYTHONUTF8=1
ExecStart=$HOME/tile_fit/backend/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --forwarded-allow-ips 127.0.0.1
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now marble-app
```

Its messages: `journalctl -u marble-app -n 50 --no-pager`. After a backend edit:
`sudo systemctl restart marble-app`. To put it on the internet (a fixed address, the
tunnel, the nightly backup) follow the README, "Keeping it online from this PC": its
scheduled tasks are Windows-only, so on Ubuntu run `cloudflared` and
`scripts/backup.py` yourself (a systemd timer or cron).

## A13. Connect the GPU PCs

The GPU PCs need the app's public `https://` address (the tunnel above) and the key from
A6. Then follow [connect-gpu-pcs.md](connect-gpu-pcs.md), Part 2 on each GPU PC. Part 3
of that guide (switching the app to `MARBLE_GPU=workers`) is already done by A6: only
restart the app. When a worker's window says `connected again`, upload a room to try it.

---

# Part B: Windows

Windows 10 or 11. Open **PowerShell** (a normal one, not as administrator, unless a step
says so). `winget` ships with Windows 11 and current Windows 10; if `winget` is not found,
install "App Installer" from the Microsoft Store.

## B1. Install Git, uv and Node.js

```powershell
winget install --id Git.Git -e
winget install --id astral-sh.uv -e
winget install --id OpenJS.NodeJS.LTS -e
```

Close PowerShell and open it again, so the three commands are found. Check:

```powershell
git --version
uv --version
node --version
npm --version
```

`node --version` must print `v20` or higher. Python itself is not installed by hand: uv
downloads Python 3.12 in B5.

## B2. Install Postgres

```powershell
winget install --id PostgreSQL.PostgreSQL.17 -e
```

The installer's window opens (accept the administrator question). Give these answers, the
rest stays at the default:

| Question | Answer |
|---|---|
| Components | PostgreSQL Server and Command Line Tools (pgAdmin and Stack Builder are not needed) |
| Data directory | the default |
| **Password** for the `postgres` superuser | choose one and **write it down**: you need it in B3 |
| Port | `5432` |
| Locale | the default |

Postgres is now a Windows service (`postgresql-x64-17`) that starts with the PC. If you
prefer, the same installer is at <https://www.postgresql.org/download/windows/>.

Put its tools on the `PATH` for this window and every later one (the installer does not):

```powershell
$pg = "C:\Program Files\PostgreSQL\17\bin"
[Environment]::SetEnvironmentVariable("Path", $env:Path + ";$pg", "User")
$env:Path += ";$pg"
psql --version
```

Check that the service runs:

```powershell
Get-Service postgresql*
```

`Status` must be `Running`. If not: `Start-Service postgresql-x64-17` (as administrator).

## B3. Make the databases

Make the login and the two databases (the second is for the tests). Change
`YOUR_DB_PASSWORD` first, and use the same one in B6. `psql` asks for the `postgres`
password from B2 each time:

```powershell
psql -U postgres -h localhost -c "create role marble login password 'YOUR_DB_PASSWORD';"
psql -U postgres -h localhost -c "create database marble owner marble;"
psql -U postgres -h localhost -c "create database marble_test owner marble;"
```

Check that the new login works (it asks for `YOUR_DB_PASSWORD`, then prints `1`):

```powershell
psql "postgresql://marble@localhost:5432/marble" -c "select 1;"
```

## B4. Get the code

Any folder will do; this guide uses `C:\tile_fit`.

```powershell
git clone https://github.com/nitish-sah-js/tile_fit C:\tile_fit
cd C:\tile_fit
```

## B5. Install the backend

```powershell
cd C:\tile_fit\backend
uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
```

That is all the backend needs: there is no PyTorch and no model to install on this PC.

## B6. Write the settings file

First make the worker key and copy what it prints:

```powershell
cd C:\tile_fit\backend
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Then open the file:

```powershell
notepad C:\tile_fit\.env.local
```

Say **Yes** to making a new file, paste the six lines from "The settings file" above with
your own values (the database password from B3, the key you just made in
`MARBLE_WORKER_KEY`), and save. Make sure Notepad did not save
it as `.env.local.txt`: in the Save dialog choose "All files".

Keep the key somewhere safe: the GPU PCs need it (step B13).

## B7. Build the frontend

```powershell
cd C:\tile_fit\frontend
npm ci
npm run build
```

`npm run build` type-checks and writes `frontend\dist`, which the backend serves. Build it
**before** the first server start: the backend mounts `dist` only if it exists when the
server starts. Later builds are served without a restart.

## B8. Start the server

```powershell
cd C:\tile_fit\backend
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

It is ready in a few seconds, when the log says `Uvicorn running on http://127.0.0.1:8000`
(no model is loaded). On the first start the server also creates the tables (the Alembic
revisions in `backend\migrations`).

In a second PowerShell check it:

```powershell
curl.exe http://127.0.0.1:8000/api/health
```

Open `http://127.0.0.1:8000` in a browser. Without `--reload` the server does not see
backend edits: stop it with Ctrl+C and start it again.

## B9. Make the admin account

The admin is the account that sees every seller's catalogue. With the email and password
already in `.env.local` this needs no arguments (the server does not have to be stopped):

```powershell
cd C:\tile_fit\backend
.venv\Scripts\python scripts\create_admin.py
```

Sign in at `http://127.0.0.1:8000/#login`. The sellers sign themselves up at
`/#signup`.

## B10. Run the tests (optional)

```powershell
cd C:\tile_fit\backend
.venv\Scripts\python -m pytest -q -p no:warnings
```

The tests that use the database need `MARBLE_TEST_DATABASE_URL` (B6). The whole suite takes
a while: for a quick check run `tests\test_database.py` alone, which proves the Postgres
login and the revisions. The tests load no GPU model. The backup tests need Postgres' own `pg_dump` and `pg_restore` on the `PATH` (B2). The
frontend's tests:

```powershell
cd C:\tile_fit\frontend
npm run test
```

## B11. Frontend development (optional)

For working on the screens, run the Vite dev server beside the backend. It reloads on every
edit and sends `/api` and `/files` to the backend on port 8000:

```powershell
cd C:\tile_fit\frontend
npm run dev
```

Open `http://localhost:5173`. The backend must be running too.

## B12. Keep it online from this PC (optional)

A Windows scheduled task starts the server with the PC, also when nobody signs in, and
starts it again when it stops; a second one makes the nightly backup. As administrator:

```powershell
cd C:\tile_fit
powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1
powercfg /change standby-timeout-ac 0
```

The server's messages are in `backend\serve.log`. For the public address (the Cloudflare
tunnel) and the backup's folder (`MARBLE_BACKUP_DIR`) follow the README, "Keeping it online
from this PC". After a backend edit, end the server's `python.exe`: the task starts it
again in about ten seconds. `install_tasks.ps1 -Remove` takes both tasks away.

## B13. Connect the GPU PCs

The GPU PCs need the app's public `https://` address (the tunnel above) and the key from
B6. Then follow [connect-gpu-pcs.md](connect-gpu-pcs.md), Part 2 on each GPU PC. Part 3
of that guide (switching the app to `MARBLE_GPU=workers`) is already done by B6: only
restart the app. When a worker's window says `connected again`, upload a room to try it.

---

# When something is wrong

| What you see | What to do |
|---|---|
| `MARBLE_DATABASE_URL is not set` | The settings file is not where the app looks: it must be `.env.local` in the **repository root**, not in `backend/`. On Windows check that it is not `.env.local.txt` |
| `password authentication failed for user "marble"` | The password in `.env.local` is not the one given to `create role`. Reset it (`alter role marble password '...'`) and fix the file |
| `connection refused` / `could not connect to server` | Postgres is not running: Ubuntu `sudo systemctl start postgresql`, Windows `Start-Service postgresql-x64-17` (as administrator) |
| `database "marble" does not exist` | Step A3 / B3 was skipped, or the database name in the address is different |
| `psql` is not found on Windows | Step B2's `PATH` change: open a new PowerShell, or run the two `$pg` lines again |
| The page at `:8000` is a JSON `Not Found` | `frontend/dist` did not exist when the server started: build it (A7 / B7) and restart the server |
| `Port 8000` already in use | Another copy of the server runs. On Windows the scheduled task of B12 may be it: it holds the port while it runs |
| An upload says the scanner is not connected | No GPU PC is connected: start a worker on one (A13 / B13), or look at its log. The app itself must have `MARBLE_GPU=workers` and a `MARBLE_WORKER_KEY` in `.env.local`, and be restarted after it was added |
| A worker says `the app does not know this key` | The key differs between the two `.env.local` files, is shorter than 24 characters, or the app was not restarted |
| Scans take 16-90 s instead of a few | That is the GPU PC, not this one: its card memory is full (`nvidia-smi` there). See [gpu_req.md](gpu_req.md) |
| Every upload is "waiting" and nothing is scanned | Open the app's public address on a GPU PC: if Cloudflare blocks it, the worker cannot reach the app. More in [connect-gpu-pcs.md](connect-gpu-pcs.md) |
| `Cannot reach the server.` in the browser while `npm run dev` | The backend is not running on port 8000 |
| The first sign-in fails | Run the admin step (A9 / B9) again. The password needs at least 10 characters. `--force` resets the password of an account that exists |

# Where to go next

- [README.md](../README.md): what the app does, every `MARBLE_*` switch, the API, the backup.
- [PROJECT.md](PROJECT.md): where things are and where new code goes.
- [connect-gpu-pcs.md](connect-gpu-pcs.md): scanning on other PCs.
- [gpu_req.md](gpu_req.md): which card, and how much memory.
