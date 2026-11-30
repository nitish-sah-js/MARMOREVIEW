# Marble Visualizer: the project on one page

Where things are, where new code goes, and which test stops it going in the wrong place.
This page stays short on purpose; the last section says where the detail is.
`backend/tests/test_project_doc.py` keeps it true: every path below exists, and every
router and service is named.

## What it is

A seller keeps a catalogue of stone and tile. A customer uploads a photo of a room and
sees a tile laid on its floor, walls and countertops, in perspective and at real size.
Wrong surfaces are fixed by hand in the editor; a surface can be split into parts with
their own tiles.

Two programs in one repository:

- `backend/`: FastAPI and SQLModel on SQLite (Python 3.12). It holds the accounts, the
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

## Folder map

```
backend/app/__init__.py                 reads the settings file (.env.local) before any module
backend/app/main.py                     the app only: middleware, error handler, model warm-up, routers, frontend/dist
backend/app/errors.py                   the one answer to an error nobody planned for
backend/app/schemas.py                  the request bodies of the room endpoints
backend/app/products.py                 what a product may be: limits, defaults, the texture cache
backend/app/auth.py                     passwords, sessions, and who may see what
backend/app/models.py                   the tables, and the small SQLite migration
backend/app/storage.py                  the files, behind one BlobStore interface
backend/app/api/accounts.py             signup, login, logout, the profile
backend/app/api/catalogue.py            the sellers' products and libraries, the admin's views of them
backend/app/api/rooms.py                a room: upload, scan, its surfaces and splits
backend/app/api/editor.py               the manual editor: segment, loops, the edge, its preview
backend/app/api/compose.py              the room view: every chosen surface drawn with its tile
backend/app/api/admin_rooms.py          the admin's rooms and the real-room benchmark
backend/app/api/files.py                /files (who may have a file) and the health check
backend/app/services/scanning.py        the upload's models; finding a room and its scan again
backend/app/services/geometry_cache.py  the depth points, the floor, the walls' frame, cached
backend/app/services/scaling.py         the room's one scale
backend/app/services/selections.py      the editor's masks and what each edit added and cut
backend/app/services/drawing.py         the render order, a split's parts, a hand-drawn worktop's faces
backend/app/services/cladding.py        a clad object: its faces, their grid, their light
backend/app/pipeline/                   the vision and the render: arrays in, arrays out, no request
backend/scripts/                        one-off tools: the admin account, audits, acceptance runs, fixtures
backend/tests/                          pytest; tests/reference and tests/reference_compose are pixel references
backend/storage/                        dev data (database, uploads, renders); gitignored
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
docs/                                   this page, the acceptance records, the plans
samples/                                synthetic slabs and rooms for trying it out
```

## Where new code goes

| You are adding | It goes in | And then |
|---|---|---|
| a new route | `backend/app/api/<subject>.py`. A new subject is a new file with its own `router`, included in `main.py` | Add its row to the README's API table, and refresh `routes.json` (see the gates). A route that takes an id re-checks the owner and answers 404 for somebody else's row |
| a new room rule | `backend/app/services/` when two endpoints share it and it knows about rooms; `backend/app/pipeline/` when it is maths on arrays | A service may raise the HTTP status the endpoint answers. A pipeline function never sees a request |
| a new screen | `frontend/src/pages/<Name>.tsx` for the markup, `frontend/src/hooks/use<Name>.ts` for its requests and state | Add the page to `Page` and `pageOf` in `lib/shell.ts` |
| a new request | a function in `frontend/src/api/<subject>.ts` | Give it a row in `ARGS` of `apiContract.test.ts`, and call it from a hook, never from a page |
| a new column | `backend/app/models.py` | Add a line to `models._migrate`: SQLite has no auto-migration |
| a new setting | `backend/app/pipeline/config.py`, read when asked for, never at import | Name it in the README; `test_readme.py` fails until you do |

## The layer rules and the tests that enforce them

Each layer uses only the ones below it.

| Layer | May not | Held by |
|---|---|---|
| `app/api/` (endpoints) | import `app.main` | `test_layers.py` |
| `app/services/` (room logic) | import `app/api` or `app.main` | `test_layers.py` |
| `app/pipeline/` (vision, render) | import `fastapi` or `starlette` | `test_layers.py` |
| `pages/`, `components/` | call the API (its types and `ApiError` are fine); a page may not pass 500 lines | `layers.test.ts` |
| `lib/` | import React | `layers.test.ts` |

Three more nets exist so files can be moved without fear:

- `test_names.py` fails on a name no statement binds, and on an unused import in the new
  modules. There is no linter; this is what catches a helper left behind by a move.
- `test_script_imports.py` fails when a script imports a name the app no longer has.
- `test_compose_reference.py` and `test_reference.py` compare renders pixel by pixel.

## What happens on an upload, and on a compose

Upload, `POST /api/rooms` (`api/rooms.py`, `create_room`):

