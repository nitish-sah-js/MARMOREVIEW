# Design: a real database for Marble Visualizer

Decided with the owner in conversation on 2026-12-14 and 2026-12-15. This page is the whole
picture, the design of the first piece (built), and what of the second was built the same
day at the owner's word. Each later piece gets its own short design and its own approval
before it is built.

## Why

Every row lived in one SQLite file and every file on the server's disk. The owner wants
Postgres for the rows and an S3 bucket for the files, for four reasons at once: keep the
data safe, carry the expected load, look inside the data with normal tools, and have a
proper base for preset rooms and what follows.

The conversation also changed who the product is for. The code assumes an anonymous
customer; the owner's product has none.

## What the owner decided

- **Two kinds of user, both with accounts: the admin and sellers.** The customer stands
  beside the seller in the showroom and has no login, no session and no data.
- **Sign-in for everything, no exceptions.** Anonymous use, customers' own tile uploads and
  "Send to customer" go away.
- **A seller sees** their tiles, their preset rooms, the admin's shared presets and the room
  they are working on now. They cannot save or reopen a customer's room.
- **Every visualized room is stored in the background, for the admin only**: for quality
  checks, training, seeing what sells and promoting good rooms to presets. The use is not
  fixed yet ("it might be useful"), so enough is kept for all four.
- **The preset buttons stay**: a seller saves their own presets, the admin makes shared ones.
- **Scale:** ten sellers, each uploading about 100 room photos a day: 1,000 rooms a day.
- **No SQLite.** The app and its tests run on Postgres only.
- **Deployment and Docker are out of scope for now.** The app is given a Postgres address
  and, later, a bucket address; where those run is decided separately.
- **One piece at a time**, each designed, approved, built and tested on its own.
- **No saved tiles.** The `savedtile` table, the "Save to my tiles" library, publishing as a
  copy and the `tiles` file kind go away. A seller has one list: their products (`marble`).
  Existing saved tiles are deleted, rows and photos.
- **No history log.** The `event` table, the seller's History panel, the admin's list of
  edits and the history routes go away. The training corpus (`seller_training.py`) stays.
- **No `appsetting` table.** Its one row (`admin_owner_id`) only hands ownerless rows to the
  admin at startup. Piece 2's migration does that hand-over once, makes `owner_id`
  required, then drops the table, `models.assign_legacy_owner` and the write in
  `scripts/create_admin.py`. The admin is a `user` row with `role = "admin"`.
- **`marble.session_id` and `marble.source` go away**: they exist only for the anonymous
  customer's own uploads.
- **The `image` columns keep holding a file name**, as today. No `scan_path` column.
- **`tileuse` is kept**: one row for each tile laid on a surface.

## The tables after all five pieces

| Table | Change | Columns |
|---|---|---|
| `user` | unchanged | id, email (unique), password_hash, role, display_name, shop_name, is_active, created_at, last_login_at |
| `authsession` | `kind` removed; `user_id` required, a real link | id, token_hash (unique), user_id, created_at, expires_at, revoked, user_agent |
| `marble` | `source`, `session_id` removed; `owner_id` required, a real link | id, owner_id, name, width_mm, height_mm, finish, image, surfaces, thickness_mm, overhang_mm, edge_profile, source_px_per_mm, created_at |
| `room` | gains an owner and the preset columns | today's columns + owner_id (required), preset (`none` / `seller` / `shared`), preset_name, copied_from, last_render, files (`full` / `slim`) |
| `tileuse` | new | id, room_id, owner_id, marble_id, marble_name, surface, at |
| `roomshare`, `savedtile`, `event`, `appsetting` | removed | |

Indexes: `room` and `tileuse` by owner and date, `room.preset`, `tileuse.marble_id`.
A room's surfaces and splits stay in `scan.json`; image bytes stay out of the database.

**Where the database is today** (revision `0004`): the five tables above, with every
column of them. `marble.owner_id`, `room.owner_id` and `authsession.user_id` are foreign
keys; `room.copied_from` too (set to null when the preset it names is deleted), and
`tileuse.room_id` (its rows go with the room). `tileuse` has one row per room, surface
and tile.

## What 1,000 rooms a day means (measured on the owner's laptop, 2026-12-14)

- **Rows:** 1,000 rooms plus perhaps 20,000 tile-laying rows a day. Small for Postgres.
- **Files:** one room is about 5.6 MB: the photo 0.44 MB, the depth points 1.3 MB, the scan
  3.8 MB, of which 3.84 MB is the lighting map. Kept whole: about 170 GB a month.
- **The GPU:** about 11 s a room is 3 hours of scanning a day. Ten sellers uploading in the
  same minute wait in line, the last one about 100 s.

## Calls made by the designer (the owner saw them)

- The finished picture is kept for the last arrangement of each room, not for every switch.
- Picking a preset opens a private working copy; the preset itself never changes.
- During a sitting a room works from the server's disk as today; its files are copied to
  the bucket in the background, the local copy is dropped after some days and fetched back
  when the admin opens an old room. The scan code keeps reading paths.
- What is kept of a stored room: the photo, the small scan files, the hand fixes and the
  last finished picture, about 1 MB a room. The lighting map and the depth points are
  recomputed from the photo when the admin opens an old room. A preset and a benchmark
  room keep everything.

## Approaches considered

- **One piece at a time: chosen.** Postgres first (no behaviour changes, and it gives every
  later table change a proper tool), accounts-only before the bucket (so who may fetch a
  file is settled once).
- The model first and the infrastructure last: the visible changes come sooner, but table
  changes are written twice and the bucket rules are built on a moving layout.
- One rewrite on a side branch: nothing usable until all of it works.

