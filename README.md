# GRIDIRON ARMOUR Platform API (FastAPI + MySQL)

Backend for the admin panel APIs and the Flutter coach mobile app, built from
`Project_Flow_Requirements_Review.pdf`. No Docker; plain Python.

> **Status:** generated from the requirements draft. It compiles and passes static checks, but was **not
> run against MySQL / Stripe / Firebase / SMTP** when generated. Run the smoke test, then walk the
> Swagger UI before relying on it. Items marked **TODO/ASSUMPTION** below are decisions the document left open.

## 1. Setup
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # then edit values
# create an empty MySQL database (utf8mb4), e.g. uniform_app
alembic revision --autogenerate -m "initial schema"    # first time only; commit the generated file
alembic upgrade head
python -m scripts.seed                                 # roles, permissions, settings, first superadmin
uvicorn app.main:app --reload
```
Swagger UI: http://localhost:8000/docs  (all endpoints are under `/api/v1/`).

Smoke tests (SQLite in memory, no external services): `ENV=test pytest -q`

## 2. Layout
```
app/
  core/        config, DB engines (app + read-only GIU), security, pagination, errors, rate limit
  models/      every table from section 9 of the document (+ stripe_events for webhook idempotency)
  services/    storage, pricing (authoritative totals), orders (payment finalisation, stock),
               stripe, email (SMTP + Jinja2), notifications (FCM), giu (adapter), settings
  api/v1/      coach/mobile routers;  api/v1/admin/  admin routers
  templates/email/   reusable HTML email templates
migrations/    Alembic        scripts/seed.py   first-run data
```

## 3. What is implemented (by document phase)
| Phase | Done |
|---|---|
| 1 | Config, two DB connections, SQLAlchemy, Alembic, pagination/response conventions, seeds |
| 2 | Coach register / verify email / login / refresh (rotating, reuse-detecting) / logout / forgot+reset (single-use, expiring) / Google + Apple token validation / admin auth + profile / dynamic RBAC (DB roles, permissions, role-permission mapping) |
| 3 | GIU connect/disconnect/status, list GIU teams, selective import (no duplicates, per-team transaction), import logs |
| 4 | Coach dashboard, team + player CRUD (ownership enforced on every call, soft delete, search/pagination) |
| 5 | PNG + JSON upload (magic-byte + size + safe filename checks), saved designs, **private** authenticated file download |
| 6 | Sports, sport types, colors, fonts, sizes, nested categories (admin CRUD) |
| 7 | Products, main/related images, color/size variants with own SKU + stock, default variant, filters |
| 8 | Unified cart (store items + one line per player uniform), coupons, backend-calculated totals |
| 9 | Checkout -> pending order + immutable snapshots + Stripe PaymentIntent; signed, idempotent webhook; stock deduction under row locks; refunds |
| 10 | SMTP templates + email log; FCM device tokens, push, notification history/read state, invalid-token deactivation |
| 11 | Admin dashboard, coach/order/payment/coupon/notification/settings APIs |
| 12 | Smoke test, this README. (Full integration tests and a deployment guide are still to do.) |

## 4. Configure before go-live
* **GIU (blocking, doc question #9):** edit `app/services/giu_service.py`.
  `authenticate()` must call GIU's *real* login (set `GIU_AUTH_URL`; default contract is a placeholder) and
  `GIU_SCHEMA` must be mapped to the real GIU table/column names. Use a **read-only** MySQL account for
  `GIU_DATABASE_URL`. Password hashes are never read or guessed.
* **Stripe:** set keys; point a webhook to `POST /api/v1/webhooks/stripe` with events
  `payment_intent.succeeded`, `payment_intent.payment_failed`, `payment_intent.canceled`, `charge.refunded`.
  Local testing: `stripe listen --forward-to localhost:8000/api/v1/webhooks/stripe`.
* **Email:** SMTP_* values. Without `SMTP_HOST` mails are skipped and logged as `skipped`.
* **FCM:** point `FCM_CREDENTIALS_FILE` at the Firebase service-account JSON. Without it pushes are logged as `skipped`.
* **Settings (Admin > Application settings):** currency, timezone, `uniform_base_price`,
  `uniform_customization_fee`, `shipping_flat_rate`, `tax_percent`.
* **Production:** set a long random `JWT_SECRET`, restrict `CORS_ORIGINS`, put nginx/HTTPS in front,
  back up the `uploads/` directory and MySQL. Run several workers with
  `uvicorn app.main:app --workers 4` (the login rate limiter is per-process; use nginx/Redis limits if you scale out).

## 5. Assumptions made where the document asked you to confirm (section 12)
| # | Decision in this code | Where to change |
|---|---|---|
| 1 | Open coach registration | `auth.register` |
| 2 | Email verification **required** before login | `REQUIRE_EMAIL_VERIFICATION` |
| 3 | Player role seeded, **no player APIs** | - |
| 4 | A player belongs to one team | `players.team_id` |
| 5 | Sizes default to the roster; coach may override per order (roster untouched) | `cart.add_uniform`, `pricing._uniform_line` |
| 6 | **Uniform price = `uniform_base_price + uniform_customization_fee`, both default 0.00** - set real values; quantity breaks not implemented | `pricing.py` |
| 7 | Designs editable; old files kept; orders snapshot design + paths | `designs.update_design` |
| 8 | GIU import is a one-time copy (no re-sync) | `giu.import_teams` |
| 10 | **No stock reservation.** Stock is validated at checkout and deducted when payment succeeds. If stock ran out meanwhile the order is flagged `needs_review` | `order_service.finalize_paid_order` |
| 11 | Flat shipping + percentage tax from settings | `pricing.compute_cart` |
| 12 | Single currency from settings (default `usd`), stored on every order | settings |
| 13 | Flow: pending_payment -> confirmed -> processing -> shipped -> delivered; cancel before shipped | `order_service.STATUS_FLOW` |
| 14 | Coach can cancel only **unpaid** orders; admin cancels paid ones (stock restored) and refunds explicitly (full or partial) | `orders.py`, `admin/management.py` |
| 15 | Uniform PNG/JSON **private** (owner or superadmin); product images public | `designs.py`, `main.py` |
| 16 | Admin = APIs only | - |

## 6. Endpoint map (see /docs for schemas)
Coach: `/auth/*`, `/giu/*`, `/coach/dashboard|teams|players`, `/designs`, `/store/categories|products`,
`/cart`, `/checkout`, `/orders`, `/devices`, `/notifications`.
Admin: `/admin/auth/*`, `/admin/dashboard`, `/admin/roles`, `/admin/coaches`, `/admin/sports`, `/admin/sport-types`,
`/admin/colors`, `/admin/fonts`, `/admin/sizes`, `/admin/categories`, `/admin/products` (+images, variants),
`/admin/orders`, `/admin/payments` (+refund), `/admin/coupons`, `/admin/notifications`, `/admin/settings`.

Errors always look like `{"success": false, "error": {"code", "message", "details"}}`.
Listings accept `page, page_size (max 100), search, sort_by, sort_order` (+ module filters) and return
`items, page, page_size, total_records, total_pages`.

## 7. Known limitations / next steps
* Not run end-to-end yet; expect small fixes on first run against real MySQL/Stripe.
* Re-adding a color/size combination of a soft-deleted variant hits the DB unique constraint (409).
* Webhook-driven cart clearing empties the whole cart after a successful payment.
* No unpaid-order expiry job (needed if you enable stock reservation).
* The `addresses` table exists but saved-address endpoints are not exposed.
* Add Alembic migration file to source control after the first `--autogenerate`.
