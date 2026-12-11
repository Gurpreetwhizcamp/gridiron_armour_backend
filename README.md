# GIA Auth Module (FastAPI + MySQL)

## Quick start (Windows)
1. Start MySQL.
2. Double-click `setup.bat` (asks your MySQL password and creates .env, database, tables, superadmin).
3. Double-click `run.bat`, then open http://127.0.0.1:8000/docs

## Manual setup
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```
1. In MySQL: `CREATE DATABASE gia_auth_db CHARACTER SET utf8mb4;`
2. Edit `.env`: DATABASE_URL and SECRET_KEY (`python -c "import secrets; print(secrets.token_hex(32))"`)
```
alembic upgrade head
python -m app.create_superadmin
uvicorn app.main:app --reload
```
Docs: http://127.0.0.1:8000/docs     Tests: `python -m pytest`

## user_type
| Number | Role | Self-register |
|---|---|---|
| 1 | superadmin | no, script only |
| 2 | coach | yes |
| 3 | roster | yes |
| 4 | user | yes |
| 5 | organizer | no, superadmin sets it |

## Permissions
- Everything is in `app/roles.py`.
- Only the coach (`team.manage`, `roster.manage`, `design.manage`) creates a team, adds its players and saves its uniform customizer, logos and sponsor logos.
- `GET /roles` shows them, `PUT /roles/{role}` changes them (superadmin).
- Protect a route: `Depends(require_permission("order.create"))`

## APIs
| API | Who |
|---|---|
| POST /auth/register, /auth/login, /auth/social-login, /auth/resend-verification | public |
| GET, POST /auth/verify-email | email link |
| GET /auth/me, POST /auth/logout | logged in |
| GET /users | user.view (superadmin accounts are hidden) |
| POST, PATCH, DELETE /users | superadmin |
| GET, POST /roles, PUT, DELETE /roles/{role} | superadmin |
| /teams, /teams/{id}/players, /teams/{id}/designs | see "Teams" below |

Register body:
```json
{"full_name": "John Smith", "email": "john@example.com", "password": "password123", "user_type": 2}
```

## Profile and password APIs
| API | Use |
|---|---|
| GET /profile | all my details |
| PATCH /profile | name, country code, phone, photo in one call (form-data) |
| PATCH /profile/address | address (JSON, send only what changes) |
| DELETE /profile/photo | remove photo |
| POST /profile/change-password | current_password, new_password |
| POST /auth/forgot-password | email; sends a link (30 min, one time) |
| GET, POST /auth/reset-password | page opened from that link |
| GET /users/{id} | full details of a user (user.view) |

`PATCH /profile` form-data fields (all optional): `full_name`, `country_code`, `phone_number`,
`photo` (JPG/PNG/WEBP, 5 MB).

`PATCH /profile/address` body:
```json
{"address_line1": "12 Main Road", "address_line2": null, "city": "Mohali",
 "state": "Punjab", "postal_code": "160055", "country": "IN"}
