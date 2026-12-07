from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings
from app.core.errors import AppError


class Base(DeclarativeBase):
    pass


_kwargs = {"pool_pre_ping": True}
if not settings.DATABASE_URL.startswith("sqlite"):
    _kwargs["pool_recycle"] = 1800
engine = create_engine(settings.DATABASE_URL, **_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---- Separate, read-only connection to the existing GIU database ----
_giu_engine = None


def get_giu_engine():
    """Lazily create the GIU engine. GIU data is only ever READ through this."""
    global _giu_engine
    if not settings.GIU_DATABASE_URL:
        raise AppError(503, "GIU database is not configured", "giu_not_configured")
    if _giu_engine is None:
        _giu_engine = create_engine(settings.GIU_DATABASE_URL, pool_pre_ping=True, pool_recycle=1800)
    return _giu_engine
