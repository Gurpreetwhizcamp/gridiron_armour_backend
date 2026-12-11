"""Uniforms of a sport (table: sport_uniforms). Managed by the admin (catalog.manage), readable by every login.

A uniform = uniform_name + uniform_type_id (see /uniform-types) + sport.
- type is a Pack (is_pack = true): the uniform has an optional main photo (uniform_pack_main_photo) and MANY products
  (t-shirt, pant, bag ...). Each product = uniform_product_name + uniform_product_type_id (see /uniform-product-types)
  and optional front / back photos.
- any other type (Baseball Jersey, Pants, Socks ...): no main photo. The uniform has ONE product (made by the API, named
  like the uniform) with up to 4 photos: home_front, home_back, away_front, away_back.
All photos are optional and can be added later.
"""
import re
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import WithJsonSchema
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import (Sport, SportUniform, SportUniformItem, SportUniformItemPhoto, UniformProductType, UniformType,
                        User)
from app.security import get_current_user, permissions_of, require_permission
from app.storage import PRODUCTS, delete_upload, has_file, read_image, write_upload
from app.team_schemas import SportUniformOut, UniformItemOut

router = APIRouter(tags=["Sport uniforms"])

# Swagger / some clients send an empty text value for a photo box that was not filled.
# It must count as "no photo", so every optional photo accepts a file or that empty value.
# WithJsonSchema tells Swagger the box is a FILE (shows the "Choose File" button, and "Add item" for the lists),
# otherwise the "file or text" type is drawn as a plain text box and no photo can be picked.
PhotoField = Annotated[UploadFile | str | None, WithJsonSchema({"type": "string", "format": "binary"})]

NAME_TAKEN = "This sport already has a uniform with this name."
MAX_ITEMS_PER_PACK = 30

# photo slot -> (variant, view) as saved in sport_uniform_item_photos
SLOTS = {
    "front": ("default", "front"), "back": ("default", "back"),
    "home_front": ("home", "front"), "home_back": ("home", "back"),
    "away_front": ("away", "front"), "away_back": ("away", "back"),
}
PACK_SLOTS = ("front", "back")
SINGLE_SLOTS = ("home_front", "home_back", "away_front", "away_back")


# ---------- helpers ----------

def uniform_query():
    return select(SportUniform).options(selectinload(SportUniform.items).selectinload(SportUniformItem.photos))


def get_sport(db: Session, sport_id: int) -> Sport:
    sport = db.get(Sport, sport_id)
    if not sport:
        raise HTTPException(404, "Sport not found.")
    return sport


def get_uniform(db: Session, uniform_id: int) -> SportUniform:
    uniform = db.scalar(uniform_query().where(SportUniform.id == uniform_id))
    if not uniform:
        raise HTTPException(404, "Uniform not found.")
    return uniform


def get_item(db: Session, item_id: int) -> SportUniformItem:
    item = db.get(SportUniformItem, item_id)
    if not item:
        raise HTTPException(404, "Uniform product not found.")
    return item


def get_type(db: Session, type_id: int) -> UniformType:
    uniform_type = db.get(UniformType, type_id)
    if not uniform_type:
        raise HTTPException(404, "Uniform type not found.")
    return uniform_type


def get_product_type(db: Session, type_id: int) -> UniformProductType:
    """The product type a product points to. It must exist and must be turned on."""
    if type_id < 1:
        raise HTTPException(422, "Please choose a uniform_product_type_id (a real id from GET /uniform-product-types).")
    product_type = db.get(UniformProductType, type_id)
    if not product_type:
        raise HTTPException(404, f"Uniform product type {type_id} not found.")
    if not product_type.is_active:
        raise HTTPException(422, f"Uniform product type '{product_type.name}' is turned off.")
    return product_type


def clean_text(value: str, label: str, limit: int) -> str:
    value = value.strip()
    if not value or len(value) > limit:
        raise HTTPException(422, f"{label} is required (up to {limit} characters).")
    return value