```

## Teams, players, uniform customizer
After `git pull` / unzip run `alembic upgrade head` (migration `gia0004`; it also adds
`team.manage` to the coach role).
An older database that still has `uniform_designs` / `design_assets` is renamed to
`uniform_customizers` / `uniform_customizer_assets` by migration `gia0007` (data is kept).

| API | Permission |
|---|---|
| POST /teams, PATCH, DELETE /teams/{id} | team.manage |
| GET /teams (team + player_count + players + uniforms), GET /teams/{id} | team.view |
| POST, PATCH, DELETE /teams/{id}/players[/{player_id}] | roster.manage |
| GET /teams/{id}/players[/{player_id}] | roster.view |
| POST, PATCH, DELETE /teams/{id}/designs[/{design_id}] | design.manage |
| GET /teams/{id}/designs[/{design_id}] | design.view |

Rules
- `creator_id` is always the logged-in user. It is ignored if the app sends it.
- A coach sees and edits only teams he created (other teams give 404). Superadmin and organizer see and edit all teams.
- A jersey number (0 to 99) can be used once per team (409 if repeated). The database enforces it too.
- Deleting a team deletes its players and designs. A user who created teams cannot be deleted (409).
- `customization` is free JSON (logo, font, stripes ...), max about 50 KB.
- `GET /teams` filters: `search` (team name), `state`, `creator_id`, `skip`, `limit`.

Create team: `{"team_name": "Tigers", "state": "TX", "conference": "5A", "district": "9", "school": "Central High", "grade_id": 1}`  (grade_id comes from `GET /grades`)

Add player: `{"first_name": "Sam", "last_name": "Lee", "jersey_number": 7, "jersey_size": "L", "pant_size": "32", "sock_size": "M"}`

Add design: `{"design_name": "Home", "jersey_color": "#112233", "pant_color": "#FFFFFF", "sock_color": "#112233", "number_color": "#FFCC00", "customization": {"font": "Block", "stripes": []}}`

## Team code and player verification
Every team gets an 8 character `team_code` (letters and numbers, no 0/O/1/I/L) when it is created.
The coach shares it with the players. Run `alembic upgrade head` (migration `gia0006`): old teams get a code,
and the roster role gets the new `team.join` permission.

Coach side
- `team_code`, `player_count` and `verified_count` are in `POST /teams`, `GET /teams`, `GET /teams/{id}`.
- Every player has `is_verified` (false/true = 0/1), `verified_at`, `is_claimed`, `claimed_by_name`.
- `POST /teams/{id}/regenerate-code` gives a new code (the old one stops working, linked players stay linked).
- `POST /teams/{id}/players/{player_id}/unlink` removes a wrong login link.
- If the coach changes a player's details, `is_verified` goes back to 0.

Player side (role `roster`, permission `team.join`)
| API | Use |
|---|---|
| GET /roster/join/{team_code} | see everything the coach added (team, players, uniforms) |
| POST /roster/join/{team_code}/claim `{"player_id": 12}` | "this row is me" |
| GET /roster/my-players, GET /roster/my-teams | my records / my teams |
| PATCH /roster/my-players/{id} | edit my details (sets is_verified back to 0) |
| POST /roster/my-players/{id}/verify | "everything is fine", sets is_verified to 1 |

A login can be linked to one player per team, and a player row to one login.
Codes are not rate limited yet, so add limiting before going live.

### Store: categories, sub categories and store products (superadmin)
Run `alembic upgrade head` (migrations `gia0011` to `gia0013`). Store products are **separate from sport products**.
Admin = permission `catalog.manage`; every logged-in user can read (inactive items are hidden from them).

**Categories** (sub categories are sent in the same call)

| API | What it does |
|---|---|
| GET /store/categories | all categories, each with its `subcategories` (`?include_inactive=true` for admin) |
| POST /store/categories | `{"category_name": "Sleeves", "subcategories": ["Adult sleeves", "Youth sleeves"]}` (sub categories optional; also `is_active`, `sort_order`) |
| PATCH /store/categories/{id} | send only what changes. `subcategories` is the **full list** the category should have: new names are added, names left out are removed (409 while store products use them). Existing names keep their id. The list order is the display order |
| GET, DELETE /store/categories/{id} | read / delete (409 if store products use it; its sub categories go with it) |
| GET, POST /store/categories/{id}/subcategories | list / add one more: `{"subcategory_name": "Kids"}` |
| PATCH, DELETE /store/subcategories/{id} | rename (`subcategory_name`) or switch off / delete (409 if store products use it) |

**Store products** (screen: basic info, media, stock by colour and size)

| API | What it does |
|---|---|
| GET /store/products | the list: `?category_id=`, `?subcategory_id=`, `?search=` (name or SKU), `?limit=&offset=`; returns `{"total", "items"}` |
| GET /store/products/{id} | one product |
| POST /store/products | **one call**, form-data (below) |
| PATCH /store/products/{id} | **one call**, form-data, send only what changes (below) |
| GET /store/products/{id}/stock | stock of the product: every colour + size row and `total_stock` |
| PUT /store/products/{id}/stock | **JSON body** (easy in Swagger): the full stock as a list of `{"colors": [...], "sizes": [...], "quantity": n}`; rows not in the list are removed, `[]` clears |
| DELETE /store/products/{id} | delete with all photos and stock |
| DELETE /store/products/{id}/photos/{photo_id} | delete one photo (if it was the main one, the next photo becomes main) |

POST fields (form-data): `name`*, `category_id`*, `subcategory_id`, `price`* (US dollars. Prices are always in USD: the response has `currency: "USD"`, the store shows `$`. There is no currency column; if other currencies are ever needed, a `currency` column can be added),
`description`, `is_active` ("Live on store"), `sort_order`,
`main_photo` (one file, the photo shown in the store), `other_photos` (many files, the rest),
`stock_items` (JSON text, a list; a form cannot hold a list of objects, so it goes as text. To add stock in Swagger the easy way, use `PUT /store/products/{id}/stock` after creating the product, it takes a normal JSON body).
The SKU is made by the code (`GIA-00012`); you do not send it.

`stock_items` follows the screen: every entry has **colors**, **sizes** and **quantity**, and each colour + size
combination gets that quantity:
```json
[{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10},
 {"colors": ["Green"], "sizes": ["S"], "quantity": 5}]
