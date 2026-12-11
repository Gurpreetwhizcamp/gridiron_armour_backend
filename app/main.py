from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.errors import register_error_handlers
from app.routers import auth, grades, profile, roles, roster, sports, store, teams, uniform_product_types, uniform_types, uniforms, users

app = FastAPI(title="GIA Auth API")
register_error_handlers(app)
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(users.router)
app.include_router(roles.router)
app.include_router(teams.router)
app.include_router(teams.players_router)
app.include_router(roster.router)
app.include_router(sports.router)
app.include_router(grades.router)
app.include_router(uniform_types.router)
app.include_router(uniform_product_types.router)
app.include_router(uniforms.router)
app.include_router(store.router)

Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")
