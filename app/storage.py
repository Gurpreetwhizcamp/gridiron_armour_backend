"""Photo storage. To move to S3 or Azure Blob, change only this file."""
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.config import settings

PHOTOS = Path(settings.UPLOAD_DIR) / "profiles"


def _extension(data: bytes) -> str | None:
    # look at the file content, not the name sent by the client
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save_photo(file: UploadFile) -> str:
    limit = settings.MAX_PHOTO_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Photo must be smaller than {settings.MAX_PHOTO_MB} MB.")
    extension = _extension(data)
    if not extension:
        raise HTTPException(400, "Please upload a JPG, PNG or WEBP image.")
    PHOTOS.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{extension}"
    (PHOTOS / name).write_bytes(data)
    return name


def delete_photo(name: str | None) -> None:
    if name:
        (PHOTOS / name).unlink(missing_ok=True)


def photo_url(name: str | None) -> str | None:
    return f"{settings.APP_BASE_URL.rstrip('/')}/uploads/profiles/{name}" if name else None


# ---- design files: preview PNGs and logo / sponsor images ----
DESIGNS = "designs"   # uploads/designs/   preview PNGs made by the customizer
ASSETS = "assets"     # uploads/assets/    logos and sponsor images of a team
SPORTS = "sports"     # uploads/sports/    sport photos (admin)
STORE = "store"        # uploads/store/     photos of store products (admin)
PRODUCTS = "products"  # uploads/products/  photos of sport uniform products: front / back, home / away (admin)


def read_image(file: UploadFile, allowed: set[str], label: str) -> tuple[bytes, str]:
    """Checks size and real file type. Nothing is written yet."""
    limit = settings.MAX_DESIGN_FILE_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File must be smaller than {settings.MAX_DESIGN_FILE_MB} MB.")
    extension = _extension(data)
    if extension not in allowed:
        raise HTTPException(400, f"Please upload a {label} image.")
    return data, extension


def write_upload(folder: str, data: bytes, extension: str) -> str:
    target = Path(settings.UPLOAD_DIR) / folder
    target.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{extension}"
    (target / name).write_bytes(data)
    return name


def delete_upload(folder: str, name: str | None) -> None:
    if name:
        (Path(settings.UPLOAD_DIR) / folder / name).unlink(missing_ok=True)


def upload_url(folder: str, name: str | None) -> str | None:
    return f"{settings.APP_BASE_URL.rstrip('/')}/uploads/{folder}/{name}" if name else None


def has_file(file: UploadFile | str | None) -> bool:
    """An empty file box in Swagger / Postman (nothing, or an empty text value) counts as 'no file sent'."""
    return file is not None and bool(getattr(file, "filename", None))
