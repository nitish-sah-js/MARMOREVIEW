# What the backend and the database need for the frontend

This lists everything the frontend of the last two commits asks of the backend and the
database, so the backend can be brought level with it.

- `a8ed023` feat(frontend): home page, new sign-in and sign-up screen, brand theme
- `3fa4012` feat(frontend): room view redesign, light/dark glass theme, showroom page,
  colour and collection, account menu on every page

Everything else in those two commits (the home page, the room view, the light and dark
theme, the filters, the account menu, the full-screen key, the recently used tiles) is
browser-only. It reads data the API already gave, or keeps its own state in the browser's
`localStorage`. It needs **no** backend change.

There are two changes, both small, and no new routes:

1. A seller's **phone number** and whether it is on WhatsApp (sign-up).
2. A tile's **colour** and **collection** (the add-a-tile form, the showroom filters).

## Summary

| | What | Where in the backend | Database |
|---|---|---|---|
| 1 | `phone`, `phone_is_whatsapp` on sign-up and in the user's answer | `app/models.py` `User`, `app/api/accounts.py` | migration `0005`, two columns on `user` |
| 2 | `colour`, `collection` on a product: add, change, list | `app/models.py` `Marble`, `app/products.py`, `app/api/catalogue.py` | migration `0006`, two columns on `marble` |

No endpoint is added, removed or renamed, so `frontend/src/__fixtures__/routes.json` and
`tests/test_routes_fixture.py` stay as they are.

## 1. The seller's phone (sign-up)

### What the frontend sends and expects

`frontend/src/pages/Login.tsx` has the sign-up form: a country-code list, the number, and the
check box "Is this your whatsapp no.?". The phone is optional.

- `POST /api/auth/signup` with the usual body and, only when a number was typed,
  `phone` and `phone_is_whatsapp`:

  ```json
  { "email": "...", "password": "...", "display_name": "...", "shop_name": "...",
    "phone": "+919812345678", "phone_is_whatsapp": true }
  ```

  The browser sends `"+"` and the digits, the country code first, nothing else: it strips
  every non-digit and leading zeros from what was typed, and puts the chosen code in front.
- Every answer that is a user (`POST /api/auth/signup`, `POST /api/auth/login`,
  `GET /api/auth/me`, `PATCH /api/auth/me`) must carry `phone` (a string, `""` when none)
  and `phone_is_whatsapp` (a boolean). They are in `User` in `frontend/src/api/types.ts`.
- A 422 with a `detail` sentence is shown to the person as it is.

### Backend changes

`backend/app/models.py`, class `User`:

```python
phone: str = ""  # "+" and the digits, country code first; "" when not given
phone_is_whatsapp: bool = False
```

`backend/app/api/accounts.py`:

- `_PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")`: a "+", a country code that does not start
  with 0, 7 to 15 digits in all.
- `SignupIn` gets `phone: str = Field(default="", max_length=30)` and
  `phone_is_whatsapp: bool = False`.
- `signup` removes spaces, dashes, dots and brackets from `phone` (`re.sub(r"[\s\-().]", "", ...)`).
  If something is left and it does not match `_PHONE_RE`, it answers **422**
  `the phone number needs its country code, like +91 9812345678`. The check comes after the
  password check and before the rate limit.
- The user is created with `phone=phone` and
  `phone_is_whatsapp=bool(phone) and body.phone_is_whatsapp`: the WhatsApp flag is only kept
  when there is a number.
- `_user_out` adds `"phone": u.phone, "phone_is_whatsapp": u.phone_is_whatsapp`.

Not changed: `PATCH /api/auth/me` still changes only the name and the shop's name (the
frontend's profile form does not send a phone). A seller cannot change the number after
sign-up yet; that is a later change if wanted.

### Database

`backend/migrations/versions/0005_a_sellers_phone.py` (revision `0005`, after `0004`):

| Table | Column | Type | Null | Existing rows get |
|---|---|---|---|---|
| `user` | `phone` | `VARCHAR` | no | `''` |
| `user` | `phone_is_whatsapp` | `BOOLEAN` | no | `false` |

The migration adds each column with a `server_default` so the rows already there are filled,
then drops the default (the app gives every new row its own value). `downgrade` drops both
columns.

### Tests

`backend/tests/test_auth.py`: `test_the_phone_is_kept_with_its_country_code` (spaces and
dashes dropped; the number and the flag come back from sign-up and from `/api/auth/me`),
`test_the_phone_is_optional_and_whatsapp_needs_one`,
`test_a_phone_without_its_country_code_is_refused` (parametrised).

## 2. A tile's colour and collection

### What the frontend sends and expects

`frontend/src/pages/SellerConsole.tsx` (the add-a-tile drawer) has ten colour swatches and a
"Collection" text field, both optional. The showroom filters and the search use them.

