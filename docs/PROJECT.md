# Marble Visualizer: the project on one page

Where things are, where new code goes, and which test stops it going in the wrong place.
This page stays short on purpose; the last section says where the detail is.
`backend/tests/test_project_doc.py` keeps part of it true: every path in the folder map
exists, every module and folder is in it, and every test and backend helper named here
exists. Whether a sentence is right is still for a person to read.

## What it is

A seller keeps a catalogue of stone and tile. With the customer beside them, the seller
uploads a photo of a room and sees a tile laid on its floor, walls and countertops, in
perspective and at real size. Only the sellers and the admin have accounts and use the app.
Wrong surfaces are fixed by hand in the editor; a surface can be split into parts with
their own tiles.

Two programs in one repository:

- `backend/`: FastAPI and SQLModel on Postgres (Python 3.12). It holds the accounts, the
  catalogues and the rooms, runs the vision models, draws the result, and serves the
  built frontend.
- `frontend/`: React 18 and TypeScript, built by Vite. One page, no router library: the
  address's `#hash` picks the screen.

## Run it

From the repository root, in Git Bash on Windows.

| Command | What it does | When you need it |
|---|---|---|
| `cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv -r requirements.txt` | Makes the Python environment | Once. The ML extras are separate: follow the README |
| `cd frontend && npm ci` | Installs the frontend's packages | Once |
| `cd frontend && npm run build` | Type-checks (`tsc`) and writes `frontend/dist` | Before the first server start, and after every frontend edit. The server picks up a new `dist` without a restart |
| `cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000` | The whole app at `http://localhost:8000` | To use it. Restart it after a backend edit |
| `cd frontend && npm run dev` | The frontend on port 5173 with hot reload; `/api` and `/files` go to port 8000 | While editing screens |
| `cd backend && .venv/Scripts/python scripts/create_admin.py` | Makes the admin account (email and password from `.env.local`) | Once per database |
| `powershell -ExecutionPolicy Bypass -File backend\scripts\install_tasks.ps1` (administrator) | The server starts with the PC, the backup runs every night | Once, on the PC that serves the sellers (README, "Keeping it online from this PC") |

The rows are in a Postgres database, named by `MARBLE_DATABASE_URL` in `.env.local` (without it
the server does not start); the tests use `MARBLE_TEST_DATABASE_URL`. The README says how to make both.

## Folder map

