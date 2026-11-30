# Project Structure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Marble Visualizer a structure a second developer can work in (clear folders, logic out of the UI, one error contract, one state rule, a checked API contract, one project document) without changing a pixel or a route.

**Architecture:** Backend becomes `api/` (routers) over `services/` (room logic lifted out of `main.py`) over `pipeline/` (untouched). Frontend becomes `api/` (client) + `lib/` (pure logic) + `hooks/` (data and state) under `pages/` and `components/` that only render. Every move is cut-and-paste behind safety nets that are built first; no behaviour changes ride along with a move.

**Tech Stack:** Python 3.12, FastAPI, SQLModel, pytest; React 18, TypeScript 5.6, Vite, vitest. No new runtime dependency on either side.

**Spec:** the owner's nine asks (section "The nine asks" below) and the red-team record at the end of this file. There is no separate spec document.

## Status (2026-11-30)

- **All five phases are done and merged into `main`** (a fast-forward from branch
  `project-structure`, on the owner's word, 2026-12-01). Nothing is pushed.
- Phase 4 result: `docs/PROJECT.md` is the one page (227 lines), kept true by
  `backend/tests/test_project_doc.py`; the README's layout section points at it. One-off
  reports (`vulture` over `backend/app`, `knip` over `frontend/src`, neither installed in
  the project) found five backend functions and eight frontend exports with no use: the
  functions are deleted, the exports are no longer exported, and `knip` now reports
  nothing. `Surface`, a second name for `Kind` in the browser, is gone (20 uses).
  Backend 599 passed, 8 skipped, 2 xfailed; the references match; frontend 145 passed.
- Phase 4 rulings:
  - Deleted (zero uses in `app/`, `tests/`, `scripts/`, `frontend/src`): `auth.owns`,
    `geometry.order_quad`, `layout._snap_to_photo_edge`, `slab_edge.transfer`,
    `storage.file_exists`. Three of them are in `pipeline/`: a dead function removed is
    not the restructuring the constraint forbids, and the pixel references match.
  - The naming rule needed no rename: every file and request model this plan created or
    moved already follows it. The rule is written in `docs/PROJECT.md`.
  - The document's test checks more than the plan asked: every module and folder is in
    the folder map, with its exact spelling; nothing git ignores is; the sections are
    the promised ones and none is empty; it stays under 250 lines; every test and every
    backend helper (`module.name`) it names exists. It cannot check that a sentence is
    right.
  - The fresh review of Phase 4 found the code changes safe (no deleted name is used
    anywhere; the `Surface` to `Kind` change touched only the type) and the first draft
    of the page wrong or thin in fourteen places, all corrected: a 422 where the
    endpoints answer 400, `backend/storage/` in the map (it would fail on a fresh
    clone), three modules and one folder missing, steps of the upload and the compose,
    two gates missing, the pipeline's layer rule understated, and what a new route and a
    new screen also need.
- **For the owner to decide** (still used by a test or a script, so not deleted):
  - `backend/app/pipeline/edges.py`: only `tests/test_edges.py` imports it.
  - `geometry.horizontal_plane_homography`, `geometry.detect_vanishing_point`: one test
    each, no caller in the app.
  - `drawing.hand_faces(top_plane=...)`: a parameter the function never reads; both
    endpoints pass it.
  - Three routes the browser never calls: `GET /api/health`, `GET /api/rooms/{id}/scan`,
    `GET /api/seller/tiles/{id}` (route paths may not change under this plan).
  - `scripts/edge_acceptance.py` is documented nowhere.
  - `BlobStore.exists` (`storage.py`) has no caller since `storage.file_exists` went; it
    is part of the interface a bucket store would implement, so it was left.
- **Clicked through in a real browser** (Chrome with the Claude extension, 2026-11-30)
  against a throwaway server: scratch storage, an empty settings file, one scanned real
  room copied in, test accounts made for the run, all deleted afterwards. Every request
  named here was read from the browser's network log:
  - Profile save: `PATCH /api/auth/me` 200, "Saved.", the new shop name survives a reload.
  - Admin: deactivate and make-admin are each `PATCH /api/admin/sellers/{id}` 200 and the
    row updates.
  - Seller: sign up, add a product with a photo, *See it in a room* (`#tile=`).
  - Room view from a room link: the compose draws floor and walls, before / after slider.
  - Split editor: draw a line, drag an end past the other (the parts keep their numbers),
    Ctrl+Z twice, Ctrl+Y twice; every `PUT .../splits` 200 and the picture follows.
  - Fix a surface: the chooser asks which wall; the editor opens on the scan's outline
    (`/selection`); a cut loop with Snap off; Ctrl+Z and Ctrl+Y move Undo / Redo.
  - The save that answers late: with the save's answer held back 6 s, *Back to my room*
    was pressed 0.5 s after *Use this surface*; the room view still took the result and
    drew again (the Phase 3 defect, now seen fixed in the page).
  - An ended session: a profile save answered 401 and the page went to the sign-in page;
    so did the admin page when its six lists answered 401.
  - The same photo twice: every photo input is empty after a choice, and the same room
    photo uploaded twice made two `POST /api/rooms`.
  - A visitor's own tile (*Try my own tile*) and a room link opened with it.
  - No console error on any of these pages.
- Not checked in the browser: a phone-width layout (the window would not resize; no CSS
  file changed in this plan), the countertop's slab controls, the Edge tool, deleting
  with the crosses, the benchmark button.
- Found while clicking, both older than this plan (same code in the baseline commit), and
  fixed on the owner's word on 2026-12-01, each seen fixed in the browser:
  - A room link opened by someone who can see no tile shows the empty catalogue and no
    reason: the message ("This room link needs a tile we can't see") is set, then cleared
    by the catalogue's own refresh when the sign-in state arrives. An admin with no
    products of their own cannot open a room from the admin page's *Open* link.
    Fixed: why a link could not be opened is kept apart from the catalogue's own error
    (`useCatalogue`'s `setNotice`), lasts until the address changes or a tile is picked,
    and the admin's room link falls back to every seller's products
    (`roomLinkNotice.test.tsx`).
  - The visitor's *Sign in* link in the top bar wraps onto two lines. Fixed: `.shop-link`
    was a 34 px square from when it held an icon.
- Phase 3 result: `src/api/`, `src/lib/`, `src/hooks/`; the app's state is one tested
  reducer; no page or component calls the API and no page passes 500 lines
  (`src/__tests__/layers.test.ts`). RoomView 826 lines to 440, SellerConsole 785 to 392,
  Visualize 767 to 384, Admin 352 to 247, App 263 to 123. 143 frontend tests pass (116
  before the phase), every earlier page test with its assertions unchanged.
- Phase 3 was not verified in a browser when it was written (none was connected); the
  click-through above was done afterwards, on the finished branch.
- Phase 3 rulings:
  - One hook per page (`useRoomView`, `useVisualize`, `useSellerConsole`, `useAdmin`), each
    the page's logic moved verbatim, not the smaller hooks the plan named
    (`useSplitHistory`, `useRoomLayers`, `useTileForm`): cutting the logic into smaller
    pieces changes closures and effect order, which needs the browser check that could not
    be done. The hooks are about 500 lines each and hand 50 to 60 names to the page; that
    is the next thing to cut.
  - A page may import `ApiError` (the failure a call throws), not `api` (the calls).
  - `PhotoInput` empties the input for all seven photo inputs. Two of them (the manual
    editor's) did not before: the same photo could not be chosen there twice.
  - The stepper shared by `AdjustPanel` and `SellerConsole` was not extracted.
  - The fresh review of Phase 3 found one important defect, now fixed with a test: the
    reducer dropped the editor's result when "Back to my room" was pressed while the save
    was in flight (the old code handed it over from its closure). `fixDone` now carries
    the saving editor's own room and kind. It also found that a profile save with an
    ended session did not sign the page out (fixed: `PATCH /api/auth/me` now does) and
    that the page hooks exported names nothing imports (fixed).
  - Left as it is, on purpose: `useSellerConsole`'s own 401 branch ("Your session has
    ended") is now reached only when no `AuthProvider` is mounted, and sends one extra
    `POST /api/auth/logout` when one is. `useLinks` follows the address again if
    `useCatalogue`'s callbacks ever stop being stable.
- The work that was uncommitted on `main` is the first commit of the branch
  (`baseline: the work in progress as it stood on 2026-11-30`); `fall_image/` was left out.
- Phase 2 result: `main.py` 1,679 lines to 96. Full suite 588 passed, 8 skipped, 2 xfailed
  (504 before the plan); the reference images match; two real rooms render byte-identical
  before and after (18 of 18 files); the isolation audit over real HTTP holds; the route
  set is unchanged.
- Rulings made while executing:
  - The compose references live in `tests/reference_compose/`, not `tests/reference/compose/`:
    `scripts/freeze_reference.py` treats every folder under `tests/reference/` as a variant.
  - `ErrorBoundary` takes an optional `onReload` (default: reload the page), so its
    button can be tested without replacing `window.location`.
  - Task 6's "prove it bites" is a permanent test (`test_a_name_the_app_does_not_have_is_found`)
    instead of a temporary rename in `main.py`.
  - The request models are at `app/schemas.py`, not `app/api/schemas.py`: `save_clad` takes
    one, and a service may not import the endpoints (`tests/test_layers.py`).
  - The service modules are `scanning`, `scaling`, `selections`, `drawing`, `cladding`
    (the plan said `room_scan`, `scale`, `selection`, `compose`, `clad`): each of those
    is a local variable name in the endpoints, and `compose` is an endpoint.
  - Moved helpers are called through their module (`drawing.covered(...)`), not imported
    by name: `covered`, `parts`, `edits` are local names where they are used.
  - `_get_room` is `scanning.find_room`: an endpoint is already named `get_room`.
  - The catalogue's own `/api/admin/*` routes stay in `api/catalogue.py` with the helpers
    they share; the admin's rooms and benchmark are `api/admin_rooms.py`.
  - Two things the plan did not have: `tests/test_names.py` (no linter exists; a moved
    helper would fail only when its line ran), and the per-commit gate was the structural
    tests plus the pixel tests, with the full suite at each task's end.
  - The 405 was confirmed against a running server with `curl` (`PUT` 405, `PATCH` 200
    on both routes). The browser click-through of Task 1 Step 5 is still owed: no test
    browser was connected.
  - The fresh review of Phase 2 found no critical or important defect; its four minor
    findings are fixed (the diagnostic scripts set up logging themselves, four imports
    hidden by a local name are gone and the name check now sees that case, stale comments).

## Global Constraints

- **Nothing a seller can see changes before 2026-12-06** except Phase 0. Phases 1-4 start after the first paying seller (TELOS G0), or on the owner's word.
- Route paths, HTTP methods, status codes and the `{"detail": ...}` error body do not change. `tests/test_readme.py` checks the README's API table against the code in both directions.
- Persisted names do not change: table and column names, `scan.json` keys, surface ids (`wall-1`, `counter-1-edge`), `/files/{kind}`, the `mv_customer` cookie, `mv.dotScale`, every `MARBLE_*` variable, snake_case JSON fields, the `#room=` / `#tile=` link format.
- `backend/app/pipeline/` is not restructured. `layout.py` stays one file.
- **A moved name is retargeted in the same commit, never re-exported.** `monkeypatch.setattr` must target the module where the name is looked up at call time. Example: `main.render_surface` is patched today because `compose` calls the copy imported into `main`; once `compose` lives in `app/api/compose.py` the patch target is `app.api.compose.render_surface`. A re-export from `main` would leave `tests/test_model_memory.py:110-114` green while patching nothing.
- Each move commit also updates the names it moved in `README.md` (section "Project layout") and `CLAUDE.md`.
- One commit per task step group; a deliberate pixel change is out of scope, so `freeze_reference.py --update` is never run by this plan.
- Project commands stay as `CLAUDE.md` gives them (`npm` in `frontend/`, `.venv/Scripts/python` in `backend/`).

**Gates** (named in the tasks below):

| Gate | Command | Passes when |
|---|---|---|
| BE | `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings` | no failures, and no more skips than the baseline recorded in Task 3 |
| REF | `cd backend && .venv/Scripts/python scripts/freeze_reference.py --check` | every image matches |
| FE | `cd frontend && npm run build && npm run test` | tsc clean, vitest green |
| ISO | `cd backend && .venv/Scripts/python scripts/audit_isolation.py --run` | no leak reported |

## Review Focus

Failure modes the nine asks imply and no existing test exercises, most likely first. Each is pinned to a task.

1. A form is submitted with a bad value and the server answers 422: the seller should read "width_mm: Input should be greater than 0", not a JSON dump. Today `api.ts:229` shows `JSON.stringify(body.detail)`. Pinned in Task 2.
2. A component throws while rendering: the page should say so and offer a reload (the room link is in the address bar), not go blank. No error boundary exists. Pinned in Task 2.
3. A session expires while a seller is working: the next seller call answers 401 and the sign-in page should appear. A wrong *current password* also answers 401 (`accounts.py:197`) and must not sign the seller out. Pinned in Task 11.
4. The server is unreachable mid-session: every caller should get one plain message, not an unhandled rejection with the browser's own text. Pinned in Task 11.
5. A file is moved and a diagnostic script still imports the old name: seven scripts import private names from `main` and no test imports any script, so this breaks silently today. Pinned in Task 6.

## The nine asks

| # | Ask | Where it lands |
|---|---|---|
| 1 | Clean folder structure | Tasks 7-10 (backend), 11-12 (frontend) |
| 2 | Business logic out of UI components | Tasks 13-14, enforced by a test |
| 3 | Remove duplicate and dead code | Tasks 3, 5, 11, 15 |
| 4 | Consistent naming | Task 15 (rule), applied in every move task |
| 5 | Error handling everywhere | Tasks 2, 7, 11 |
| 6 | Reusable components | Task 14 |
| 7 | State management | Task 13 |
| 8 | Scalable API structure | Tasks 3, 4, 10 |
| 9 | One project document | Task 16 |

## Target structure

```
backend/app/
  __init__.py        unchanged (reads .env.local before any module)
  main.py            the app: middleware, model preload, include_router, static mount
  errors.py          the one handler for unexpected errors
  products.py        product limits and defaults, the texture cache
  auth.py models.py storage.py benchmark.py training.py seller_training.py   unchanged
  api/               routers: read the request, check the owner, call a service, shape the answer
    schemas.py  accounts.py  catalogue.py  admin.py  rooms.py  editor.py  compose.py  files.py
  services/          room logic lifted out of main.py; never imports api/
    geometry_cache.py  scale.py  selection.py  room_scan.py  clad.py  compose.py
  pipeline/          unchanged
frontend/src/
  api/               client.ts types.ts accounts.ts catalogue.ts admin.ts rooms.ts index.ts
  lib/               pure logic, no React: homography partition scale image keys editHistory
                     restore surfaceGroups edgeProfiles roomUpload shell
  hooks/             data and state: useAsync useCatalogue useSplitHistory useRoomLayers ...
  components/        render only
  pages/             render only
  __fixtures__/      unchanged location (make_parity.py writes here)
docs/PROJECT.md      the one project document
```

---

## Phase 0: before 2026-12-06 (about half a day)

### Task 1: Profile and seller updates use PATCH

**Files:**
- Modify: `frontend/src/api.ts:244-248` (helpers), `:306-307`, `:347-348`
- Test: `frontend/src/__tests__/apiMethods.test.ts` (new)

**Interfaces:**
- Produces: `patch(body: unknown): RequestInit` beside `json` and `put` in `api.ts` (method `"PATCH"`, JSON content type).

- [ ] **Step 1: Write the failing test.** Stub `fetch` to resolve `{ ok: true, json: async () => ({}) }` and assert:

```ts
await api.updateProfile({ display_name: "A" });
expect(fetchMock).toHaveBeenLastCalledWith("/api/auth/me", expect.objectContaining({ method: "PATCH" }));
await api.updateSeller("s1", { is_active: false });
expect(fetchMock).toHaveBeenLastCalledWith("/api/admin/sellers/s1", expect.objectContaining({ method: "PATCH" }));
```

- [ ] **Step 2: Run** `cd frontend && npm run test -- src/__tests__/apiMethods.test.ts`. Expected: FAIL, method is `"PUT"`.
- [ ] **Step 3: Add `patch()` and use it in `updateProfile` and `updateSeller`.**
- [ ] **Step 4: Run the same command.** Expected: PASS. Then gate FE.
- [ ] **Step 5: Confirm in the running app.** Start the server (`CLAUDE.md` "Server"), sign in as a seller, change the shop name in *Your account*, reload: the new name is shown. As the admin, deactivate and reactivate a seller. Both answered 405 before this task if the reading of the code is right; record what was seen.
- [ ] **Step 6: Commit** `fix: profile and seller updates send PATCH, as the routes expect`.

### Task 2: Readable request errors and an error boundary

**Files:**
- Modify: `frontend/src/api.ts:223-236` (`call`), `frontend/src/main.tsx`
- Create: `frontend/src/components/ErrorBoundary.tsx`
- Test: `frontend/src/__tests__/apiErrors.test.ts`, `frontend/src/__tests__/errorBoundary.test.tsx` (new)

**Interfaces:**
- Produces: `detailMessage(detail: unknown): string | null` exported from `api.ts`. A string returns itself. An array of `{ loc: unknown[]; msg: string }` returns `"<last loc item>: <msg>"` per item, joined with `"; "`. Anything else returns `null` and `call` keeps `"<status> <statusText>"`.
- Produces: `ErrorBoundary({ children }: { children: ReactNode })`. Fallback text exactly `Something went wrong. Reload to pick up where you were.` and a button `Reload` that calls `window.location.reload()`.

- [ ] **Step 1: Write the failing tests.**

```ts
// apiErrors.test.ts: fetch resolves { ok: false, status: 422, statusText: "Unprocessable Entity",
//   json: async () => ({ detail: [{ loc: ["body", "width_mm"], msg: "Input should be greater than 0" }] }) }
await expect(api.updateMarble("m1", { width_mm: 0 })).rejects.toMatchObject({
  status: 422, message: "width_mm: Input should be greater than 0" });
// a string detail is unchanged; a body that is not JSON (json() rejects) gives "502 Bad Gateway"
```

```tsx
// errorBoundary.test.tsx: a child that throws in render
render(<ErrorBoundary><Boom /></ErrorBoundary>);
expect(screen.getByText("Something went wrong. Reload to pick up where you were.")).toBeInTheDocument();
expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
```

- [ ] **Step 2: Run both files.** Expected: FAIL (the message is a JSON string; `ErrorBoundary` does not exist).
- [ ] **Step 3: Implement `detailMessage`, use it in `call`, write `ErrorBoundary` as a class component, wrap `<App />` with it inside `<AuthProvider>` in `main.tsx`.**
- [ ] **Step 4: Gate FE.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: readable validation errors and an error boundary`.

**Stop here until a seller has paid, or the owner says to go on.**

---

## Phase 1: the nets (about 2 days). No file moves before all four exist.

### Task 3: The API route contract

**Files:**
- Create: `backend/tests/test_routes_fixture.py`, `frontend/src/__fixtures__/routes.json`, `frontend/src/__tests__/apiContract.test.ts`
- Modify: `CLAUDE.md` (Commands: how to refresh the fixture)

**Interfaces:**
- Produces: `routes.json`, a sorted JSON array of strings `"<METHOD> <path>"` from `app.openapi()["paths"]`, path parameters written `{X}` (the `_normalise` of `tests/test_readme.py:44`), `/api/*` routes only.

- [ ] **Step 1: Record the baseline.** Run gates BE, REF, FE and write the pass / skip counts into the commit message of this task. Later gates compare against them.
- [ ] **Step 2: Write `test_routes_fixture.py`.** `test_the_fixture_matches_the_routes` builds the list and asserts it equals the file's content. With the environment variable `FREEZE_ROUTES=1` it writes the file instead and skips.
- [ ] **Step 3: Run** `FREEZE_ROUTES=1 .venv/Scripts/python -m pytest -q tests/test_routes_fixture.py`, then without the variable. Expected: skip, then PASS.
- [ ] **Step 4: Write `apiContract.test.ts`.** A table `ARGS: { [K in keyof typeof api]: Parameters<(typeof api)[K]> }` gives every method placeholder arguments (ids are the string `"ID"`), so a new `api` method without a row fails `tsc`. For each key: call it against a stubbed `fetch`, take `init?.method ?? "GET"` and the URL without its query, replace each path segment equal to `ID` with `{X}`, and assert `routes.json` contains `"<METHOD> <path>"`. A second test asserts every route in the fixture is called by some `api` method, except this allowlist: `GET /api/health`, `GET /api/rooms/{X}/scan`, `GET /api/seller/tiles/{X}`.
- [ ] **Step 5: Gate FE.** Expected: PASS (Task 1 already fixed the only mismatch; without Task 1 this test names both PATCH routes).
- [ ] **Step 6: Commit** `test: the browser's API calls are checked against the server's routes`.

### Task 4: The tenancy guard probes every method

**Files:**
- Modify: `backend/tests/test_tenancy.py:160-169`

- [ ] **Step 1: Change `test_every_seller_route_needs_a_session`** to loop over every method of every matching path (today `next(...)` takes one), count the probes, and end with `assert probed >= 21` (9 seller and 12 admin operations exist today).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest -q -p no:warnings tests/test_tenancy.py`. Expected: PASS. A route that answers anything but 401 / 403 to a visitor is a finding: stop and report it, do not widen the assertion.
- [ ] **Step 3: Commit** `test: the session guard checks every method and cannot pass empty`.

### Task 5: A pixel net over the real compose

`tests/render_cases.py:95-156` runs its own loop with its own copies of two `main` helpers and never calls `main.compose`, so gate REF says nothing about wall frames, room scale, clad groups, splits or the band. This task is the net Phase 2 moves under.

**Files:**
- Create: `backend/tests/test_compose_reference.py`, `backend/tests/reference_compose/{kitchen,split,box,scale}.png`
- Modify: `backend/tests/render_cases.py:95-109` (use `main`'s helpers instead of copies, only if gate REF stays green)

**Interfaces:**
- Consumes from `tests/test_api.py`: the `client` fixture, `_scene_room`, `_capture_renders`, `_layer`, `_post_marble`, `_dark_marble`, `_vertical_split`, `_box_room`, `_save_selection`.

- [ ] **Step 1: Write four tests**, each composing through `client.post(f"/api/rooms/{id}/compose", ...)` and taking the image from `_capture_renders` (the array before JPEG encoding):
  - `kitchen`: `_scene_room(client, monkeypatch, obj=(-1900.0, -1400.0, 3600.0, 4200.0, 300.0))`, three layers (floor, every wall, `counter-1`).
  - `split`: the same room, `wall-1` split by one vertical line with two different tiles on its parts.
  - `box`: `_box_room`, a selection saved with `clad=True`, one layer over the box's faces and the walls.
  - `scale`: a wall saved with `width_set: true` at 1.5 times the width the scan gave it, then floor and walls composed.
  Each asserts `np.array_equal(image, reference)`. A missing reference image is a failure, not a skip. With `FREEZE_COMPOSE=1` the test writes the image and skips.
- [ ] **Step 2: Freeze, then prove it is stable.** Run with `FREEZE_COMPOSE=1`; then run the file alone twice and gate BE once. Expected: PASS every time. If a case differs between runs, call `cv2.setRNGSeed(0)` at the start of every case and freeze again; record in the module docstring what was needed.
- [ ] **Step 3: Remove the copies in `render_cases.py`** (`_not_this_surface`, `_covered`, `RENDER_ORDER`) in favour of `main`'s, then run gate REF. If any reference image differs, revert this step and leave a comment naming the difference: the copies stay until the owner decides.
- [ ] **Step 4: Commit** `test: reference images for the real compose (walls, splits, a clad box, the room's scale)`.

### Task 6: Scripts' imports are checked

**Files:**
- Create: `backend/tests/test_script_imports.py`

- [ ] **Step 1: Write `test_every_name_a_script_imports_from_app_exists`.** Parse each `backend/scripts/*.py` with `ast` (no execution). For every `from app... import a, b`, import that module and assert each name exists (a submodule counts). For every alias bound to an `app` module (`from app import main as app_main`), assert each attribute read on it (`app_main.compose`) exists. End with `assert checked_scripts >= 7`.
- [ ] **Step 2: Run it.** Expected: PASS. Prove it bites: rename `_load_geometry` in `main.py` locally, see four scripts named in the failure, undo.
- [ ] **Step 3: Commit** `test: a script that imports a name the app no longer has fails the suite`.

---

## Phase 2: backend structure (about 4 days). Order is by blast radius, smallest first.

Every task in this phase ends with gates BE and REF, with the retargeted tests and scripts in the same commit.

### Task 7: The error handler, the request models, the product constants

**Files:**
- Create: `backend/app/errors.py`, `backend/app/api/__init__.py`, `backend/app/api/schemas.py`, `backend/app/products.py`, `backend/tests/test_errors.py`
- Modify: `backend/app/main.py`, `backend/app/catalogue.py`

**Interfaces:**
- Produces: `errors.install(app: FastAPI) -> None`. An exception that is not an `HTTPException` or a validation error is logged with its traceback and answered `500 {"detail": "Something went wrong on the server."}`. Nothing else about any response changes.
- Produces: `app/api/schemas.py` holding `Layout`, `SegmentIn`, `LoopIn`, `EdgeIn`, `RenderIn`, `ComposeLayer`, `ComposeIn`, `SplitsIn`, `ScanSurfaceIn`, moved unchanged from `main.py`.
- Produces: `app/products.py` holding `Finish`, `Surface`, `EdgeProfile`, `THICKNESS_MM`, `OVERHANG_MM`, `DEFAULT_THICKNESS_MM`, `DEFAULT_OVERHANG_MM`, `DEFAULT_EDGE_PROFILE`, `MIN_SOURCE_PX_PER_MM` and the texture cache as `product_texture` (today `catalogue._texture`), moved unchanged.

- [ ] **Step 1: Take the real-room baseline.** Pick one real room with a countertop and a wall product (`scripts/diagnose_top.py --list-rooms`), then run `band_acceptance.py` and `clad_acceptance.py` (commands in `CLAUDE.md`) with `--out storage/diag/structure-before`. If no real room is in local storage, write that in the commit message: Task 5 is then the only pixel net.
- [ ] **Step 2: Write the failing test** `test_an_unexpected_error_is_logged_and_answers_500`: add a route to a test app that raises `RuntimeError("boom")`, call `errors.install`, assert status 500, body `{"detail": "Something went wrong on the server."}`, and `"boom"` in the captured log. A second test asserts a raised `HTTPException(404, "no such room")` still answers 404 with that detail.
- [ ] **Step 3: Implement `errors.install`, call it in `main.py`.** Run the test: PASS.
- [ ] **Step 4: Move the request models and the product constants.** Update every importer, every `_texture.cache_clear()` call, and the `CLAUDE.md` line that names `_texture`.
- [ ] **Step 5: Gates BE, REF.** Commit `refactor: one error handler; request models and product constants in modules of their own`.

### Task 8: The room services that draw nothing

**Files:**
- Create: `backend/app/services/__init__.py`, `geometry_cache.py`, `scale.py`, `selection.py`, `room_scan.py`
- Modify: `backend/app/main.py`, the tests and scripts that name a moved function

**Interfaces:** each function moves unchanged and loses its leading underscore.

| Module | From `main.py` |
|---|---|
| `services/geometry_cache.py` | `load_geometry`, `cached_geometry`, `room_geometry`, `room_down`, `wall_frames` |
| `services/scale.py` | `room_scale`, `measure`, `in_room_scale`, `set_room_scale` |
| `services/selection.py` | `save_mask`, `load_mask`, `mask_record`, `Edits`, `edits`, `selection`, `selection_block`, `overlay_png`, `mask_and_plane` |
| `services/room_scan.py` | `exif_focal`, `estimate_geometry`, `scan_room`, `decompose_room`, `ok_scan`, `scan_summary`, `get_room` |

- [ ] **Step 1: Move one module per commit, in the table's order.** For each: cut and paste, fix imports, then search `backend/tests` and `backend/scripts` for every moved name (with and without the underscore) and retarget it. `services/` must not import `app.api` or `app.main`.
- [ ] **Step 2: After each move run gates BE and REF.** Task 6 names any script left behind.
- [ ] **Step 3: Add `backend/tests/test_layers.py`:** parse every file under `app/services` and `app/pipeline`; fail if one imports `app.api`, `app.main`, or (pipeline only) `fastapi`. Expected: PASS.
- [ ] **Step 4: Commit each move** as `refactor: <module> out of main.py`.

### Task 9: The services that draw

**Files:**
- Create: `backend/app/services/clad.py`, `backend/app/services/compose.py`
- Modify: `backend/app/main.py`, `backend/tests/test_api.py`, `backend/scripts/clad_acceptance.py`, `countertop_acceptance.py`, `diagnose_top.py`

| Module | From `main.py` |
|---|---|
| `services/clad.py` | `Clad`, `face_plane`, `plane_point`, `clad_faces`, `close_gaps`, `save_clad`, `group_light`, `GROUP_GAIN` |
| `services/compose.py` | `RENDER_ORDER`, `render_key`, `parts`, `covered`, `not_this_surface`, `corners`, `band_alpha`, `photo_lines`, `HandFace`, `hand_faces` |

- [ ] **Step 1: Move `clad.py`, retarget, gates BE and REF, commit.** Task 5's `box` case is the pixel proof.
- [ ] **Step 2: Move `compose.py` helpers, retarget, gates BE and REF, commit.** The bodies of the `compose` and `render` endpoints stay whole; splitting them is a behaviour risk this plan does not take.

### Task 10: Routers, and `main.py` as the app only

**Files:**
- Create: `backend/app/api/rooms.py`, `editor.py`, `compose.py`, `admin.py`, `files.py`
- Move: `backend/app/accounts.py` to `backend/app/api/accounts.py`; `backend/app/catalogue.py` to `backend/app/api/catalogue.py` (its `/api/admin/*` routes go to `api/admin.py`)
- Modify: `backend/app/main.py`, `README.md` ("Project layout"), `CLAUDE.md`

| Router | Routes (paths unchanged) |
|---|---|
| `api/rooms.py` | `POST /api/rooms`, `GET /api/rooms/{id}`, `GET .../scan`, `POST / DELETE .../scan/surfaces`, `PUT .../splits` |
| `api/editor.py` | `POST .../segment`, `.../segment/loop`, `.../segment/edge`, `.../selection`, `POST /api/render` |
| `api/compose.py` | `POST /api/rooms/{id}/compose` |
| `api/admin.py` | every `/api/admin/*` route (from `catalogue.py` and `main.py`) |
| `api/files.py` | `GET /files/{kind}/{name:path}`, `GET /api/health` |

- [ ] **Step 1: Move one router per commit** in this order: `files`, `admin`, `accounts`, `catalogue`, `editor`, `rooms`, `compose`. Retarget monkeypatches to the router module that now looks the name up (`render_surface`, `band`, `_MODELS` stays in `main`).
- [ ] **Step 2: After each move:** gates BE and REF; `tests/test_routes_fixture.py` proves the route set is identical; `tests/test_readme.py` proves the README still matches.
- [ ] **Step 3: Check the static mount is still registered last** in `main.py` (it serves `/`, so a router included after it is unreachable).
- [ ] **Step 4: Phase gate.** Gate ISO against a running server. Rerun Task 7 Step 1's two scripts with `--out storage/diag/structure-after` and compare every image with its `structure-before` twin, pixel for pixel. Any difference stops the phase.
- [ ] **Step 5: Update `README.md` "Project layout" and every `main.` name in `CLAUDE.md`.** Commit `refactor: main.py is the app; routes live in app/api`.

---

## Phase 3: frontend structure (about 4 days)

### Task 11: The API client as a folder, with its two missing error paths

**Files:**
- Create: `frontend/src/api/client.ts`, `types.ts`, `accounts.ts`, `catalogue.ts`, `admin.ts`, `rooms.ts`, `index.ts`; `frontend/src/__tests__/apiClient.test.ts`
- Delete: `frontend/src/api.ts`
- Modify: `frontend/src/auth.tsx`, `frontend/src/App.tsx:48`

**Interfaces:**
- `api/index.ts` exports the same `api` object and every type, so `import { api, type Marble } from "./api"` keeps resolving.
- `client.ts` exports `call`, `ApiError`, `json`, `put`, `patch`, `detailMessage`, `photoForm(file: File): FormData`, `sellerQuery(sellerId?: string): string`, and `setUnauthorizedHandler(fn: (() => void) | null): void`.
- `call` throws `new ApiError("Cannot reach the server.", 0)` when `fetch` itself rejects.
- `call` runs the unauthorized handler on a 401 from any URL that does not start with `/api/auth/`.

- [ ] **Step 1: Write the failing tests.** (a) `fetch` rejects with `TypeError`: `api.listMarbles()` rejects with `{ status: 0, message: "Cannot reach the server." }`. (b) a 401 from `/api/seller/tiles` calls the registered handler once. (c) a 401 from `/api/auth/me/password` does not call it. (d) with `AuthProvider` mounted and a signed-in user, a 401 from a seller call makes `useAuth().user` null.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Split `api.ts` into the folder.** Collapse the duplicates while moving: the inline JSON bodies of `signup` and `login` use `json()`; the three `?seller_id=` builders use `sellerQuery`; the two photo `FormData` builders use `photoForm`. `AuthProvider` registers `() => setUser(null)` on mount and clears it on unmount. `App.tsx:48` shows `e.message` as it is.
- [ ] **Step 4: Gate FE.** Update any test that asserted the old "Cannot reach the server: ..." text. Commit `refactor: the API client as a folder; one message when the server is unreachable; a 401 signs out`.

### Task 12: Pure logic in `lib/`

**Files:**
- Move to `frontend/src/lib/`: `homography.ts`, `partition.ts`, `scale.ts`, `image.ts`, `keys.ts`, `editHistory.ts`, `restore.ts`, `surfaceGroups.ts`, `edgeProfiles.ts`, `roomUpload.ts`
- Modify: every importer, `README.md`, `CLAUDE.md`. `__fixtures__/` does not move.

- [ ] **Step 1: Move the ten files and fix imports.** No content change.
- [ ] **Step 2: Gate FE** (tsc finds every broken import), then `cd backend && .venv/Scripts/python scripts/make_parity.py` and confirm `git status` shows the fixture unchanged.
- [ ] **Step 3: Update the paths in `README.md` and `CLAUDE.md`.** Commit `refactor: the browser's pure logic lives in src/lib`.

### Task 13: The app's state in one reducer

**Files:**
- Create: `frontend/src/lib/shell.ts`, `frontend/src/hooks/useCatalogue.ts`, `frontend/src/components/TopBar.tsx`, `frontend/src/__tests__/shell.test.ts`
- Modify: `frontend/src/App.tsx`

**Interfaces:**
- `type Page = "customer" | "seller" | "admin" | "login"`; `pageOf(hash: string): Page`.
- `interface Shell { page; catalogueKind; ownTile; picked; browsing; fixing; scanPatch; restore }` with the field types `App.tsx:21-40` has today.
- `type ShellAction` = `page` | `catalogueKind` | `ownTile` | `pick` | `browse` | `fix` | `fixCancel` | `fixDone` | `restore` | `openTile` | `roomDeleted`.
- `shellReducer(state: Shell, action: ShellAction): Shell`, pure.
- `useCatalogue(userId: string | undefined): { products: Marble[]; error: string | null; refresh(): void; add(m: Marble): void; setError(e: string | null): void }`, reading the catalogue again whenever `userId` changes.

- [ ] **Step 1: Write the failing tests** for the transitions `App.tsx` performs today:
  - `pick` sets `picked`, clears `fixing`, sets `browsing` false.
  - `restore` clears `fixing` and `ownTile`, sets `picked`, sets `browsing` false, and raises `restore.n` by one each time.
  - `fixDone` clears `fixing` and raises `scanPatch.n` by one.
  - `roomDeleted` with the open room's id clears `restore` and `picked` and sets `browsing` true; with another id it returns the same state object.
  - `pageOf("#admin")`, `"#seller"`, `"#login"`, `"#room=abc"`, `""` give `admin`, `seller`, `login`, `customer`, `customer`.
- [ ] **Step 2: Run.** Expected: FAIL (module missing).
- [ ] **Step 3: Implement, then make `App.tsx` use `useReducer(shellReducer, ...)` and `useCatalogue`; move `TopBar` to its own file.** `RoomView`'s `key={restore?.n ?? 0}` and the mounted-while-hidden `<div hidden>` wrappers stay exactly as they are.
- [ ] **Step 4: Gate FE.** `staleViews.test.tsx`, `app.test.tsx` and `fixChooser.test.tsx` must pass unchanged. Commit `refactor: the app's state is one reducer with tests`.

No state library and no router library are added. Server data is read by hooks; a cache between the hooks and the server is rejected (see the record below).

### Task 14: Pages and components render; hooks hold the logic

**Files:**
- Create: `frontend/src/hooks/useAsync.ts`, `useSplitHistory.ts`, `useRoomLayers.ts`, `useTileForm.ts`, `useSellerLibrary.ts`, `useAdminData.ts`, `useBenchmark.ts`, `useProfile.ts`; `frontend/src/components/ErrorNote.tsx`, `PhotoInput.tsx`; `frontend/src/__tests__/layers.test.ts`
- Modify: `pages/RoomView.tsx`, `Visualize.tsx`, `SellerConsole.tsx`, `Admin.tsx`, `components/BenchmarkButton.tsx`, `OwnTileForm.tsx`, `ProfilePanel.tsx`

**Interfaces:**
- `useAsync<A extends unknown[], T>(fn: (...a: A) => Promise<T>): { run(...a: A): Promise<T | undefined>; busy: boolean; error: string | null; clear(): void }`. `error` is the `ApiError`'s message.
- `ErrorNote({ message }: { message: string | null })` renders `<p className="error">` or nothing.
- `PhotoInput({ onFile, accept?, children }: ...)` reads the chosen file and then sets `e.target.value = ""`, the rule `CLAUDE.md` gives for every photo input.

- [ ] **Step 1: Write the enforcing test first.** `layers.test.ts` reads every file under `src/pages` and `src/components` and fails if one has a non-type import from `../api`, and reads every file under `src/lib` and fails if one imports `react`. Expected now: FAIL, naming each file. That list is this task's work list.
- [ ] **Step 2: One file per commit, smallest first** (`ProfilePanel`, `BenchmarkButton`, `OwnTileForm`, `Admin`, `SellerConsole`, `RoomView`, `Visualize`). For each: move the requests and the state they feed into a hook, leave the JSX, run gate FE. The existing test for that file must pass without edits to its assertions; `benchmarkButton.test.tsx:74` (exactly one refetch when the scan changes) is the reason no cache is introduced.
- [ ] **Step 3: Extract `ErrorNote` and `PhotoInput`** where two or more call sites exist after Step 2; a pattern with one call site stays where it is. Do the same check for the thickness / overhang stepper shared by `AdjustPanel` and `SellerConsole`.
- [ ] **Step 4: Check the split editor by hand in the browser** (draw a line, drag an end past the other, Ctrl+Z, Ctrl+Y): `CLAUDE.md` says it has no unit tests.
- [ ] **Step 5: `layers.test.ts` passes.** Commit the last file. Exit criterion: no file under `pages/` over 500 lines.

---

## Phase 4: dead code, naming, the document (about 1.5 days)

### Task 15: Dead code and the naming rule

- [ ] **Step 1: List candidates, delete nothing yet.** Run `npx knip` in `frontend/` and `.venv/Scripts/python -m vulture app --min-confidence 80` in `backend/` as one-off reports (neither becomes a dependency). Known candidates: `backend/app/pipeline/edges.py` (only `tests/test_edges.py` imports it), the three allowlisted routes of Task 3, `export type Surface = Kind` (`api.ts:5`).
- [ ] **Step 2: Delete only a name with zero hits across `app/`, `tests/`, `scripts/` and `frontend/src`.** Anything a test or script still uses goes on a list for the owner instead. Gates BE, REF, FE after each deletion commit.
- [ ] **Step 3: Write the naming rule into `docs/PROJECT.md`** (Task 16) and apply it only to files this plan created or moved:
  - Python: modules `snake_case.py`; a function used from another module has no leading underscore; request models end in `In`.
  - TypeScript: components `PascalCase.tsx`, hooks `useName.ts`, `lib/` files `camelCase.ts`, tests `name.test.ts(x)` beside the others in `__tests__/`.
  - Words: the code says `marble` for a catalogue product and `tile` for a saved photo; the screen says "product" and "tile". Neither is renamed.

### Task 16: `docs/PROJECT.md`

**Files:**
- Create: `docs/PROJECT.md`, `backend/tests/test_project_doc.py`
- Modify: `README.md` (replace the "Project layout" section with a pointer), `CLAUDE.md` (one line pointing at it)

- [ ] **Step 1: Write the failing test.** `test_every_path_in_the_folder_map_exists` reads the fenced block under the heading `## Folder map` in `docs/PROJECT.md`, takes each line's first token, and asserts the path exists.
- [ ] **Step 2: Write the document, under 250 lines**, with exactly these sections: What it is · Run it · Folder map · Where new code goes (a table: "a new route", "a new room rule", "a new screen", "a new request") · The layer rules and the tests that enforce them · What happens on an upload, and on a compose · The error contract · The state rule · The naming rule · The gates before a commit · Scaling limits · Where the rest is written (README: the API table and the settings, both checked by tests; `CLAUDE.md`: the conventions).
  "Scaling limits" states what stops a second server process today: the rate-limit buckets live in the module (`accounts.py`), scan files are guarded by thread locks (`scan.room_lock`), and the texture cache is cleared only in the process that took the edit.
- [ ] **Step 3: Gate BE.** Commit `docs: one project document; the README's layout section points at it`.

---

## Not in this plan, and why

| Left out | Reason |
|---|---|
| A state library, a router library | Tests assert the exact requests made; the room survives by staying mounted, which route-based unmounting breaks |
| `response_model` on every route | Handlers return plain dicts; a declared model silently drops any field it does not list |
| Rewriting the 67 `HTTPException` sites into a typed error | The status codes and details are already asserted by tests; 21 of the 22 broad `except` blocks already log |
| `/api/v1` | One browser client served from the same origin as the API |
| Splitting `layout.py`, or anything in `pipeline/` | Its seams are tuned and patched by name across the tests; no ask needs it |
| A shared rate limiter, process-safe locks, a shared texture cache | Real limits, but they are deployment work for the day a second process is needed |
| ESLint, Prettier, Ruff | A formatter's first run touches every line and buries the moves in the history; decide after Phase 4 |

## Effort

| Phase | Days | When |
|---|---|---|
| 0: the defect and readable errors | 0.5 | before 2026-12-06 |
| 1: the nets | 2 | after the first paying seller |
| 2: backend | 4 | after Phase 1 |
| 3: frontend | 4 | after Phase 1 (independent of Phase 2) |
| 4: dead code, naming, the document | 1.5 | last |

## Red-team record (2026-11-30)

Three proposals were written against the code and one independent critic checked their claims in the code.

| Proposal | Days | Kept | Rejected |
|---|---|---|---|
| Pragmatist | 4.25 | the defect first, a hard stop before the goal, no state library, `lib/` and `api/` folders | its proof for moving `compose` never drew a pixel through `compose`; it undercounted the scripts |
| Architect | 17 | the contract checked by a build, a typed hash route in place of a router, layer rules enforced by tests | a query cache, `response_model` everywhere, the 67-site error rewrite, formatters first; its counts of broad excepts and patch sites were wrong |
| Skeptic | 13.5 | nets before moves, leaf-first order, frozen persisted names, no re-export shims, delete only at zero hits | 2.5 days before the goal; its real-room proof skipped clad faces, so `clad_acceptance.py` joins it |

What the critic found that none of the three had: the pixel reference tests do not exercise `main.compose` (Task 5 exists because of this); the tenancy guard checks one method per path (Task 4); every file move makes the README's layout section and `CLAUDE.md` stale (now a global constraint); and the most valuable work before 2026-12-06 is about an hour (Phase 0), because nothing else here is visible to a seller.

Claims in this plan that were read in the code but not run: that the two `PUT` calls answer 405 today (Task 1 Step 5 settles it), and that the compose reference images are stable across test order (Task 5 Step 2 settles it).