- `POST /api/marbles` (a multipart form) always sends two more fields: `colour` and
  `collection`, either of them `""` when not set. A colour is one of
  `white grey black beige brown blue green red yellow multi`.
- `PUT /api/marbles/{id}` (JSON, `TileDetails`) may carry `colour` and `collection`. `""`
  takes a value off; a field left out is left as it was.
- Every product the API returns (`GET /api/marbles`, `GET /api/marbles/{id}`, create, update,
  the admin's lists) must carry `colour` and `collection` (strings, `""` for none). They are
  in `Marble` in `frontend/src/api/types.ts`.
- The colours are in `frontend/src/lib/colours.ts` and the 60-character limit of the
  collection's name in the same file; they must stay equal to the backend's.

### Backend changes

`backend/app/models.py`, class `Marble`:

```python
colour: str = ""
collection: str = ""
```

`backend/app/products.py`:

```python
COLOURS = ("white", "grey", "black", "beige", "brown", "blue", "green", "red", "yellow", "multi")
Colour = Literal["white", ..., "multi"]
MAX_COLLECTION_CHARS = 60
```

`backend/app/api/catalogue.py`:

- `_colour(raw)`: trims and lower-cases; `""` or nothing is no colour; a colour not in
  `COLOURS` answers **400** `colour must be one of ...`.
- `_collection(raw)`: collapses runs of spaces and trims; more than 60 characters answers
  **400**; `""` is none.
- `create_marble` takes `colour` and `collection` form fields (both optional), checks them
  before anything is saved (a refused tile leaves no file and no row) and stores them.
- `MarbleIn` (the body of `PUT`) gets `colour: str | None` and `collection: str | None`;
  `update_marble` changes each only when it is sent and different, and adds `"colour"` or
  `"collection"` to the `changed` list.
- `marble_out` returns `colour` and `collection`.
- `_attributes` (what the seller declared, the training corpus's labels) includes both, so
  `seller_training` records them with the upload and with every edit.

### Database

`backend/migrations/versions/0006_a_products_colour_and_collection.py` (revision `0006`,
after `0005`):

| Table | Column | Type | Null | Existing rows get |
|---|---|---|---|---|
| `marble` | `colour` | `VARCHAR` | no | `''` |
| `marble` | `collection` | `VARCHAR` | no | `''` |

Same pattern as `0005`: a temporary `server_default`, then dropped. `downgrade` drops both
columns. No index is needed: a seller's catalogue is filtered in the browser, after
`GET /api/marbles`.

### Tests

`backend/tests/test_product_fields.py`: no colour or collection until one is said; both kept
and given back (any case in, the list's form out; spaces tidied); a colour off the list and a
collection over 60 characters refused with nothing half made; both changed and taken off by
`PUT`; both in the seller's training corpus.

## How to apply it

1. Bring the backend files level with the frontend: the two models, `products.py`,
   `api/catalogue.py`, `api/accounts.py`, and the two migration files.
2. Start the server. It applies the migrations by itself (`models.engine` runs Alembic
   `upgrade` the first time it is asked for, and `main.py` asks at start): `0005`, then
   `0006`. A server that cannot reach the database refuses to start with its reason.
   To do it by hand: `cd backend && .venv/Scripts/alembic upgrade head`; to see where the
   database is: `.venv/Scripts/alembic current` (it should say `0006`).
3. Keep the order **backend first, frontend after**. The new fields are all optional, so the
   other order does not break anything, it only loses data (below).
4. Do not edit a migration that has already run somewhere; a further change is a new
   revision (`alembic revision --autogenerate --rev-id 0007 -m "..."`, then read it).
5. Run the checks:
   `cd backend && .venv/Scripts/python -m pytest -q -p no:warnings tests/test_product_fields.py tests/test_auth.py tests/test_database.py tests/test_routes_fixture.py tests/test_tenancy.py`
   (`test_database.py` fails while the models and the revisions disagree; the tests that
   use the database need `MARBLE_TEST_DATABASE_URL`).

## If the backend is left as it was

The frontend does not crash; it loses the new data without telling anyone:

- A sign-up with a phone is accepted, and the phone is dropped (unknown fields are ignored).
- A tile is saved without its colour and collection. `PUT` ignores them too.
- Products come back without `colour` and `collection`. The frontend reads them with a
  fallback to `""`, so the Colour and Collection filters simply do not appear.

## Not part of this (nothing to do)

- The home page's demo rooms are fetched from Pexels by the browser; no backend route.
- The hero image and the logo are static files in `frontend/public`.
- The theme (light or dark), the list or grid choice, the recently used tiles and the
  point-size slider are kept in the browser's `localStorage`, not in the database.
- Sign-out, the profile and the password use the routes that were already there.
- The migration files and the models were checked on a test database only: apply them to the
  real database through the steps above, and take a backup first
  (`backend/scripts/backup.py`) if it holds sellers' data.