```
backend/app/__init__.py                 reads the settings file (.env.local) before any module
backend/app/main.py                     the app only: middleware, error handler, model warm-up, routers, frontend/dist
backend/app/worker.py                   a GPU worker, a program of its own: takes jobs from the app, brings the scans
backend/app/errors.py                   the one answer to an error nobody planned for
backend/app/logs.py                     what the app and the workers write in the terminal
backend/app/schemas.py                  the request bodies of the room endpoints
backend/app/products.py                 what a product may be: limits, defaults, the texture cache
backend/app/auth.py                     passwords, sessions, and who may see what
backend/app/models.py                   the tables, and the database they live in (Postgres)
backend/app/storage.py                  the files: this machine's disk, and the bucket that mirrors it
backend/app/seller_training.py          the sellers' training corpus: uploads, replaced photos, edits
backend/app/training.py                 the log of room scans and hand fixes (customers' photos: mind retention)
backend/app/benchmark.py                the real-room benchmark's rooms, frozen as ground truth
backend/app/api/accounts.py             signup, login, logout, the profile
backend/app/api/catalogue.py            the sellers' products, the admin's views of them
backend/app/api/tilescan.py             the tile scan: where the tile is in a seller's photo, and its preview
backend/app/api/rooms.py                a room: upload, scan, its surfaces and splits
backend/app/api/editor.py               the manual editor: segment, loops, the edge, its preview
backend/app/api/compose.py              the room view: every chosen surface drawn with its tile
backend/app/api/presets.py              preset rooms: a seller's own, the admin's demo rooms and who has them, a copy to start from
backend/app/api/admin_rooms.py          the admin's rooms, the real-room benchmark, the model check
backend/app/api/files.py                /files (who may have a file) and the health check
backend/app/api/workers.py              what the GPU workers ask (a key, not a session)
backend/app/api/phone_upload.py         the QR's link: the phone's one photo, its visit, the computer's poll for it
backend/app/services/scanning.py        the upload's models; finding a room and its scan again
backend/app/services/geometry_cache.py  the depth points, the floor, the walls' frame, cached
backend/app/services/scaling.py         the room's one scale
backend/app/services/room_files.py      a room's files in the bucket: copied there, fetched back; an old room made slim
backend/app/services/presets.py         a preset: who may start from it, and the copy they get
backend/app/services/room_record.py     what is kept of a room for the admin: the tiles laid, the last picture
backend/app/services/scan_queue.py      the line for the GPU: one room scanned at a time
backend/app/services/phone_upload.py    the QR's codes, and the photo on its way from the phone
backend/app/services/label_check.py     the model check: the label model's floor / wall / countertop against ours
backend/app/services/gpu.py             where the models run: here or on the workers; checks what a worker sends
backend/app/services/job_board.py       the jobs waiting for a worker, and who is at which
backend/app/services/wire.py            how a job and its answer travel: one zip
backend/app/services/selections.py      the editor's masks and what each edit added and cut
backend/app/services/drawing.py         the render order, a split's parts, a hand-drawn worktop's faces
backend/app/services/cladding.py        a clad object: its faces, their grid, their light
backend/app/pipeline/                   the vision and the render: arrays in, arrays out, no request
backend/migrations/                     the revisions that make and change the tables (Alembic)
backend/scripts/                        one-off tools: the admin account, the backup, start with the PC, audits, acceptance runs, fixtures
backend/tests/                          pytest; tests/reference and tests/reference_compose are pixel references
frontend/src/main.tsx                   mounts the app inside ErrorBoundary and AuthProvider
frontend/src/App.tsx                    which screen is shown, and with what
frontend/src/auth.tsx                   the signed-in account
frontend/src/api/                       every call to the server: client.ts, types.ts, one file per subject
frontend/src/hooks/                     the requests and the state they feed; one hook per page
frontend/src/lib/                       pure logic, no React: geometry, splits, links, shell.ts (the app's state)
frontend/src/components/                the parts screens share
frontend/src/pages/                     the screens: markup only
frontend/src/__tests__/                 vitest
frontend/src/__fixtures__/              the backend's own answers: parity.json, routes.json
frontend/src/test/                      the tests' setup
docs/                                   this page, the acceptance records, the plans
samples/                                synthetic slabs and rooms for trying it out
```

`backend/storage/` (uploads, scans, renders) appears when the app first runs.
It is dev data and git ignores it.

## Where new code goes

| You are adding | It goes in | And then |
|---|---|---|
| a new route | `backend/app/api/<subject>.py`. A new subject is a new file with its own `router`, included in `main.py` | Add its row to the README's API table and refresh `routes.json` (see the gates). If the browser never calls it, add it to `NOT_CALLED_BY_THE_BROWSER` in `apiContract.test.ts`. A route that takes an id (a product, a room) re-checks the owner and answers 404 for somebody else's row: `auth.owned_marble`, `scanning.own_room`. Every route but signup, login, logout and health needs a session |
| a new room rule | `backend/app/services/` when two endpoints share it and it knows about rooms; `backend/app/pipeline/` when it is maths on arrays | A service may raise the HTTP status the endpoint answers. A pipeline function never sees a request |
| a new screen | `frontend/src/pages/<Name>.tsx` for the markup, `frontend/src/hooks/use<Name>.ts` for its requests and state | Add the page to `Page` and `pageOf` in `lib/shell.ts`, and render it in `App.tsx` |
| a new request | a function in `frontend/src/api/<subject>.ts` | Give it a row in `ARGS` of `apiContract.test.ts`, and call it from a hook, never from a page |
| a new column or table | `backend/app/models.py` | Write its revision: `cd backend && .venv/Scripts/alembic revision --autogenerate --rev-id <next> -m "what changed"`, and read it. `test_database.py` fails until the models and `backend/migrations` agree |
| a new setting | `backend/app/pipeline/config.py`, read when asked for, never at import | Name it in the README; `test_readme.py` fails until you do |

## The layer rules and the tests that enforce them

