"""Products of a sport (Jersey, Shorts ...) with their home and away photos (table: sport_products).
Managed by the admin (catalog.manage). Everybody who is logged in can read them.

Sport -> has many products -> each product has home photos and away photos.
"""
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Sport, SportProduct, SportProductPhoto, User
from app.security import get_current_user, permissions_of, require_permission
from app.storage import PRODUCTS, delete_upload, has_file, read_image, write_upload
from app.team_schemas import SportProductOut

router = APIRouter(tags=["Sport products"])

MAX_PHOTOS_PER_PRODUCT = 30
NAME_TAKEN = "This sport already has a product with this name."


def get_sport(db: Session, sport_id: int) -> Sport:
    sport = db.get(Sport, sport_id)
    if not sport:
        raise HTTPException(404, "Sport not found.")
    return sport


def get_product(db: Session, product_id: int) -> SportProduct:
    product = db.get(SportProduct, product_id)
    if not product:
        raise HTTPException(404, "Product not found.")
    return product


def clean_product_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 100:
        raise HTTPException(422, "Product name is required (up to 100 characters).")
    return name


def read_photos(home: list[UploadFile] | None, away: list[UploadFile] | None) -> list[tuple[str, bytes, str]]:
    """Checks every image first (size and real file type). Nothing is saved yet."""
    images = []
    for variant, files in (("home", home), ("away", away)):
        for file in files or []:
            if has_file(file):
                images.append((variant, *read_image(file, {"png", "jpg", "webp"}, "PNG, JPG or WEBP")))
    return images


def save_photos(db: Session, product: SportProduct, images: list[tuple[str, bytes, str]]) -> list[str]:
    """Writes the files and adds the rows. Returns the file names (so they can be removed if the commit fails)."""
    order = len(product.photos)
    names = []
    for variant, data, extension in images:
        name = write_upload(PRODUCTS, data, extension)
        names.append(name)
        db.add(SportProductPhoto(sport_product_id=product.id, variant=variant, file_name=name, sort_order=order))
        order += 1
    return names


def commit_or_cleanup(db: Session, new_files: list[str]) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        for name in new_files:
            delete_upload(PRODUCTS, name)
        raise HTTPException(409, NAME_TAKEN)


@router.get("/sports/{sport_id}/products", response_model=list[SportProductOut])
def list_products(sport_id: int, include_inactive: bool = False, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Products of a sport, each with its home_photos and away_photos. Admin can add include_inactive=true."""
    query = (select(SportProduct).where(SportProduct.sport_id == get_sport(db, sport_id).id)
             .options(selectinload(SportProduct.photos)).order_by(SportProduct.sort_order, SportProduct.id))
    if not (include_inactive and "catalog.manage" in permissions_of(db, user.role)):
        query = query.where(SportProduct.is_active)
    return db.scalars(query).all()


@router.post("/sports/{sport_id}/products", response_model=SportProductOut, status_code=201)
def add_product(sport_id: int, product_name: str = Form(...),
                home_photos: list[UploadFile] = File(default=[]), away_photos: list[UploadFile] = File(default=[]),
                is_active: bool = Form(True), sort_order: int = Form(0, ge=0, le=999),
                db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """ONE call adds a product with its photos (form-data):
    product_name, home_photos (one or more files), away_photos (one or more files), optional is_active, sort_order."""
    sport = get_sport(db, sport_id)
    product_name = clean_product_name(product_name)
    images = read_photos(home_photos, away_photos)
    if len(images) > MAX_PHOTOS_PER_PRODUCT:
        raise HTTPException(409, f"A product can have at most {MAX_PHOTOS_PER_PRODUCT} photos.")
    product = SportProduct(sport_id=sport.id, product_name=product_name, is_active=is_active, sort_order=sort_order)
    db.add(product)
    try:
        db.flush()  # gets the product id (and catches a duplicate name before any file is written)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, NAME_TAKEN)
    files = save_photos(db, product, images)
    commit_or_cleanup(db, files)
    db.refresh(product)
    return product


@router.patch("/products/{product_id}", response_model=SportProductOut)
def update_product(product_id: int, product_name: str | None = Form(None), sport_id: int | None = Form(None, ge=1),
                   is_active: bool | None = Form(None), sort_order: int | None = Form(None, ge=0, le=999),
                   home_photos: list[UploadFile] = File(default=[]), away_photos: list[UploadFile] = File(default=[]),
                   db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """ONE call edits the product (form-data). Send only what changes.
    home_photos / away_photos are ADDED to the existing photos. Remove a photo with DELETE /products/{id}/photos/{photo_id}."""
    product = get_product(db, product_id)
    images = read_photos(home_photos, away_photos)
    if product_name is None and sport_id is None and is_active is None and sort_order is None and not images:
        raise HTTPException(422, "Please send something to change.")
    if len(product.photos) + len(images) > MAX_PHOTOS_PER_PRODUCT:
        raise HTTPException(409, f"A product can have at most {MAX_PHOTOS_PER_PRODUCT} photos.")
    if product_name is not None:
        product.product_name = clean_product_name(product_name)
    if sport_id is not None:
        product.sport_id = get_sport(db, sport_id).id
    if is_active is not None:
        product.is_active = is_active
    if sort_order is not None:
        product.sort_order = sort_order
    files = save_photos(db, product, images)
    commit_or_cleanup(db, files)
    db.refresh(product)
    return product


@router.delete("/products/{product_id}")
def delete_product(product_id: int, db: Session = Depends(get_db),
                   _: User = Depends(require_permission("catalog.manage"))):
    product = get_product(db, product_id)
    files = [photo.file_name for photo in product.photos]
    db.delete(product)
    db.commit()
    for name in files:
        delete_upload(PRODUCTS, name)
    return {"success": True, "message": "Product deleted successfully."}


@router.delete("/products/{product_id}/photos/{photo_id}")
def delete_photo(product_id: int, photo_id: int, db: Session = Depends(get_db),
                 _: User = Depends(require_permission("catalog.manage"))):
    photo = db.get(SportProductPhoto, photo_id)
    if not photo or photo.sport_product_id != get_product(db, product_id).id:
        raise HTTPException(404, "Photo not found.")
    name = photo.file_name
    db.delete(photo)
    db.commit()
    delete_upload(PRODUCTS, name)
    return {"success": True, "message": "Photo deleted successfully."}
