import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.services import storage

logging.basicConfig(level=logging.INFO)
storage.ensure_dirs()

app = FastAPI(title=settings.APP_NAME, version="1.0.0",
              description="Admin APIs and Flutter coach mobile APIs. All endpoints are under /api/v1.")
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
install_error_handlers(app)
app.include_router(api_router, prefix="/api/v1")

# Only PRODUCT images are public. Uniform PNG/JSON are private and served by authenticated endpoints.
app.mount("/media/products", StaticFiles(directory=storage.ROOT / "products"), name="product-media")


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok"}