```
This saves 5 rows (Red M, Red L, Blue M, Blue L = 10 each, Green S = 5) and `total_stock` = 45.
If the same colour + size appears in two entries, the quantities are added.

PATCH works the same way, send only what changes:
- `main_photo` (file) **replaces** the main photo (the old main file is deleted); `other_photos` are **added**.
- `main_photo_id` makes an existing photo the main one (the old main stays as a normal photo).
- `stock_items` is the **full** stock: changed rows are updated, new rows added, rows left out removed; `[]` clears it.
- Changing `category_id` clears the old sub category unless a new `subcategory_id` is sent.

Response: `price` + `currency` (`USD`), `total_stock` (sum of the stock rows), `main_photo` `{id, photo_url, is_main}`,
`other_photos` (the rest), `stock_items` `[{id, color, size, quantity}]`, `category_name`, `subcategory_name`, `sku`, `is_active`.

Tables: `categories`, `sub_categories` (`category_id`), `store_products`, `store_product_photos` (`is_main`),
`store_product_stocks` (colour + size + quantity). Photos are saved in `uploads/store`.

### Sports, uniform types and uniforms (superadmin)
Run `alembic upgrade head` (migrations `gia0014`, `gia0015`, `gia0016`), then `python -m app.seed` to add the default product types.
`gia0014`: old `sport_products` / `sport_product_photos` are copied into the uniform tables (every old product becomes a
"Game Uniform" with one product).
`gia0015`: the free text `product_type` of a product becomes `uniform_product_type_id` (every different old text becomes a row
in `uniform_product_types`), and packs get `uniform_pack_main_photo` (existing packs have none until the admin sends one with PATCH).

Relation: **sport -> sport_uniforms -> sport_uniform_items -> sport_uniform_item_photos**. Every uniform has a
**uniform type** (`uniform_types`) and every product has a **uniform product type** (`uniform_product_types`).
Admin = permission `catalog.manage`; every logged-in user can read (inactive items are hidden from them).

**Sports**

| API | What it does |
|---|---|
| GET /sports | active sports, each with its **uniforms, their products and photos** (`?include_inactive=true` for admin) |
| GET /sports/{id} | one sport with its uniforms |
| POST /sports | **one call**, form-data: `name`, `photo` (PNG, JPG, WEBP, optional), optional `slug`, `is_active`, `sort_order` |
| PATCH /sports/{id} | **one call**, form-data, send only what changes: `name` and / or `photo`, `is_active`, `sort_order`, `slug`; `remove_photo=true` deletes the photo |
| DELETE /sports/{id} | delete (its uniforms, products and photos go with it; 409 if a team design uses it, turn it off instead) |

**Uniform types** (add / edit / delete; JSON body). The `id` of a type is the number a uniform stores as `uniform_type_id`.
Two types are created by the migration / seed: `Pack` (id 1, `is_pack = true`) and `Game Uniform` (`is_pack = false`).

| API | What it does |
|---|---|
| GET /uniform-types | types for the dropdown (`?include_inactive=true` for admin) |
| GET /uniform-types/{id} | one type |
| POST /uniform-types | `{"name": "Practice", "is_pack": false, "is_active": true, "sort_order": 0}` (409 if the name exists) |
| PATCH /uniform-types/{id} | send only what changes. `is_pack` cannot change while uniforms of the type already have products (409) |
| DELETE /uniform-types/{id} | 409 while uniforms use it (turn it off instead) |

**Uniform product types** (T-Shirt, Pant, Bag ... JSON body). The `id` is the number a product stores as `uniform_product_type_id`.
Seeded: T-Shirt, Jersey, Shorts, Pant, Jacket, Socks, Cap, Bag.

| API | What it does |
|---|---|
| GET /uniform-product-types | product types for the dropdown (`?include_inactive=true` for admin) |
| GET /uniform-product-types/{id} | one product type |
| POST /uniform-product-types | `{"name": "Gloves", "is_active": true, "sort_order": 0}` (409 if the name exists) |
| PATCH /uniform-product-types/{id} | send only what changes |
| DELETE /uniform-product-types/{id} | 409 while products use it (turn it off instead) |

**Uniforms of a sport** (a uniform = `uniform_name` + `uniform_type_id` + sport)

| API | What it does |
|---|---|
| GET /sports/{id}/uniforms | uniforms of the sport (same shape as inside GET /sports) |
| GET /uniforms/{id} | one uniform with its products |
| **POST /sports/{id}/uniforms** | creates the uniform with its main photo (Pack) and first product (form-data, see below) |
| PATCH /uniforms/{id} | form-data, send only what changes: `uniform_name`, `uniform_type_id`, `sport_id`, `is_active`, `sort_order`, `uniform_pack_main_photo`. Pack to not pack (or back) is blocked (409) while the uniform has products |
| DELETE /uniforms/{id} | delete with its main photo, all its products and photo files |
| POST /uniforms/{id}/items | add a product: `uniform_product_name`, `uniform_product_type_id`, optional `sort_order` + all photos of the kind (below) |
| PATCH /uniform-items/{id} | send only what changes: `uniform_product_name`, `uniform_product_type_id`, `sort_order`; a photo you send **replaces** the photo in that place |
| DELETE /uniform-items/{id} | delete the product and its photos |
| DELETE /uniform-items/{id}/photos/{slot} | delete one photo; slot = `front`, `back`, `home_front`, `home_back`, `away_front` or `away_back` |

**POST /sports/{id}/uniforms** (form-data). Always: `uniform_name`, `uniform_type_id`, optional `is_active`, `sort_order`. **All photos are optional** (they can be added later). Then, by the type:
- **Pack** (`is_pack = true`): many products, saved in the same call. Send these fields once per product (in Swagger click
  "Add item" on each list), all in the **same order**:
  - `uniform_product_name` and `uniform_product_type_id` (same count, 1 to 30 products)
  - `front` and `back` photos: the front and back photo of **each** product, in the same order as the products
    (item 1 = product 1 ...). A product without a photo yet: leave its box empty (the others keep their photos).
    A frontend can also send the files `front_0`, `back_0`, `front_1` ... instead (number = place of the product, from 0).
    Wrong number of boxes, or the same photo sent twice (list and `front_0`), gives 422.
  - `uniform_pack_main_photo`: main photo of the pack (optional)
  - `home_*` / `away_*` photos give 422. A Pack without products gives 422.
  - More products later: POST /uniforms/{id}/items (name + type id required, `front` / `back` optional).
- **Any other type** (Baseball Jersey, Pants, Socks ...): **no main photo**, no product fields needed. Send the photos you have:
  `home_front`, `home_back` (home) and `away_front`, `away_back` (away). The API creates the one product and names it like the uniform
  (`uniform_product_type_id` is empty). The 4 photos are also returned on the uniform itself (`home_front_photo_url`, `home_back_photo_url`,
  `away_front_photo_url`, `away_back_photo_url`; `null` for a Pack). If you do send `uniform_product_name` / `uniform_product_type_id` they are used.
  `uniform_pack_main_photo`, `front`, `back` and `front_0` ... give 422. A second product gives 409.
- Checks (nothing is saved if one fails): the type must exist and be on; every `uniform_product_type_id` must exist (404) and be on (422);
  names are required for pack products (max 100); photos must be PNG, JPG or WEBP (400); duplicate `uniform_name` in the sport gives 409.
- PATCH /uniforms/{id}: `uniform_pack_main_photo` replaces the main photo, `remove_pack_main_photo=true` deletes it. A Pack that becomes
  not-pack loses its main photo.

Response of a uniform (also nested inside every sport as `uniforms`). Photo fields that do not apply to the type are `null`:
```json
{"id": 1, "sport_id": 1, "uniform_name": "Full Kit", "uniform_type_id": 1, "uniform_type_name": "Pack",
 "is_pack": true, "uniform_pack_main_photo_url": "http://.../uploads/products/m.png",
 "home_front_photo_url": null, "home_back_photo_url": null, "away_front_photo_url": null, "away_back_photo_url": null, "is_active": true, "sort_order": 0,
 "items": [{"id": 1, "sport_uniform_id": 1, "uniform_product_name": "Shirt", "uniform_product_type_id": 1,
            "uniform_product_type_name": "T-Shirt", "sort_order": 0,
            "front_photo_url": "http://.../uploads/products/a.png", "back_photo_url": "http://.../uploads/products/b.png",
            "home_front_photo_url": null, "home_back_photo_url": null,
            "away_front_photo_url": null, "away_back_photo_url": null}]}