1. The photo is decoded, shrunk and saved; the focal length comes from its EXIF block.
2. `scanning.estimate_geometry`: the depth model gives a 3D point per pixel, cached per room.
3. `scanning.scan_room`: the label model names each pixel, `pipeline/layout.py` fits the
   planes, `pipeline/coverage.py` gives each surface its alpha. Saved as `scan.json` plus PNGs.
4. `scanning.decompose_room`: the room's lighting, cached for the render.
5. The `Room` row is written and the scan goes back to the browser.

Compose, `POST /api/rooms/{id}/compose` (`api/compose.py`):

1. `scanning.find_room` and `ok_scan` load the room and its scan (404, 409).
2. The scan is put in the room's scale (`roomscale.scaled_scan`) and the walls in one frame
   (`geometry_cache.wall_frames`).
3. Surfaces are drawn in `drawing.render_key` order: floor, walls, clad objects, countertops.
   Each outline is straightened, split into its parts (`drawing.parts`) and drawn by
   `render_surface`; a worktop and its faces by `countertop.render_worktop`.
4. The image is saved under `renders` and its URL returned.

## The error contract

- Every failure the server answers is `{"detail": ...}` with a status. An id that is not
  yours is 404, never 403, so ids cannot be probed. A value the server refuses is 422.
- An exception nobody planned for is logged with its traceback and answered
  500 `{"detail": "Something went wrong on the server."}` (`errors.py`, `test_errors.py`).
- In the browser every request goes through `call` in `api/client.ts`, which throws
  `ApiError(message, status)`. The message is always a sentence: the server's own, a 422
  as "field: reason", or `Cannot reach the server.` with status 0.
- A 401 from a call that needs an account signs the page out (`apiClient.test.tsx`).
- A hook keeps the message (`useAsync`: busy, error, run); the page shows it with
  `ErrorNote`. A render that throws lands on `ErrorBoundary`, not a white page.

## The state rule

- The server owns the data. The browser keeps what it is showing and asks again when its
  source changes.
- The app's own state (which screen, which product, which room, the open editor) is one
  reducer, `lib/shell.ts`, tested in `shell.test.ts`.
- A page's state lives in its hook. The page is still what stays mounted: the room view
  survives a visit to the seller's page because it is hidden, not unmounted.
- State copied from a prop or the server needs a `key` or an effect that follows its
  source. Forgetting this was the "second room still shows the first" bug
  (`staleViews.test.tsx`).
- What must survive a reload is in the address (`#room=...`, `#tile=...`). There is no
  state library and no router library, on purpose.

## The naming rule

- Python: modules are `snake_case.py`. A function used from another module has no leading
  underscore. A request body's class ends in `In` (`ComposeIn`). A helper whose name is
  also a common local (`covered`, `parts`) is called through its module: `drawing.covered(...)`.
- TypeScript: components are `PascalCase.tsx`, hooks `useName.ts`, `lib/` files
  `camelCase.ts`, tests `name.test.ts(x)` in `__tests__/`.
- Words: the code says `marble` for a catalogue product and `tile` for a saved photo; the
  screen says "product" and "tile". A surface's kind is `Kind` (floor, wall, countertop).
- Persisted names never change: tables and columns, `scan.json` keys, surface ids
  (`wall-1`), route paths, `MARBLE_*` settings, the link format.

## The gates before a commit

| Gate | Command | Run it when |
|---|---|---|
| Backend tests | `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings` | Always |
| Render references | `cd backend && .venv/Scripts/python scripts/freeze_reference.py --check` | Any backend change. A deliberate pixel change is re-frozen with `--update` and said in the commit |
| Frontend | `cd frontend && npm run build && npm run test` | Any frontend change |
| Route fixture | `cd backend && FREEZE_ROUTES=1 .venv/Scripts/python -m pytest -q tests/test_routes_fixture.py` | After adding, removing or changing a route |
| Parity fixture | `cd backend && .venv/Scripts/python scripts/make_parity.py` | After changing maths the browser mirrors (homography, partition) |

## Scaling limits

One server process is assumed today. Three things stop a second one:

- The signup and login rate limits count in a module-level dict (`api/accounts.py`), so
  each process would have its own count.
- A room's scan files are guarded by thread locks (`scan.room_lock`); two processes can
  write the same scan at once.
- The texture cache is cleared only in the process that took the product edit
  (`products.clear_textures`); another process keeps drawing the old photo.

Also single-machine: SQLite, files on local disk (`storage.py` is the seam for a bucket),
and four models sharing one 6 GB GPU.

## Where the rest is written

- `README.md`: setup with the ML extras, how the scan and the render work, the API table
  and every `MARBLE_*` setting (both checked by `test_readme.py`), the known limits.
- `CLAUDE.md`: the conventions that must not break, every module of `pipeline/` in
  detail, the testing notes and the gotchas.
- `docs/acceptance-countertop.md`, `docs/acceptance-edges.md`, `docs/e1-sharpness.md`:
  what was measured on real rooms.
- `docs/superpowers/plans/`: the plans, with what was decided and why.
