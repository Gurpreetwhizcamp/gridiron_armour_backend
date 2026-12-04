# Gridiron Armour API — runnable reference backend

A modular FastAPI + MySQL 8.0 backend for the Gridiron Armour admin panel and mobile apps.
No Docker required. It includes a **demo mode** for GIU and payments so you can test the
end-to-end workflow with dummy data before connecting real providers.

## Included modules
- Authentication: coach registration, login, JWT, current profile.
- Database-driven roles and permissions: Superadmin (1), Coach (2), Player (3).
- Admin: dashboard, coaches, teams, players, colors, sizes, categories, products,
  product images, product colors, color-specific images, color-size variants,
  uniform configuration, order listing/status.
- Coach/mobile: teams, roster, team codes, player verification, uniform designs,
  team-curated products, store browsing, unified cart, selected-player uniform pricing,
  checkout, order history.
- Product model: one product → multiple colors → each color has its own images and
  available sizes → each color/size variant has its own SKU, price and stock.
- Mock GIU import and mock payment provider for local development.
- Pagination, upload validation, seed data, API docs and tests.

## Windows installation
1. Install Python 3.11+ and MySQL 8.0.
2. Create the database:
   `CREATE DATABASE gridiron_armour CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;`
3. Create a MySQL user and grant access to that database.
4. Copy `.env.example` to `.env`; set `DATABASE_URL` and a strong `SECRET_KEY`.
5. In PowerShell:
   `python -m venv venv`
   `venv\Scripts\activate`
   `pip install -r requirements.txt`
   `python -m app.seed`
   `uvicorn app.main:app --reload`
6. Visit `http://127.0.0.1:8000/docs`.
  
## Demo login
- Superadmin: `admin@gridiron.test` / `Admin@12345`
- Coach: `coach@gridiron.test` / `Coach@12345`
- Player: `player@gridiron.test` / `Player@12345`

Change these passwords immediately outside local testing. Demo users and records are created by
`python -m app.seed`. Seed data is for development only.

## Product creation example
`POST /api/v1/admin/products` with a JSON body:
```json
{
  "name": "Football Sleeves",
  "description": "Demo product",
  "category_id": 1,
  "color_ids": [1, 2],
  "variants": [
    {"color_id": 1, "size_id": 1, "sku": "SL-BLK-AS", "price": "20.00", "stock_quantity": 50},
    {"color_id": 1, "size_id": 2, "sku": "SL-BLK-AM", "price": "20.00", "stock_quantity": 30},
    {"color_id": 2, "size_id": 1, "sku": "SL-WHT-AS", "price": "21.00", "stock_quantity": 20}
  ]
}
```
Then upload general images:
`POST /api/v1/admin/products/{id}/images` as multipart form fields `image_type=main`
and `files` (one or more). Upload color-specific images:
`POST /api/v1/admin/products/{id}/colors/{color_id}/images`.

## Important demo boundaries
- `GIU_MODE=mock` creates deterministic sample team/player import results. Replace
  `app/services/giu.py` with calls to the real GIU API once its API contract is supplied.
- `PAYMENT_MODE=mock` marks a demo payment as paid. Do not use mock payments in production.
  Set up Stripe keys and implement provider verification before going live.
- This is a functional reference implementation, not a security-reviewed production release.
  Before production: add refresh-token rotation, email verification/reset delivery, Stripe
  signed webhook handling, rate limiting, malware scanning/object storage for uploads,
  stronger audit logging, full migrations, backup/restore drills, and security review.
- Money is stored as DECIMAL. Server recalculates cart/order totals; clients never submit totals.
