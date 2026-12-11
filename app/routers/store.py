"""Store: categories (with sub categories) and store products (with photos and stock by colour and size).
All managed by the admin (catalog.manage). Everybody who is logged in can read them.
Store products are NOT the products of a sport."""
import secrets
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import (StoreCategory, StoreProduct, StoreProductPhoto, StoreProductStock, StoreSubcategory, User)
from app.security import get_current_user, permissions_of, require_permission
from app.storage import STORE, delete_upload, has_file, read_image, write_upload
from app.store_schemas import (CategoryCreate, CategoryOut, CategoryUpdate, StockItemIn, StoreProductList,
                               StockGroupIn, StockOut, StoreProductOut, SubcategoryCreate, SubcategoryOut, SubcategoryUpdate)

router = APIRouter(prefix="/store", tags=["Store"])
admin_only = Depends(require_permission("catalog.manage"))

MAX_PHOTOS = 20
MAX_STOCK_ROWS = 500
STOCK_EXAMPLE = '[{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}]'
PRICE_HELP = "Price in US dollars (USD), e.g. 49.99. The store shows it with $."
MAIN_PHOTO_HELP = "Main photo: choose ONE image file (PNG, JPG or WEBP). This is the photo shown in the store."
OTHER_PHOTOS_HELP = "Other photos: choose MANY image files (PNG, JPG or WEBP). Optional."
STOCK_FORM_HELP = ("Stock by colour and size, written as a JSON list. Every entry has colors (list), sizes (list) and "
                   "quantity (number); each colour + size gets that quantity. "
                   'Example: [{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}] '
                   "= Red M, Red L, Blue M, Blue L with 10 each. Total stock = the sum.")
CATEGORY_TAKEN = "A category with this name already exists."
SUBCATEGORY_TAKEN = "This category already has a sub category with this name."
SKU_TAKEN = "Another product already uses this SKU."
STOCK_HELP = ('stock_items must be a list like [{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}] '
              '(colors and sizes cannot be empty, quantity is a whole number).')


def is_admin(db: Session, user: User) -> bool:
    return "catalog.manage" in permissions_of(db, user.role)


def commit(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, message)


def find(db: Session, model, item_id: int, label: str):
    item = db.get(model, item_id)
    if not item:
        raise HTTPException(404, f"{label} not found.")
    return item


# ---------- categories ----------

def clean_names(names: list[str] | None) -> list[str]:
    """Sub category names from the request: trimmed, blanks skipped, no repeats."""
    result, seen = [], set()
    for name in names or []:
        name = name.strip()
        if not name:
            continue
        if len(name) > 80:
            raise HTTPException(422, "A sub category name can have at most 80 characters.")
        if name.lower() in seen:
            raise HTTPException(422, f"Sub category '{name}' is repeated.")
        seen.add(name.lower())
        result.append(name)
    return result


def sync_subcategories(db: Session, category: StoreCategory, names: list[str]) -> None:
    """Makes the category have exactly these sub categories, in this order."""
    wanted = clean_names(names)
    keep = {n.lower() for n in wanted}
    existing = {s.name.lower(): s for s in category.subcategories}
    removed = [s for key, s in existing.items() if key not in keep]
    if removed:
        used = set(db.scalars(select(StoreProduct.subcategory_id)
                              .where(StoreProduct.subcategory_id.in_([s.id for s in removed])).distinct()))
        for sub in removed:
            if sub.id in used:
                raise HTTPException(409, f"Sub category '{sub.name}' cannot be removed: store products use it. "
                                         "Move or delete them first.")
            category.subcategories.remove(sub)
    for order, name in enumerate(wanted):
        sub = existing.get(name.lower())
        if sub:
            sub.name, sub.sort_order = name, order
        else:
            category.subcategories.append(StoreSubcategory(name=name, sort_order=order))


def category_out(category: StoreCategory, show_inactive: bool) -> CategoryOut:
    out = CategoryOut.model_validate(category)
    if not show_inactive:
        out.subcategories = [s for s in out.subcategories if s.is_active]
    return out