Each layer uses only the ones below it.

| Layer | May not | Held by |
|---|---|---|
| `app/api/` (endpoints) | import `app.main` | `test_layers.py` |
| `app/services/` (room logic) | import `app/api` or `app.main` | `test_layers.py` |
| `app/pipeline/` (vision, render) | import `app/api`, `app/services`, `app.main`, `fastapi` or `starlette` | `test_layers.py` |
| `pages/`, `components/` | call the API (its types and `ApiError` are fine); a page may not pass 500 lines | `layers.test.ts` |
| `lib/` | import React | `layers.test.ts` |

Three more nets exist so files can be moved without fear:

- `test_names.py` fails on a name no statement binds, and on an unused import in the new
  modules. There is no linter; this is what catches a helper left behind by a move.
- `test_script_imports.py` fails when a script imports a name the app no longer has.
- `test_compose_reference.py` and `test_reference.py` compare renders pixel by pixel.

## What happens on an upload, and on a compose

Upload, `POST /api/rooms` (`api/rooms.py`, `create_room`):

1. The photo is decoded, shrunk and saved. The focal length is the photo's EXIF one (the
   browser sends the file's head along as `exif_head`), else the depth model's, else a default.
2. `scanning.estimate_geometry`: the depth model gives 3D points on a grid over the photo,
   cached per room.
3. `scanning.scan_room`: the label model names each pixel, `pipeline/layout.py` fits the
   planes, `pipeline/objects.py` redraws the objects' outlines, `pipeline/coverage.py` gives
   each surface its alpha. Saved as `scan.json` plus PNGs, and copied once to the training
   log. Without the depth model or the label model the scan is `unavailable` and only the
   manual editor works.
4. `scanning.decompose_room`: the room's lighting, cached for the render.
5. The `Room` row is written and the scan goes back to the browser.

Compose, `POST /api/rooms/{id}/compose` (`api/compose.py`):

1. `scanning.own_room` and `ok_scan` load the caller's room and its scan (404, 409). Every layer's
   product is checked with `auth.owned_marble`: a caller may only lay a product they may see.
2. The scan is put in the room's scale (`roomscale.scaled_scan`) and the walls in one frame
   (`geometry_cache.wall_frames`).
3. Surfaces are drawn in `drawing.render_key` order: floor, walls, clad objects, countertops.
   A plain surface's outline is straightened, split into its parts (`drawing.parts`) and
   drawn by `render_surface`; a clad object's faces are drawn as stored; a worktop and its
   faces by `countertop.render_worktop`.
4. With `MARBLE_BAND=on`, `band.retone` re-tones the rim around objects (off by default).
5. The image is saved under `renders` and its URL returned.

## The error contract

- Every failure the server answers is `{"detail": ...}` with a status. An endpoint that
  refuses a request raises `HTTPException` with a sentence: 400 for a request it cannot
  use, 404 for an id that is not there or not yours (never 403, so ids cannot be probed),
  409 for a room that has no automatic scan. A body FastAPI itself refuses is a 422 that
  lists the fields.
- An exception nobody planned for is logged with its traceback and answered
  500 `{"detail": "Something went wrong on the server."}` (`errors.py`, `test_errors.py`).
- In the browser every request goes through `call` in `api/client.ts`, which throws
  `ApiError(message, status)`. The message is the server's own sentence, a 422 as
  "field: reason", the status line (`502 Bad Gateway`) when the answer carries no
  `detail`, or `Cannot reach the server.` with status 0.
- A 401 from a call that needs an account signs the page out (`apiClient.test.tsx`).
- A hook keeps the message (`useAsync`: busy, error, run); the page shows it with
  `ErrorNote`. A render that throws lands on `ErrorBoundary`, not a white page.

## The state rule

- The server owns the data. The browser keeps what it is showing and asks again when its
  source changes.
- The app's own state (which screen, which product, which room, the open editor) is one
  reducer, `lib/shell.ts`, tested in `shell.test.ts`.
- A page's state lives in its hook. The page is still what stays mounted: while signed
  in, the room view survives a visit to the seller's page because it is hidden, not
  unmounted. (Signed out, the seller's address shows the sign-in page alone, and the
  room is reopened from its link.)