def allowed_slots(uniform: SportUniform) -> tuple[str, ...]:
    return PACK_SLOTS if uniform.is_pack else SINGLE_SLOTS


def read_slots(uniform: SportUniform, files: dict[str, UploadFile | None]) -> dict[str, tuple[bytes, str]]:
    """Checks every sent photo (type, size, and that it fits this kind of uniform). Nothing is saved yet."""
    images = {}
    for slot, file in files.items():
        if not has_file(file):
            continue
        if slot not in allowed_slots(uniform):
            kind = "a pack" if uniform.is_pack else "not a pack"
            raise HTTPException(422, f"The photo '{slot}' is not used when the uniform is {kind}. "
                                     f"Use: {', '.join(allowed_slots(uniform))}.")
        images[slot] = read_image(file, {"png", "jpg", "webp"}, "PNG, JPG or WEBP")
    return images


def save_slots(db: Session, item: SportUniformItem, images: dict[str, tuple[bytes, str]]) -> tuple[list[str], list[str]]:
    """Writes the files. A photo that already exists in a slot is replaced.
    Returns (new files, old files): remove the new ones if the commit fails, the old ones after it works."""
    new_files, old_files = [], []
    for slot, (data, extension) in images.items():
        variant, view = SLOTS[slot]
        name = write_upload(PRODUCTS, data, extension)
        new_files.append(name)
        photo = item.photo(variant, view)
        if photo:
            old_files.append(photo.file_name)
            photo.file_name = name
        else:
            db.add(SportUniformItemPhoto(sport_uniform_item_id=item.id, variant=variant, view=view, file_name=name))
    return new_files, old_files


def commit_or_cleanup(db: Session, new_files: list[str], conflict: str = NAME_TAKEN) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        for name in new_files:
            delete_upload(PRODUCTS, name)
        raise HTTPException(409, conflict)


def create_item(db: Session, uniform: SportUniform, product_name: str, product_type: UniformProductType | None,
                sort_order: int, images: dict[str, tuple[bytes, str]]) -> tuple[SportUniformItem, list[str]]:
    item = SportUniformItem(sport_uniform_id=uniform.id, product_name=clean_text(product_name, "uniform_product_name", 100),
                            uniform_product_type_id=product_type.id if product_type else None, sort_order=sort_order)
    item.uniform_product_type = product_type
    db.add(item)
    db.flush()
    db.refresh(item)
    new_files, _ = save_slots(db, item, images)
    return item, new_files


# ---------- read ----------

