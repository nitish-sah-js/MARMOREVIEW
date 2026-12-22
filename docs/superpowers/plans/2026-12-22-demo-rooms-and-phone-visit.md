# The admin's demo rooms, the phone visit, the QR pop-out, white checkboxes

Asked for on 2026-12-22. Planned, checked against the code, then built in one go.

## What was asked

1. The checkbox on the sign-up form is black: white, with a thin border.
2. Clicking the QR pops it out, large, over a blurred page.
3. After scanning, the phone can open the seller's own page too ("Visualize"): the rooms, the
   tiles, laying them, as the seller does.
4. The rooms under "Try our demo rooms" come from the admin, who photographs, scans and corrects
   them, and decides which seller gets which. Picking one runs no model.
5. No complicated API.

## What is there already

- A preset room (`Room.preset`): the admin's shared one is in every seller's list, and picking it
  copies the room (photo, scan, lighting, depth points). No model runs. That is a demo room; what is
  missing is its kind of room, who has it, a page to make them on, and the first screen showing them.
- The QR's code (`services/phone_upload.py`): sends one photo, sees nothing.

## Approaches

| | Demo rooms | The phone |
|---|---|---|
| Chosen | Extend presets: one more value, one column, one link table | A guest session: a short session of the seller's, marked `guest`, refused by every route that does not name it |
| Not taken | A table and API of their own: a second copy of what presets do | The seller's own session on the phone: a customer could edit the catalogue. Checking the QR's code on every route: it dies with the first photo |

## Design

**Checkbox.** The browser draws it dark because the page follows the system's dark mode. Every
checkbox is drawn by `styles.css` instead: white, thin border, the brand's colour when ticked.

**QR.** `PhoneQr`: the QR is a button; it opens a dialog (blurred backdrop, scales in) closed by its
cross, Esc or a press outside it.

**Demo rooms.** `Room.preset` gets `given`: a demo room for the sellers in `presetgrant(room_id,
user_id)`; `shared` stays "every seller", also the ones who sign up later. `Room.category` is the kind
of room. A new demo room is `given` to nobody, so it is a draft until it is handed out: no state for that.

- `GET /api/admin/demo-rooms`: every demo room, and who has it.
- `PUT /api/admin/demo-rooms/{room}` `{name, category, everyone}`: makes the admin's own room one, or changes it.
- `PUT /api/admin/sellers/{seller}/demo-rooms` `{room_ids}`: exactly these for this seller.

The upload, the editor and the delete are the ones every room has. The page is `#demo-rooms`.
The first screen lists what `GET /api/presets` answers; the Pexels placeholders and their invented counts go.

**The phone visit.** Opening the QR's page gives the phone a guest session (`mv_guest`, 2 hours,
`AuthSession.guest`). `GET /api/auth/me` answers a guest with `role: "guest"`, so the app is the same app.
A guest may: list the seller's tiles, upload a room, start from a demo room, lay tiles, split a surface,
see the files of those. A guest may not: anything else (403).
A photo sent to the computer is scanned once: the computer's upload names the visit, and the phone
gets a copy of the finished room (`GET /api/guest/room`), so the two do not change each other's.

## What could go wrong, and the answer

| Risk | Answer |
|---|---|
| A guest's token put in the seller's cookie or a Bearer header | `current_user` refuses a `guest` session; tested |
| A new route forgets about guests | `require_user` never takes one; a test walks every route as a guest |
| A guest opens another customer's room by its id | `can_see_room`: a guest's own rooms only (`Room.guest_id`), 404 otherwise |
| The seller's saved rooms are customers' homes | A guest is shown demo rooms only |
| A guest keeps the GPU busy | At most 10 uploads a visit |
| The seller is deactivated, or changes the password | Both end every session of theirs, the guests' too |
| The admin's own tiles on a demo room's split parts reach the seller | A copy for somebody else keeps the lines, not the tiles |
| A demo room loses its lighting map in the clean-up (then a model runs) | The clean-up leaves every `preset` other than `none` alone, `given` too |
| Opening a room by link after a photo was started uploads that photo again | Found while reading: `restore` leaves `start` set. It clears it now |
| The phone waits for a room the computer never made | It can go to the tiles at any time |

## Steps

1. Tables and revision `0007`; `auth.py`: the guest. Tests.
2. `services/presets.py`, `api/presets.py`, `api/files.py`: demo rooms. Tests.
3. `api/phone_upload.py`, `api/rooms.py`, the routes a guest may use. Tests.
4. Frontend: checkbox, QR, first screen, `#demo-rooms`, the guest's app, the phone page. Tests.
5. README, `docs/PROJECT.md`, `CLAUDE.md`, the route fixture.
6. Every suite, the build, and a click-through in a real browser on a server and schema of its own.