- State copied from a prop or the server needs a `key` or an effect that follows its
  source. Forgetting this was the "second room still shows the first" bug
  (`staleViews.test.tsx`).
- What must survive a reload is in the address (`#room=...`, `#tile=...`); the one
  preference kept in `localStorage` is the editor's dot size (`mv.dotScale`). There is
  no state library and no router library, on purpose.

## The naming rule

- Python: modules are `snake_case.py`. A function used from another module has no leading
  underscore. A request body's class ends in `In` (`ComposeIn`). A helper whose name is
  also a common local (`covered`, `parts`) is called through its module: `drawing.covered(...)`.
- TypeScript: components are `PascalCase.tsx`, hooks `useName.ts`, `lib/` files
  `camelCase.ts`, tests end in `.test.ts` or `.test.tsx` and live in `__tests__/`.
- Words: the code says `marble` for a catalogue product; the screen says "product" and
  "tile". A surface's kind (floor, wall, countertop) is `Kind`
  in the browser and `products.Surface` on the server.
- Persisted names never change: tables and columns, `scan.json` keys, surface ids
  (`wall-1`), route paths, `MARBLE_*` settings, the link format.

## The gates before a commit

| Gate | Command | Run it when |
|---|---|---|
| Backend tests | `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings` | Always. The tests that use the database need `MARBLE_TEST_DATABASE_URL` |
| Render references | `cd backend && .venv/Scripts/python scripts/freeze_reference.py --check` | Any backend change. A deliberate pixel change is re-frozen with `--update` and said in the commit |
| Room view references | `cd backend && FREEZE_COMPOSE=1 .venv/Scripts/python -m pytest -q -p no:warnings tests/test_compose_reference.py` | Only after a deliberate change to what the room view draws: it rewrites `tests/reference_compose` |
| Isolation audit | `cd backend && .venv/Scripts/python scripts/audit_isolation.py --run` | After touching accounts, ownership or `/files`. It walks the API over real HTTP as one seller with another's ids |
| Frontend | `cd frontend && npm run build && npm run test` | Any frontend change |
| Route fixture | `cd backend && FREEZE_ROUTES=1 .venv/Scripts/python -m pytest -q tests/test_routes_fixture.py` | After adding, removing or changing a route |
| Parity fixture | `cd backend && .venv/Scripts/python scripts/make_parity.py` | After changing maths the browser mirrors (homography, partition) |
| Real-room benchmark | `cd backend && .venv/Scripts/python scripts/benchmark.py --run --split holdout`, then `--compare A.json B.json` | Any change judged on real rooms (a model, a threshold, the drawn outlines). Loads the models: nothing else on the GPU. Judge on the holdout (`scripts/benchmark_holdout.json`), never tune on it |

## Scaling limits

The GPU work can go to any number of workers (`MARBLE_GPU=workers`, `backend/app/worker.py`).
The app itself is one server process. Four things stop a second one:

- The jobs of the workers and the line for the GPU are in this process's memory
  (`job_board.board`, `services/scan_queue.py`, `services/phone_upload.py`).
- The signup and login rate limits count in a module-level dict (`api/accounts.py`), so
  each process would have its own count.
- A room's scan files are guarded by thread locks (`scan.room_lock`); two processes can
  write the same scan at once.
- The texture cache is cleared only in the process that took the product edit
  (`products.clear_textures`); another process keeps drawing the old photo.

The files are on local disk (`storage.py` is the seam for a bucket). Without workers each
process loads its own copy of the four models, and one copy already fills the 6 GB card.

## Where the rest is written

- `README.md`: setup with the ML extras, how the scan and the render work, the API table
  and every `MARBLE_*` setting (both checked by `test_readme.py`), the known limits.
- `CLAUDE.md`: the conventions that must not break, every `pipeline/` module in detail, the tests, the gotchas.
- `docs/acceptance-countertop.md`, `docs/acceptance-edges.md`, `docs/e1-sharpness.md`:
  what was measured on real rooms. `docs/train-on-another-gpu.md`: training the label model on corrected rooms.
- `docs/superpowers/plans/`: the plans, with what was decided and why; `specs/2026-12-15-database-design.md`: the database's design.