```
**Removed APIs:** `/sports/{id}/products`, `/products/{id}` and `/products/{id}/photos/{photo_id}` (replaced by the uniform APIs above).
**Renamed fields:** `product_name` -> `uniform_product_name`; `product_type` (text) -> `uniform_product_type_id` (+ `uniform_product_type_name` in responses).
Files are saved in `uploads/sports` and `uploads/products`.

### Grades
Run `alembic upgrade head` (migration `gia0008`). It creates the `grades` table with 10 grades (Varsity, Junior Varsity, ...),
links old teams by their old grade text and adds `teams.grade_id`.

| API | Permission | Use |
|---|---|---|
| GET /grades | login | dropdown for the team form, send the chosen id as `grade_id` |
| GET /grades/mine | team.view | grades the coach has teams in: `team_count` and `player_count` of each grade |
| GET /grades/{grade_id}/teams | team.view | all teams of the coach in that grade, each with `player_count`, plus the grade totals |

- One coach cannot have the same team name twice in the same grade (any letter case): `409 The team "Tigers" already exists in the grade "Varsity".`
  The same name is fine in another grade or for another coach. It is checked in `POST /teams`, `PATCH /teams/{id}` and by a database unique key.
- A team response has `grade_id` and `grade_name`. A team without a grade is allowed and is not checked.
- Superadmin and organizer see the grades and teams of all coaches.

### Find a team by name
`GET /teams/by-name/{team_name}` (team.view): enter a team name (part of the name is enough, any letter case).
You get every matching team with `team_code`, `player_count`, `verified_count`, all `players` and all `uniforms`
(colors, customization JSON, previews). A coach gets only his own teams; superadmin and organizer get all.

### Tables
- `sports`: sports with photo; `uniform_types`: Pack, Game Uniform ... (`is_pack`); `sport_uniforms`: uniform of a sport (name, type, sport);
  `sport_uniform_items`: products of a uniform (name, type); `sport_uniform_item_photos`: front / back photos (pack) or home / away front / back photos
- `grades`: dropdown list for the team form (teams point to it with `grade_id`)
- `teams`, `players`, `uniform_customizers`: teams, roster entries (not login accounts), saved uniform customizations (colors, layers JSON, front/back previews)
- `uniform_customizer_assets`: logos and sponsor logos of a team (linked by `team_id`)
- `users`: login data (name, email, password, role, status)
- `user_profiles`: one per user (photo, phone, address)
- `social_accounts`: Google / Apple / GIU links
- `roles`: permissions of each role
- `revoked_tokens`: logged-out tokens

Photos are saved in `uploads/` (keep this folder when updating). Anyone who has the photo link can open it.

## Response messages
Errors always look like this (`app/errors.py`):
```json
{"success": false, "message": "You do not have permission to access this feature.", "errors": []}
```
For form errors (422), `errors` lists each field. Show `message` to the user.

## Email
With `SMTP_HOST` empty the verify link is printed in the terminal.
For Gmail: SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, SMTP_USER=your address,
SMTP_PASSWORD="a Google App Password" (not your normal password).

A `127.0.0.1` link opens only on this computer. After deploying, set APP_BASE_URL to your https domain.

## Social login
The app signs in with the provider and sends the token:
```json
{"provider": "google", "token": "ID_TOKEN", "user_type": 2}
```
- google: ID token. Set GOOGLE_CLIENT_IDS.
- apple: identity token. Set APPLE_CLIENT_IDS (bundle ID / services ID).
- giu: set GIU_VERIFY_URL. The request/response in `app/social.py` is assumed; match it to the real GIU API.

## Not included
Refresh tokens, login rate limiting, phone OTP, removing location data from photos.