For hosting the owner chose self-hosted Postgres and an S3-compatible store over managed
services (the designer's recommendation) and over AWS. The code speaks only the Postgres
and S3 protocols, so that choice is a setting.

## The five pieces, in order

| # | Piece | What it covers |
|---|---|---|
| 1 | Postgres | The tables on Postgres, Alembic in place of the hand-written migration. **Built 2026-12-15.** |
| 2 | Accounts only | Sign-in for every route but signup, login, logout and health; `Room.owner_id`; a room, its scan and its renders served only to its owner and the admin; the anonymous session, customer uploads, the share feature, the saved-tile library, the history log and `appsetting` removed; the foreign keys. **Built 2026-12-15.** |
| 3 | The bucket | `S3BlobStore`; product photos written to the bucket too; a room's photo, scan, fine-tuning log and last picture copied there in the background and fetched back on a machine that lacks them. **Built 2026-12-15**, against S3's protocol answered in memory: not yet run against a real bucket. |
| 4 | Presets and the admin's store | A seller's presets, the admin's shared ones, the copy a preset opens as, `tileuse`, the last finished picture, the admin's views. **Built 2026-12-15.** |
| 5 | For 1,000 rooms a day | One room scanned at a time with the upload told how many are ahead, the admin's rooms a page at a time, the clean-up that drops an old room's two large files. **Built 2026-12-15.** |

Not in any piece: a second server. Its remaining blockers (scan locks, rate limits, the
texture cache, each in one process) are listed in `docs/PROJECT.md`.

## Piece 1: Postgres

### Goals

- The app runs on the Postgres that `MARBLE_DATABASE_URL` names. Every behaviour is the same.
- The existing rows move with one checked command.
- A schema change is an Alembic revision.

### Anti-goals

- A route, a link, a response or a pixel that changes.
- Losing a row in the move.
- A test that can reach the developer's own database.

### The design

- **The address** is `MARBLE_DATABASE_URL` (`models.database_url`). `postgres://` and
  `postgresql://` are read as the driver the app installs (`psycopg`); any other database
  is refused. The server opens the database when it starts (`main._open_database`): with
  no address, or a database that does not answer, it stops and says why.
- **Time.** The columns are `timestamp with time zone` (SQLModel's `UTCDateTime`): a time
  comes back as the moment it was written, in UTC, whatever the database server's own
  clock is set to. The three places that re-attached UTC to a time "because SQLite keeps
  no time zone" are gone.
- **Alembic** (`backend/migrations/`): a baseline revision equal to the eight tables.
  `models.engine` upgrades the database to the newest revision when it is first asked for.
  `tests/test_database.py` fails when the models and the migrations disagree.
- **The copy from SQLite is gone.** `scripts/copy_to_postgres.py` moved the owner's laptop
  (an admin, a session, a room) on 2026-12-15 and was then removed at the owner's word
  ("remove the whole sqlite thing"), with its tests. An old `marble.db` on another machine
  can no longer be moved: that machine starts on an empty Postgres.
- **Tests:** every test that uses the database asks for the `database` fixture
  (`tests/conftest.py`): a schema of its own in `MARBLE_TEST_DATABASE_URL`, dropped at the
  end. The developer's `MARBLE_DATABASE_URL` is taken out of the environment before any
  test runs. A test that needs no database needs no Postgres.
- **The isolation audit** (`scripts/audit_isolation.py --run`) works in a schema of its
  own in the configured database, dropped at the end.

### What the second revision does (`0002`, the removals of piece 2)

- Deletes what a visitor without an account left: their tiles (`source = 'customer'`) and
  their sessions.
- Hands a product without an owner to the admin (the one `appsetting` names, else the
  first admin); with no admin it is deleted, because nothing could ever show it again.
- Drops `marble.source`, `marble.session_id`, `authsession.kind`, and the tables
  `savedtile`, `event`, `roomshare`, `appsetting`. It cannot be run backwards.
- It deletes rows only. The photos of saved tiles (`storage/tiles/`) and of visitors'
  tiles are not removed from a disk that has them; `/files` never serves `tiles`.

### Pieces 2 to 5 as built: the calls made while building

- **A room's owner** is whoever uploaded it. `scanning.own_room` answers 404 for anybody
  else but the admin. A render lives in `renders/<room id>/`, so its owner is the room's.
  What no page fetches (masks, depth points, the training log) is the admin's alone.
- **The bucket mirrors, the disk works.** The scan and the render read paths, so a room
  is worked on from the disk and copied to the bucket after each change, off the request.
  A product photo goes to the bucket first: one that could not be kept there is refused.
  The depth points and the lighting map are not kept (made again from the photo), except
  for a preset.
- **`tileuse` is written once** per room, surface and tile, by the compose endpoint. A
  change of joints or direction adds nothing; the tiles on a split's parts are not recorded.
- **The earlier pictures go after two minutes**, not at once: a picture the browser was
  just given is not pulled away under it.
- **A shared preset is a copy** the admin owns, so the room it came from stays its
  seller's, and a seller cannot change it. Its photo is the one file every seller gets.
- **The line is one process's own.** More workers need a shared line (a table, or a queue
  server): that is deployment's work.
- **The clean-up is a command** (`scripts/slim_rooms.py --days N --run`), not a timer.

Still open: the bucket has not been run against a real server; nothing schedules the
clean-up; a seller who kept a room's link can still open that room (there is no list of
them, and no time limit).

### Not built in piece 1

- A backup script. With SQLite a backup was a file copy; with Postgres it is `pg_dump`, or
  a script of ours. To decide with deployment.
- Docker, or anything that installs or starts Postgres.