@router.get("/categories", response_model=list[CategoryOut], summary="All categories with their sub categories")
def list_categories(include_inactive: bool = False, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """All categories, each with its sub categories. Admin can add include_inactive=true."""
    show_inactive = include_inactive and is_admin(db, user)
    query = select(StoreCategory).options(selectinload(StoreCategory.subcategories)) \
        .order_by(StoreCategory.sort_order, StoreCategory.id)
    if not show_inactive:
        query = query.where(StoreCategory.is_active)
    return [category_out(c, show_inactive) for c in db.scalars(query).all()]


@router.get("/categories/{category_id}", response_model=CategoryOut)
def get_category(category_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    category = find(db, StoreCategory, category_id, "Category")
    show_inactive = is_admin(db, user)
    if not category.is_active and not show_inactive:
        raise HTTPException(404, "Category not found.")
    return category_out(category, show_inactive)


@router.post("/categories", response_model=CategoryOut, status_code=201,
             summary="Add a category with its sub categories (ONE call)")
def add_category(data: CategoryCreate, db: Session = Depends(get_db), _: User = admin_only):
    """ONE call adds the category with its sub categories:
    {"category_name": "Sleeves", "subcategories": ["Adult sleeves", "Youth sleeves"]}"""
    names = clean_names(data.subcategories)
    category = StoreCategory(name=data.category_name, is_active=data.is_active, sort_order=data.sort_order)
    category.subcategories = [StoreSubcategory(name=n, sort_order=i) for i, n in enumerate(names)]
    db.add(category)
    commit(db, CATEGORY_TAKEN)
    return category


@router.patch("/categories/{category_id}", response_model=CategoryOut,
              summary="Edit a category and / or its sub categories")
def update_category(category_id: int, data: CategoryUpdate, db: Session = Depends(get_db), _: User = admin_only):
    """ONE call edits the category and / or its sub categories. Send only what changes.
    subcategories = the full list of names the category should have (add new, leave out to remove)."""
    category = find(db, StoreCategory, category_id, "Category")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Please send something to change.")
    for field, value in changes.items():
        if value is None:
            raise HTTPException(422, f"{field.replace('_', ' ').capitalize()} cannot be empty.")
    if "subcategories" in changes:
        sync_subcategories(db, category, changes.pop("subcategories"))
    if "category_name" in changes:
        category.name = changes.pop("category_name")
    for field, value in changes.items():
        setattr(category, field, value)
    commit(db, CATEGORY_TAKEN)
    db.refresh(category)
    return category


@router.delete("/categories/{category_id}")
def delete_category(category_id: int, db: Session = Depends(get_db), _: User = admin_only):
    category = find(db, StoreCategory, category_id, "Category")
    if db.scalar(select(StoreProduct.id).where(StoreProduct.category_id == category_id).limit(1)):
        raise HTTPException(409, "Store products use this category. Move or delete them first, or turn the category off.")
    db.delete(category)  # its sub categories are deleted with it
    db.commit()
    return {"success": True, "message": "Category deleted successfully."}


# ---------- single sub category calls (rename, switch off, add one more) ----------

@router.get("/categories/{category_id}/subcategories", response_model=list[SubcategoryOut])
def list_subcategories(category_id: int, include_inactive: bool = False, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    find(db, StoreCategory, category_id, "Category")
    query = select(StoreSubcategory).where(StoreSubcategory.category_id == category_id) \
        .order_by(StoreSubcategory.sort_order, StoreSubcategory.id)
    if not (include_inactive and is_admin(db, user)):
        query = query.where(StoreSubcategory.is_active)
    return db.scalars(query).all()


@router.post("/categories/{category_id}/subcategories", response_model=SubcategoryOut, status_code=201)
def add_subcategory(category_id: int, data: SubcategoryCreate, db: Session = Depends(get_db), _: User = admin_only):
    category = find(db, StoreCategory, category_id, "Category")
    sub = StoreSubcategory(name=data.subcategory_name, is_active=data.is_active, sort_order=data.sort_order,
                           category_id=category.id)
    db.add(sub)
    commit(db, SUBCATEGORY_TAKEN)
    return sub


@router.patch("/subcategories/{subcategory_id}", response_model=SubcategoryOut)
def update_subcategory(subcategory_id: int, data: SubcategoryUpdate, db: Session = Depends(get_db), _: User = admin_only):
    sub = find(db, StoreSubcategory, subcategory_id, "Sub category")
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Please send something to change.")
    for field, value in changes.items():
        if value is None:
            raise HTTPException(422, f"{field.replace('_', ' ').capitalize()} cannot be empty.")
        setattr(sub, "name" if field == "subcategory_name" else field, value)
    commit(db, SUBCATEGORY_TAKEN)
    db.refresh(sub)
    return sub


@router.delete("/subcategories/{subcategory_id}")
def delete_subcategory(subcategory_id: int, db: Session = Depends(get_db), _: User = admin_only):
    sub = find(db, StoreSubcategory, subcategory_id, "Sub category")
    if db.scalar(select(StoreProduct.id).where(StoreProduct.subcategory_id == subcategory_id).limit(1)):
        raise HTTPException(409, "Store products use this sub category. Move or delete them first, or turn it off.")
    db.delete(sub)
    db.commit()
    return {"success": True, "message": "Sub category deleted successfully."}


# ---------- store products: helpers ----------

def check_category(db: Session, category_id: int, subcategory_id: int | None) -> None:
    """The sub category must belong to the chosen category."""
    find(db, StoreCategory, category_id, "Category")
    if subcategory_id is not None:
        sub = find(db, StoreSubcategory, subcategory_id, "Sub category")
        if sub.category_id != category_id:
            raise HTTPException(422, "This sub category does not belong to the chosen category.")


def read_photos(photos: list[UploadFile] | None) -> list[tuple[bytes, str]]:
    """Checks every image first (size, real file type). Nothing is written yet."""
    return [read_image(f, {"png", "jpg", "webp"}, "PNG, JPG or WEBP") for f in photos or [] if has_file(f)]


def add_photos(product: StoreProduct, images: list[tuple[bytes, str]], main_index: int | None) -> list[str]:
    """Writes the files and adds the photos. main_index = which of the NEW photos becomes the main photo."""
    order = len(product.photos)
    names = []
    for i, (data, extension) in enumerate(images):
        name = write_upload(STORE, data, extension)
        names.append(name)
        product.photos.append(StoreProductPhoto(file_name=name, sort_order=order + i,
                                                is_main=(main_index is not None and i == main_index)))
    return names


def fix_main_photo(product: StoreProduct) -> None:
    """A product with photos always has exactly one main photo."""
    mains = [p for p in product.photos if p.is_main]
    if product.photos and len(mains) != 1:
        keep = mains[0] if mains else product.photos[0]
        for photo in product.photos:
            photo.is_main = photo is keep


def set_main(product: StoreProduct, photo: StoreProductPhoto) -> None:
    for p in product.photos:
        p.is_main = p is photo


def expand_stock(groups: list[StockGroupIn]) -> list[StockItemIn]:
    """Every entry = colours + sizes + quantity; it becomes one stock row for each colour + size combination.
    The same colour + size in two entries is added together."""
    rows: dict[tuple[str, str], StockItemIn] = {}
    for group in groups:
        colors = list(dict.fromkeys(c.strip() for c in group.colors))
        sizes = list(dict.fromkeys(z.strip() for z in group.sizes))
        if not all(colors) or not all(sizes) or any(len(c) > 40 for c in colors) or any(len(z) > 20 for z in sizes):
            raise HTTPException(422, STOCK_HELP)
        for color in colors:
            for size in sizes:
                key = (color.lower(), size.lower())
                if key in rows:
                    rows[key].quantity += group.quantity
                else:
                    rows[key] = StockItemIn(color=color, size=size, quantity=group.quantity)
    if len(rows) > MAX_STOCK_ROWS:
        raise HTTPException(422, f"At most {MAX_STOCK_ROWS} colour and size rows are allowed.")
    return list(rows.values())


def parse_stock(raw: str | None) -> list[StockItemIn] | None:
    """stock_items arrives as a JSON text inside the form (a form cannot hold a list of objects)."""
    if raw is None or not raw.strip():
        return None
    try:
        groups = TypeAdapter(list[StockGroupIn]).validate_json(raw)
    except ValidationError:
        raise HTTPException(422, STOCK_HELP)
    return expand_stock(groups)


def sync_stock(product: StoreProduct, items: list[StockItemIn]) -> None:
    """Makes the product have exactly these colour + size rows (new rows added, missing rows removed)."""
    existing = {(s.color.lower(), s.size.lower()): s for s in product.stock_items}
    wanted = {(i.color.lower(), i.size.lower()) for i in items}
    for key, row in existing.items():
        if key not in wanted:
            product.stock_items.remove(row)
    for item in items:
        row = existing.get((item.color.lower(), item.size.lower()))
        if row:
            row.color, row.size, row.quantity = item.color, item.size, item.quantity
        else:
            product.stock_items.append(StoreProductStock(color=item.color, size=item.size, quantity=item.quantity))


def auto_sku(db: Session, product: StoreProduct) -> str:
    sku = f"GIA-{product.id:05d}"
    while db.scalar(select(StoreProduct.id).where(StoreProduct.sku == sku, StoreProduct.id != product.id)):
        sku = f"GIA-{secrets.token_hex(3).upper()}"
    return sku


def clean_text(value: str | None) -> str | None:
    value = value.strip() if value else None
    return value or None


def clean_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 150:
        raise HTTPException(422, "Product name is required (up to 150 characters).")
    return name


def commit_or_cleanup(db: Session, files: list[str]) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        for name in files:
            delete_upload(STORE, name)
        raise HTTPException(409, SKU_TAKEN)


# ---------- store products ----------

@router.get("/products", response_model=StoreProductList, summary="Store products list (filter, search, pages)")
def list_store_products(category_id: int | None = None, subcategory_id: int | None = None, search: str | None = None,
                        include_inactive: bool = False, limit: int = 50, offset: int = 0,
                        db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The store products list. Filter by category_id, subcategory_id or search (name / SKU).
    limit (1-200) and offset give pages. Admin can add include_inactive=true."""
    limit, offset = min(max(limit, 1), 200), max(offset, 0)
    query = select(StoreProduct)
    if not (include_inactive and is_admin(db, user)):
        query = query.where(StoreProduct.is_active)
    if category_id is not None:
        query = query.where(StoreProduct.category_id == category_id)
    if subcategory_id is not None:
        query = query.where(StoreProduct.subcategory_id == subcategory_id)
    if search and search.strip():
        like = f"%{search.strip()}%"
        query = query.where(or_(StoreProduct.name.like(like), StoreProduct.sku.like(like)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.options(selectinload(StoreProduct.photos), selectinload(StoreProduct.stock_items),
                                     selectinload(StoreProduct.category), selectinload(StoreProduct.subcategory))
                       .order_by(StoreProduct.sort_order, StoreProduct.id).limit(limit).offset(offset)).all()
    return {"total": total, "items": items}


@router.get("/products/{product_id}", response_model=StoreProductOut)
def get_store_product(product_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    product = find(db, StoreProduct, product_id, "Product")
    if not product.is_active and not is_admin(db, user):
        raise HTTPException(404, "Product not found.")
    return product


@router.post("/products", response_model=StoreProductOut, status_code=201,
             summary="Add a store product (details + photos + stock in ONE call)")
def add_store_product(
        name: str = Form(..., description="Product name, e.g. GIA Digital Camo Sleeve"),
        category_id: int = Form(..., ge=1, description="Category id (from GET /store/categories)"),
        subcategory_id: int | None = Form(None, ge=1, description="Optional. A sub category id of the chosen category"),
        price: Decimal = Form(..., ge=0, max_digits=10, decimal_places=2, description=PRICE_HELP),
        description: str | None = Form(None, description="Material, fit, care instructions ..."),
        is_active: bool = Form(True, description="Live on store. false = hidden from the store"),
        sort_order: int = Form(0, ge=0, le=999, description="Position in the list (small number first)"),
        main_photo: UploadFile | None = File(None, description=MAIN_PHOTO_HELP),
        other_photos: list[UploadFile] = File(default=[], description=OTHER_PHOTOS_HELP),
        stock_items: str | None = Form(None, description=STOCK_FORM_HELP, examples=[STOCK_EXAMPLE]),
        db: Session = Depends(get_db), _: User = admin_only):
    """ONE call adds the whole product (form-data):
    name, category_id, subcategory_id, price (US dollars), description, is_active (Live on store),
    main_photo (one file) + other_photos (many files),
    stock_items (JSON text, a list): [{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}, ...]
    = every colour + size gets that quantity; total stock is the sum.
    The SKU is made by the code (GIA-00012)."""
    name = clean_name(name)
    check_category(db, category_id, subcategory_id)
    stock = parse_stock(stock_items)
    main_image, other_images = read_photos([main_photo]), read_photos(other_photos)
    images = main_image + other_images  # the main photo is always first
    if len(images) > MAX_PHOTOS:
        raise HTTPException(409, f"A product can have at most {MAX_PHOTOS} photos.")
    product = StoreProduct(name=name, category_id=category_id, subcategory_id=subcategory_id,
                           description=clean_text(description), price=price,
                           is_active=is_active, sort_order=sort_order)
    db.add(product)
    db.flush()  # gets the id
    product.sku = auto_sku(db, product)
    files = add_photos(product, images, 0)  # no main_photo sent: the first other photo is the main one
    if stock:
        sync_stock(product, stock)
    commit_or_cleanup(db, files)
    db.refresh(product)
    return product


@router.patch("/products/{product_id}", response_model=StoreProductOut,
              summary="Edit a store product (send only what changes)")
def update_store_product(
        product_id: int,
        name: str | None = Form(None, description="New product name"),
        category_id: int | None = Form(None, ge=1, description="Move to another category (clears the old sub category)"),
        subcategory_id: int | None = Form(None, ge=1, description="A sub category id of the (new) category"),
        remove_subcategory: bool = Form(False, description="true = product has no sub category"),
        description: str | None = Form(None, description="New description"),
        price: Decimal | None = Form(None, ge=0, max_digits=10, decimal_places=2, description=PRICE_HELP),
        is_active: bool | None = Form(None, description="Live on store: true / false"),
        sort_order: int | None = Form(None, ge=0, le=999, description="Position in the list"),
        main_photo: UploadFile | None = File(None, description="NEW main photo: ONE image file. It replaces the current main photo."),
        other_photos: list[UploadFile] = File(default=[], description="More photos: choose MANY image files. They are ADDED to the existing ones."),
        main_photo_id: int | None = Form(None, description="Make an EXISTING photo the main one (photo id from the product). Do not send together with main_photo."),
        stock_items: str | None = Form(None, description=STOCK_FORM_HELP + " On edit this is the FULL stock: rows that are not in the list are removed, [] clears the stock. (Easier in Swagger: PUT /store/products/{id}/stock.)", examples=[STOCK_EXAMPLE]),
        db: Session = Depends(get_db), _: User = admin_only):
    """ONE call edits the product (form-data). Send only what changes.
    - main_photo (one file) REPLACES the current main photo. other_photos (many files) are ADDED.
    - main_photo_id makes one of the existing photos the main one (the old main stays as a normal photo).
      (Delete a photo: DELETE /store/products/{id}/photos/{photo_id}.)
    - stock_items (JSON text, same list as in create) is the FULL stock: new rows added, changed rows updated,
      rows that are not in the list removed. [] clears the stock.
    - changing the category clears the old sub category unless you send a subcategory_id of the new category."""
    product = find(db, StoreProduct, product_id, "Product")
    stock = parse_stock(stock_items)
    main_image, other_images = read_photos([main_photo]), read_photos(other_photos)
    images = main_image + other_images
    sent = [name, category_id, subcategory_id, description, price, is_active, sort_order, stock, main_photo_id]
    if all(v is None for v in sent) and not images and not remove_subcategory:
        raise HTTPException(422, "Please send something to change.")
    if main_photo_id is not None and main_image:
        raise HTTPException(422, "Send main_photo (a new file) or main_photo_id (an existing photo), not both.")
    old_main = product.main_photo if main_image else None
    if len(product.photos) - (1 if old_main else 0) + len(images) > MAX_PHOTOS:
        raise HTTPException(409, f"A product can have at most {MAX_PHOTOS} photos.")
    chosen = None
    if main_photo_id is not None:
        chosen = next((p for p in product.photos if p.id == main_photo_id), None)
        if not chosen:
            raise HTTPException(404, "Photo not found.")

    new_category = category_id if category_id is not None else product.category_id
    if remove_subcategory:
        new_sub = None
    elif subcategory_id is not None:
        new_sub = subcategory_id
    else:
        new_sub = product.subcategory_id
        if category_id is not None and category_id != product.category_id:
            new_sub = None  # the old sub category belongs to the old category
    check_category(db, new_category, new_sub)
    product.category_id, product.subcategory_id = new_category, new_sub
    if name is not None:
        product.name = clean_name(name)
    if description is not None:
        product.description = clean_text(description)
    if price is not None:
        product.price = price
    if is_active is not None:
        product.is_active = is_active
    if sort_order is not None:
        product.sort_order = sort_order

    old_file = None
    if old_main:
        product.photos.remove(old_main)  # replaced by the new main photo
        old_file = old_main.file_name
    files = add_photos(product, images, 0 if main_image else None)
    if chosen:
        set_main(product, chosen)
    fix_main_photo(product)  # a product with photos always has one main photo
    if stock is not None:
        sync_stock(product, stock)
    commit_or_cleanup(db, files)
    delete_upload(STORE, old_file)
    db.refresh(product)
    return product


@router.get("/products/{product_id}/stock", response_model=StockOut, summary="Stock of a product (every colour + size)")
def get_stock(product_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    product = find(db, StoreProduct, product_id, "Product")
    if not product.is_active and not is_admin(db, user):
        raise HTTPException(404, "Product not found.")
    return product


@router.put("/products/{product_id}/stock", response_model=StockOut,
            summary="Set the stock of a product (colours + sizes + quantity)")
def set_stock(product_id: int, groups: list[StockGroupIn], db: Session = Depends(get_db), _: User = admin_only):
    """Send the FULL stock as a JSON list. Every entry has `colors`, `sizes` and `quantity`;
    each colour + size combination gets that quantity:

    `[{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}]` saves Red M, Red L, Blue M, Blue L = 10 each.

    Rows that are not in the list are removed. `[]` clears the stock. The same colour + size twice is added together."""
    product = find(db, StoreProduct, product_id, "Product")
    sync_stock(product, expand_stock(groups))
    db.commit()
    db.refresh(product)
    return product


@router.delete("/products/{product_id}")
def delete_store_product(product_id: int, db: Session = Depends(get_db), _: User = admin_only):
    product = find(db, StoreProduct, product_id, "Product")
    files = [p.file_name for p in product.photos]
    db.delete(product)
    db.commit()
    for name in files:
        delete_upload(STORE, name)
    return {"success": True, "message": "Product deleted successfully."}


@router.delete("/products/{product_id}/photos/{photo_id}", summary="Delete one photo of a product")
def delete_store_photo(product_id: int, photo_id: int, db: Session = Depends(get_db), _: User = admin_only):
    """Deletes one photo. If it was the main photo, the next photo becomes the main one."""
    product = find(db, StoreProduct, product_id, "Product")
    photo = next((p for p in product.photos if p.id == photo_id), None)
    if not photo:
        raise HTTPException(404, "Photo not found.")
    name = photo.file_name
    product.photos.remove(photo)
    fix_main_photo(product)
    db.commit()
    delete_upload(STORE, name)
    return {"success": True, "message": "Photo deleted successfully."}