@router.get("/sports/{sport_id}/uniforms", response_model=list[SportUniformOut])
def list_uniforms(sport_id: int, include_inactive: bool = False, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    """Uniforms of a sport, each with its type and products. Admin can add include_inactive=true."""
    query = uniform_query().where(SportUniform.sport_id == get_sport(db, sport_id).id) \
        .order_by(SportUniform.sort_order, SportUniform.id)
    if not (include_inactive and "catalog.manage" in permissions_of(db, user.role)):
        query = query.where(SportUniform.is_active)
    return db.scalars(query).all()


@router.get("/uniforms/{uniform_id}", response_model=SportUniformOut)
def read_uniform(uniform_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    uniform = get_uniform(db, uniform_id)
    if not uniform.is_active and "catalog.manage" not in permissions_of(db, user.role):
        raise HTTPException(404, "Uniform not found.")
    return uniform


# ---------- uniform ----------

PACK_PHOTO_KEY = re.compile(r"^(front|back)_(\d+)$")


async def pack_product_photos(request: Request) -> dict[str, UploadFile]:
    """Optional per-product photos of a pack: front_0, back_0, front_1 ... (number = place of the product, from 0).
    Empty boxes are ignored."""
    form = await request.form()
    return {key: value for key, value in form.multi_items() if PACK_PHOTO_KEY.match(key) and has_file(value)}


def parse_type_ids(values: list[str] | None) -> list[int]:
    """uniform_product_type_id as a list of numbers. Swagger sends the list items joined by commas ("2,2"), a frontend
    sends one field per item: both work. Empty values are ignored."""
    ids = []
    for value in values or []:
        for part in value.split(","):
            if part.strip():
                if not part.strip().isdigit():
                    raise HTTPException(422, f"uniform_product_type_id must be numbers (got '{part.strip()}').")
                ids.append(int(part))
    return ids


def photo_boxes(files: list[PhotoField] | None) -> list[UploadFile | None]:
    """The photo boxes of a list, one per product, IN ORDER. An empty box (a product without that photo) stays in its
    place as None, so photo 2 always belongs to product 2. A list where every box is empty counts as 'not sent'."""
    boxes = [f if has_file(f) else None for f in (files or [])]
    return boxes if any(boxes) else []


@router.post("/sports/{sport_id}/uniforms", response_model=SportUniformOut, status_code=201)
def add_uniform(sport_id: int, uniform_name: str = Form(...), uniform_type_id: int = Form(..., ge=1),
                is_active: bool = Form(True), sort_order: int = Form(0, ge=0, le=999),
                uniform_pack_main_photo: PhotoField = File(None),
                uniform_product_name: list[str] | None = Form(None),
                uniform_product_type_id: list[str] | None = Form(None),
                front: list[PhotoField] | None = File(None), back: list[PhotoField] | None = File(None),
                home_front: PhotoField = File(None), home_back: PhotoField = File(None),
                away_front: PhotoField = File(None), away_back: PhotoField = File(None),
                pack_photos: dict[str, UploadFile] = Depends(pack_product_photos),
                db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """ONE call creates the uniform with all its products (form-data). All photos are optional.
    Always: `uniform_name`, `uniform_type_id`, optional `is_active`, `sort_order`.

    **uniform_type_id is a Pack** (many products). In Swagger click "Add item" on each list:
    - `uniform_pack_main_photo`: main photo of the pack (optional).
    - `uniform_product_name` and `uniform_product_type_id`: one item per product (1 to 30), same order and same count.
    - `front` and `back`: the front and back photo of EACH product, same order as the products (item 1 = product 1 ...).
      A product without a photo yet: leave its box empty, the other products keep their photos.
      Instead of the lists a frontend can send the files `front_0`, `back_0`, `front_1` ... (number = place of the product, from 0).
    - `home_front`, `home_back`, `away_front`, `away_back` are not allowed.

    **any other uniform type** (Baseball Jersey, Pants, Socks ...): no main photo, no product fields needed.
    Send the photos you have: `home_front`, `home_back`, `away_front`, `away_back`.
    `uniform_pack_main_photo`, `front` and `back` are not allowed. If you send one `uniform_product_name`
    / `uniform_product_type_id` they are saved on the product, else the product gets the name of the uniform.

    Nothing is saved if any check fails.
    """
    sport = get_sport(db, sport_id)
    uniform_type = get_type(db, uniform_type_id)
    if not uniform_type.is_active:
        raise HTTPException(422, "This uniform type is turned off.")
    name = clean_text(uniform_name, "uniform_name", 100)
    uniform = SportUniform(sport_id=sport.id, uniform_type_id=uniform_type.id, uniform_name=name,
                           is_active=is_active, sort_order=sort_order)
    uniform.uniform_type = uniform_type

    main = uniform_pack_main_photo if has_file(uniform_pack_main_photo) else None
    type_ids = parse_type_ids(uniform_product_type_id)
    names = [n for n in (uniform_product_name or []) if n is not None]
    if len(names) == 1 and len(type_ids) > 1 and "," in names[0]:  # Swagger joins list items: "Shirt,Pant"
        names = [n.strip() for n in names[0].split(",")]
    fronts, backs = photo_boxes(front), photo_boxes(back)
    home_away = {slot: file for slot, file in {"home_front": home_front, "home_back": home_back,
                                               "away_front": away_front, "away_back": away_back}.items() if has_file(file)}
    # prepared: [(product name, product type or None, {slot: file})]
    prepared = []
    if uniform_type.is_pack:
        if home_away:
            raise HTTPException(422, f"The photos {', '.join(home_away)} are not used for a Pack. Use: front, back.")
        if not names:
            raise HTTPException(422, "A Pack needs at least one product (uniform_product_name + uniform_product_type_id).")
        if len(names) > MAX_ITEMS_PER_PACK:
            raise HTTPException(422, f"A pack can have at most {MAX_ITEMS_PER_PACK} products.")
        if len(names) != len(type_ids):
            raise HTTPException(422, "Send one uniform_product_type_id for every uniform_product_name, in the same order "
                                     f"(got {len(names)} names and {len(type_ids)} type ids).")
        names = [clean_text(n, f"Product {i} uniform_product_name", 100) for i, n in enumerate(names, start=1)]
        for column, boxes in (("front", fronts), ("back", backs)):
            if boxes and len(boxes) != len(names):
                raise HTTPException(422, f"Send one {column} box for every product ({len(names)} products, got {len(boxes)}): "
                                         f"leave the box empty for a product that has no {column} photo yet.")
        for key in pack_photos:
            if int(PACK_PHOTO_KEY.match(key).group(2)) >= len(names):
                raise HTTPException(422, f"The photo {key} has no product: there are {len(names)} product(s), numbered from 0.")
        product_types = {type_id: get_product_type(db, type_id) for type_id in dict.fromkeys(type_ids)}
        for number, (product_name, type_id) in enumerate(zip(names, type_ids)):
            files = {}
            for slot, boxes in (("front", fronts), ("back", backs)):
                listed = boxes[number] if boxes else None          # front / back list, same place as the product
                keyed = pack_photos.get(f"{slot}_{number}")        # or the file front_0, back_0 ...
                if listed and keyed:
                    raise HTTPException(422, f"Product {number + 1} has its {slot} photo twice (list and {slot}_{number}). Send it once.")
                if listed or keyed:
                    files[slot] = listed or keyed
            prepared.append((product_name, product_types[type_id], files))
    else:
        if main:
            raise HTTPException(422, "uniform_pack_main_photo is only for a Pack. Other types have no main photo.")
        if fronts or backs or pack_photos:
            raise HTTPException(422, "front / back photos are only for a Pack. Use: home_front, home_back, away_front, away_back.")
        # Swagger fills an unused list with 0 / empty text: that means "not sent" here
        names = [n for n in names if n.strip()]
        type_ids = [t for t in type_ids if t > 0]
        if len(names) > 1 or len(type_ids) > 1:
            raise HTTPException(422, "This uniform type has only ONE product.")
        product_type = get_product_type(db, type_ids[0]) if type_ids else None
        product_name = clean_text(names[0], "uniform_product_name", 100) if names else name
        prepared.append((product_name, product_type, home_away))

    main_image = read_image(main, {"png", "jpg", "webp"}, "PNG, JPG or WEBP") if main else None
    checked = [(product_name, product_type, read_slots(uniform, files)) for product_name, product_type, files in prepared]

    written: list[str] = []
    try:
        db.add(uniform)
        db.flush()  # gets the id and catches a duplicate name before any file is written
        if main_image:
            uniform.uniform_pack_main_photo = write_upload(PRODUCTS, *main_image)
            written.append(uniform.uniform_pack_main_photo)
        for order, (product_name, product_type, images) in enumerate(checked):
            _, files = create_item(db, uniform, product_name, product_type, order, images)
            written.extend(files)
        db.commit()
    except IntegrityError:
        db.rollback()
        for file_name in written:
            delete_upload(PRODUCTS, file_name)
        raise HTTPException(409, NAME_TAKEN)
    except Exception:
        db.rollback()
        for file_name in written:
            delete_upload(PRODUCTS, file_name)
        raise
    return get_uniform(db, uniform.id)


@router.patch("/uniforms/{uniform_id}", response_model=SportUniformOut)
def update_uniform(uniform_id: int, uniform_name: str | None = Form(None), uniform_type_id: int | None = Form(None, ge=1),
                   sport_id: int | None = Form(None, ge=1), is_active: bool | None = Form(None),
                   sort_order: int | None = Form(None, ge=0, le=999),
                   uniform_pack_main_photo: PhotoField = File(None), remove_pack_main_photo: bool = Form(False),
                   db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """Edits the uniform (form-data). Send only what changes.
    The type can be changed to another type of the same kind (pack to pack, or not pack to not pack)
    while the uniform has products. Products are edited with /uniform-items/{id}.
    `uniform_pack_main_photo` replaces the main photo (Pack only), `remove_pack_main_photo=true` deletes it.
    A Pack that becomes not-pack loses its main photo."""
    uniform = get_uniform(db, uniform_id)
    new_main = has_file(uniform_pack_main_photo)
    if (uniform_name is None and uniform_type_id is None and sport_id is None and is_active is None
            and sort_order is None and not new_main and not remove_pack_main_photo):
        raise HTTPException(422, "Please send something to change.")
    if new_main and remove_pack_main_photo:
        raise HTTPException(422, "Send a new uniform_pack_main_photo or remove_pack_main_photo, not both.")
    if uniform_name is not None:
        uniform.uniform_name = clean_text(uniform_name, "uniform_name", 100)
    if uniform_type_id is not None and uniform_type_id != uniform.uniform_type_id:
        new_type = get_type(db, uniform_type_id)
        if uniform.items and new_type.is_pack != uniform.is_pack:
            raise HTTPException(409, "This uniform already has products, so it cannot change between pack and not pack. "
                                     "Delete its products first.")
        uniform.uniform_type = new_type
        uniform.uniform_type_id = new_type.id
    if sport_id is not None:
        uniform.sport_id = get_sport(db, sport_id).id
    if is_active is not None:
        uniform.is_active = is_active
    if sort_order is not None:
        uniform.sort_order = sort_order

    if new_main and not uniform.is_pack:
        raise HTTPException(422, "uniform_pack_main_photo is only for a Pack.")
    image = read_image(uniform_pack_main_photo, {"png", "jpg", "webp"}, "PNG, JPG or WEBP") if new_main else None
    old_main, new_file = None, None
    if not uniform.is_pack and uniform.uniform_pack_main_photo:  # no longer a pack: the main photo goes
        old_main, uniform.uniform_pack_main_photo = uniform.uniform_pack_main_photo, None
    if remove_pack_main_photo and uniform.uniform_pack_main_photo:
        old_main, uniform.uniform_pack_main_photo = uniform.uniform_pack_main_photo, None
    if image:
        old_main, new_file = uniform.uniform_pack_main_photo, write_upload(PRODUCTS, *image)
        uniform.uniform_pack_main_photo = new_file
    commit_or_cleanup(db, [new_file] if new_file else [])
    delete_upload(PRODUCTS, old_main)
    return get_uniform(db, uniform_id)


@router.delete("/uniforms/{uniform_id}")
def delete_uniform(uniform_id: int, db: Session = Depends(get_db),
                   _: User = Depends(require_permission("catalog.manage"))):
    uniform = get_uniform(db, uniform_id)
    files = [uniform.uniform_pack_main_photo] + [photo.file_name for item in uniform.items for photo in item.photos]
    db.delete(uniform)
    db.commit()
    for name in files:
        delete_upload(PRODUCTS, name)
    return {"success": True, "message": "Uniform deleted successfully."}


# ---------- products (items) of a uniform ----------

@router.post("/uniforms/{uniform_id}/items", response_model=UniformItemOut, status_code=201)
def add_item(uniform_id: int, uniform_product_name: str = Form(...), uniform_product_type_id: int | None = Form(None, ge=1),
             sort_order: int = Form(0, ge=0, le=999),
             front: PhotoField = File(None), back: PhotoField = File(None),
             home_front: PhotoField = File(None), home_back: PhotoField = File(None),
             away_front: PhotoField = File(None), away_back: PhotoField = File(None),
             db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """Adds a product to the uniform (form-data): `uniform_product_name`, `uniform_product_type_id` and the photos.
    Pack: `uniform_product_type_id` is required, photos `front` and `back` are optional; add as many products as the kit
    has (t-shirt, pant, bag ...), max 30.
    Any other type: photos `home_front`, `home_back`, `away_front`, `away_back` (optional); only ONE product is allowed."""
    uniform = get_uniform(db, uniform_id)
    if uniform.is_pack:
        if len(uniform.items) >= MAX_ITEMS_PER_PACK:
            raise HTTPException(409, f"A pack can have at most {MAX_ITEMS_PER_PACK} products.")
    elif uniform.items:
        raise HTTPException(409, "This uniform is not a pack, so it has only one product. Edit it with PATCH /uniform-items/{id}.")
    clean_text(uniform_product_name, "uniform_product_name", 100)
    if uniform_product_type_id is None and uniform.is_pack:
        raise HTTPException(422, "uniform_product_type_id is required for a Pack product.")
    product_type = get_product_type(db, uniform_product_type_id) if uniform_product_type_id is not None else None
    images = read_slots(uniform, {"front": front, "back": back, "home_front": home_front, "home_back": home_back,
                                  "away_front": away_front, "away_back": away_back})
    item, files = create_item(db, uniform, uniform_product_name, product_type, sort_order, images)
    commit_or_cleanup(db, files)
    db.refresh(item)
    return item


@router.patch("/uniform-items/{item_id}", response_model=UniformItemOut)
def update_item(item_id: int, uniform_product_name: str | None = Form(None),
                uniform_product_type_id: int | None = Form(None, ge=1),
                sort_order: int | None = Form(None, ge=0, le=999),
                front: PhotoField = File(None), back: PhotoField = File(None),
                home_front: PhotoField = File(None), home_back: PhotoField = File(None),
                away_front: PhotoField = File(None), away_back: PhotoField = File(None),
                db: Session = Depends(get_db), _: User = Depends(require_permission("catalog.manage"))):
    """Edits a product (form-data). Send only what changes. A photo you send REPLACES the photo in that place."""
    item = get_item(db, item_id)
    uniform = get_uniform(db, item.sport_uniform_id)
    images = read_slots(uniform, {"front": front, "back": back, "home_front": home_front, "home_back": home_back,
                                  "away_front": away_front, "away_back": away_back})
    if uniform_product_name is None and uniform_product_type_id is None and sort_order is None and not images:
        raise HTTPException(422, "Please send something to change.")
    if uniform_product_name is not None:
        item.product_name = clean_text(uniform_product_name, "uniform_product_name", 100)
    if uniform_product_type_id is not None:
        product_type = get_product_type(db, uniform_product_type_id)
        item.uniform_product_type_id = product_type.id
        item.uniform_product_type = product_type
    if sort_order is not None:
        item.sort_order = sort_order
    new_files, old_files = save_slots(db, item, images)
    commit_or_cleanup(db, new_files)
    for name in old_files:
        delete_upload(PRODUCTS, name)
    db.refresh(item)
    return item


@router.delete("/uniform-items/{item_id}")
def delete_item(item_id: int, db: Session = Depends(get_db),
                _: User = Depends(require_permission("catalog.manage"))):
    item = get_item(db, item_id)
    files = [photo.file_name for photo in item.photos]
    db.delete(item)
    db.commit()
    for name in files:
        delete_upload(PRODUCTS, name)
    return {"success": True, "message": "Uniform product deleted successfully."}


@router.delete("/uniform-items/{item_id}/photos/{slot}")
def delete_photo(item_id: int, slot: str, db: Session = Depends(get_db),
                 _: User = Depends(require_permission("catalog.manage"))):
    """Removes one photo. slot: front, back, home_front, home_back, away_front or away_back."""
    if slot not in SLOTS:
        raise HTTPException(422, f"slot must be one of: {', '.join(SLOTS)}.")
    item = get_item(db, item_id)
    photo = item.photo(*SLOTS[slot])
    if not photo:
        raise HTTPException(404, "Photo not found.")
    name = photo.file_name
    db.delete(photo)
    db.commit()
    delete_upload(PRODUCTS, name)
    return {"success": True, "message": "Photo deleted successfully."}
