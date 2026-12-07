"""Local file storage. Only RELATIVE paths are stored in MySQL, so moving to S3 later
means replacing these few functions."""
import json
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.errors import AppError

ROOT = Path(settings.UPLOAD_DIR).resolve()
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
IMAGE_MAGIC = {
    ".png": [PNG_MAGIC],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}


def ensure_dirs() -> None:
    for sub in ("products", "uniforms"):
        (ROOT / sub).mkdir(parents=True, exist_ok=True)


def resolve(rel_path: str) -> Path:
    """Resolve a stored relative path, refusing anything outside the upload root."""
    full = (ROOT / rel_path).resolve()
    if ROOT != full and ROOT not in full.parents:
        raise AppError(400, "Invalid file path", "invalid_path")
    return full


def _read_limited(file: UploadFile) -> bytes:
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, f"File too large (max {settings.MAX_UPLOAD_MB} MB)", "file_too_large")
    if not data:
        raise AppError(400, "Empty file", "empty_file")
    return data


def _write(data: bytes, subdir: str, ext: str) -> str:
    folder = ROOT / subdir
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"  # never trust the client's filename
    (folder / name).write_bytes(data)
    return f"{subdir}/{name}"


def save_image(file: UploadFile, subdir: str) -> str:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in IMAGE_MAGIC:
        raise AppError(400, "Only PNG, JPG or WEBP images are allowed", "invalid_file_type")
    data = _read_limited(file)
    if not any(data.startswith(m) for m in IMAGE_MAGIC[ext]):
        raise AppError(400, "File content does not match its extension", "invalid_file_type")
    return _write(data, subdir, ext)


def save_png(file: UploadFile, subdir: str) -> str:
    if Path(file.filename or "").suffix.lower() != ".png":
        raise AppError(400, "Preview must be a .png file", "invalid_file_type")
    data = _read_limited(file)
    if not data.startswith(PNG_MAGIC):
        raise AppError(400, "Invalid PNG file", "invalid_file_type")
    return _write(data, subdir, ".png")


def save_json(file: UploadFile, subdir: str) -> tuple[str, object]:
    if Path(file.filename or "").suffix.lower() != ".json":
        raise AppError(400, "Configuration must be a .json file", "invalid_file_type")
    data = _read_limited(file)
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AppError(400, "Invalid JSON file", "invalid_json")
    return _write(data, subdir, ".json"), parsed


def delete_file(rel_path: str | None) -> None:
    if not rel_path:
        return
    try:
        p = resolve(rel_path)
        if p.is_file():
            p.unlink()
    except (AppError, OSError):
        pass


def media_url(rel_path: str | None) -> str | None:
    """Only product images are public (served under /media/products)."""
    return f"{settings.BASE_URL}/media/{rel_path}" if rel_path else None
