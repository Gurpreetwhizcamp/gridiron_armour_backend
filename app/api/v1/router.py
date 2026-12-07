from fastapi import APIRouter

from app.api.v1 import auth, cart, coach, designs, devices, giu, orders, store
from app.api.v1.admin import management, master, products

api_router = APIRouter()

# Coach / mobile
for r in (auth.router, giu.router, coach.router, designs.router, store.router, cart.router,
          orders.router, devices.router):
    api_router.include_router(r)

# Admin (APIs only)
api_router.include_router(auth.admin_router)
for r in (*master.routers, products.router, *management.routers):
    api_router.include_router(r)
