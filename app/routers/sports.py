import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Sport, SportUniform, SportUniformItem, UniformCustomizer, User
from app.security import get_current_user, permissions_of, require_permission
from app.seed import slugify
from app.storage import PRODUCTS, SPORTS, delete_upload, has_file, read_image, write_upload
from app.team_schemas import SportOut

router = APIRouter(prefix="/sports", tags=["Sports"])

EXISTS = "A sport with this name or slug already exists."
SLUG_RULE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Name cannot be empty.")
    if len(name) > 50:
        raise HTTPException(422, "Name must be at most 50 characters.")
    return name


def clean_slug(slug: str) -> str:
    slug = slug.strip().lower()
    if len(slug) > 60 or not SLUG_RULE.match(slug):
        raise HTTPException(422, "Slug can have only lowercase letters, numbers and single hyphens.")
    return slug


def sport_out(sport: Sport, show_inactive: bool) -> SportOut:
    """The sport with its uniforms, their products and photos. Inactive uniforms are hidden unless show_inactive."""
    out = SportOut.model_validate(sport)
    if not show_inactive:
        out.uniforms = [u for u in out.uniforms if u.is_active]
    return out


def sports_query():
    return select(Sport).options(
        selectinload(Sport.uniforms).selectinload(SportUniform.items).selectinload(SportUniformItem.photos)) \
        .order_by(Sport.sort_order, Sport.id)


@router.get("", response_model=list[SportOut])
def list_sports(include_inactive: bool = False, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    """Active sports, each with its uniforms (type, products, photos).
    Admin can add include_inactive=true to also see inactive sports and uniforms."""
    show_inactive = include_inactive and "catalog.manage" in permissions_of(db, user.role)
    query = sports_query() if show_inactive else sports_query().where(Sport.is_active)
    return [sport_out(s, show_inactive) for s in db.scalars(query).all()]


@router.get("/{sport_id}", response_model=SportOut)
def get_sport(sport_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """One sport with its uniforms (type, products, photos)."""
    sport = db.scalar(sports_query().where(Sport.id == sport_id))
    show_inactive = "catalog.manage" in permissions_of(db, user.role)
    if not sport or not (sport.is_active or show_inactive):
        raise HTTPException(404, "Sport not found.")
    return sport_out(sport, show_inactive)


@router.post("", response_model=SportOut, status_code=201)
def add_sport(name: str = Form(...), photo: UploadFile | None = File(None), slug: str | None = Form(None),
              is_active: bool = Form(True), sort_order: int = Form(0, ge=0, le=999),
              db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """One call creates the sport with its photo (form-data: name, photo, optional slug, is_active, sort_order)."""
    name = clean_name(name)
    slug = clean_slug(slug) if slug and slug.strip() else slugify(name)
    image = read_image(photo, {"png", "jpg", "webp"}, "PNG, JPG or WEBP") if has_file(photo) else None
    file_name = write_upload(SPORTS, *image) if image else None
    sport = Sport(name=name, slug=slug, is_active=is_active, sort_order=sort_order, photo=file_name)
    db.add(sport)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        delete_upload(SPORTS, file_name)
        raise HTTPException(409, EXISTS)
    return sport


@router.patch("/{sport_id}", response_model=SportOut)
def update_sport(sport_id: int, name: str | None = Form(None), photo: UploadFile | None = File(None),
                 remove_photo: bool = Form(False), slug: str | None = Form(None),
                 is_active: bool | None = Form(None), sort_order: int | None = Form(None, ge=0, le=999),
                 db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """One call changes the name and / or the photo (form-data). Send only what changes.
    remove_photo=true deletes the photo."""
    sport = db.get(Sport, sport_id)
    if not sport:
        raise HTTPException(404, "Sport not found.")
    new_photo = has_file(photo)
    if new_photo and remove_photo:
        raise HTTPException(422, "Send a new photo or remove_photo, not both.")
    if name is None and slug is None and is_active is None and sort_order is None and not new_photo and not remove_photo:
        raise HTTPException(422, "Please send something to change.")
    image = read_image(photo, {"png", "jpg", "webp"}, "PNG, JPG or WEBP") if new_photo else None
    if name is not None:
        sport.name = clean_name(name)
    if slug is not None:
        sport.slug = clean_slug(slug)
    if is_active is not None:
        sport.is_active = is_active
    if sort_order is not None:
        sport.sort_order = sort_order
    old = None
    new_file = None
    if image:
        old, new_file = sport.photo, write_upload(SPORTS, *image)
        sport.photo = new_file
    elif remove_photo:
        old, sport.photo = sport.photo, None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        delete_upload(SPORTS, new_file)
        raise HTTPException(409, EXISTS)
    delete_upload(SPORTS, old)
    db.refresh(sport)
    return sport


@router.delete("/{sport_id}")
def delete_sport(sport_id: int, db: Session = Depends(get_db),
                 _: User = Depends(require_permission("catalog.manage"))):
    sport = db.get(Sport, sport_id)
    if not sport:
        raise HTTPException(404, "Sport not found.")
    if db.scalar(select(UniformCustomizer.id).where(UniformCustomizer.sport_id == sport_id).limit(1)):
        raise HTTPException(409, "Designs use this sport. Turn it off instead of deleting it.")
    files = [(SPORTS, sport.photo)] + [(PRODUCTS, u.uniform_pack_main_photo) for u in sport.uniforms] \
        + [(PRODUCTS, ph.file_name) for u in sport.uniforms for i in u.items for ph in i.photos]
    db.delete(sport)  # its uniforms, products and photos are deleted with it
    db.commit()
    for folder, name in files:
        delete_upload(folder, name)
    return {"success": True, "message": "Sport deleted successfully."}
