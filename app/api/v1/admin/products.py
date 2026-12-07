import re

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import require_permission
from app.api.v1.store import product_list, product_out
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams
from app.core.security import utcnow
from app.models import Category, Color, Product, ProductImage, ProductVariant, Size
from app.schemas import ProductIn, ProductUpdate, VariantIn, VariantUpdate
from app.services import storage

router = APIRouter(prefix="/admin/products", tags=["Admin: Products, variants & stock"],
                   dependencies=[Depends(require_permission("products.manage"))])


def _product(db, pid: int) -> Product:
    p = db.get(Product, pid)
    if not p or p.deleted_at:
        raise AppError(404, "Product not found", "not_found")
    return p


def _commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "SKU or color/size combination already exists", "conflict")


def _variant_sku(db, product: Product, v: VariantIn, index: int) -> str:
    if v.sku:
        return v.sku
    parts = [product.sku]
    if v.color_id:
        c = db.get(Color, v.color_id)
        parts.append(re.sub(r"[^A-Z0-9]", "", c.name.upper())[:6] if c else str(v.color_id))
    if v.size_id:
        s = db.get(Size, v.size_id)
        parts.append(re.sub(r"[^A-Z0-9]", "", s.label.upper()) if s else str(v.size_id))
    return "-".join(parts) if len(parts) > 1 else f"{product.sku}-DEFAULT"


def _check_refs(db, v: VariantIn):
    if v.color_id and not db.get(Color, v.color_id):
        raise AppError(400, "Unknown color", "invalid_color")
    if v.size_id and not db.get(Size, v.size_id):
        raise AppError(400, "Unknown size", "invalid_size")


def _add_variant(db, product: Product, v: VariantIn, is_default: bool = False) -> ProductVariant:
    _check_refs(db, v)
    dup = db.scalar(select(ProductVariant.id).where(
        ProductVariant.product_id == product.id, ProductVariant.deleted_at.is_(None),
        ProductVariant.color_id.is_(v.color_id) if v.color_id is None else ProductVariant.color_id == v.color_id,
        ProductVariant.size_id.is_(v.size_id) if v.size_id is None else ProductVariant.size_id == v.size_id))
    if dup:
        raise AppError(409, "This color/size combination already exists", "conflict")
    pv = ProductVariant(product_id=product.id, color_id=v.color_id, size_id=v.size_id,
                        sku=_variant_sku(db, product, v, 0), price_override=v.price_override,
                        stock=v.stock, is_active=v.is_active, is_default=is_default)
    db.add(pv)
    return pv


@router.get("")
def list_products(params: PageParams = Depends(), category_id: int | None = None, in_stock: bool | None = None,
                  is_visible: bool | None = None, db=Depends(get_db)):
    return product_list(db, params, admin=True, category_id=category_id, in_stock=in_stock, visible=is_visible)


@router.post("", status_code=201)
def create_product(body: ProductIn, db=Depends(get_db)):
    if body.category_id and not db.get(Category, body.category_id):
        raise AppError(400, "Unknown category", "invalid_category")
    p = Product(name=body.name, description=body.description, sku=body.sku, price=body.price,
                category_id=body.category_id, is_visible=body.is_visible)
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "SKU already exists", "conflict")
    if body.variants:
        for v in body.variants:
            _add_variant(db, p, v)
    else:  # default variant for products without options
        _add_variant(db, p, VariantIn(stock=body.stock), is_default=True)
    _commit(db)
    db.refresh(p)
    return product_out(p, admin=True)


@router.get("/{product_id}")
def get_product(product_id: int, db=Depends(get_db)):
    return product_out(_product(db, product_id), admin=True)


@router.put("/{product_id}")
def update_product(product_id: int, body: ProductUpdate, db=Depends(get_db)):
    p = _product(db, product_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("category_id") and not db.get(Category, data["category_id"]):
        raise AppError(400, "Unknown category", "invalid_category")
    for k, v in data.items():
        setattr(p, k, v)
    _commit(db)
    return product_out(p, admin=True)


@router.delete("/{product_id}", status_code=204)
def delete_product(product_id: int, db=Depends(get_db)):
    """Soft delete: past orders keep referencing the product."""
    p = _product(db, product_id)
    now = utcnow()
    p.deleted_at, p.is_visible = now, False
    for v in p.variants:
        v.deleted_at = v.deleted_at or now
    db.commit()


# ---- images ----
@router.post("/{product_id}/main-image")
def set_main_image(product_id: int, file: UploadFile = File(...), db=Depends(get_db)):
    p = _product(db, product_id)
    new_path = storage.save_image(file, "products")
    old = p.main_image_path
    p.main_image_path = new_path
    db.commit()
    storage.delete_file(old)
    return product_out(p, admin=True)


@router.post("/{product_id}/images", status_code=201)
def add_images(product_id: int, files: list[UploadFile] = File(...), db=Depends(get_db)):
    p = _product(db, product_id)
    order = (db.scalar(select(func.max(ProductImage.sort_order)).where(ProductImage.product_id == p.id)) or 0)
    for f in files[:10]:
        order += 1
        db.add(ProductImage(product_id=p.id, file_path=storage.save_image(f, "products"), sort_order=order))
    db.commit()
    db.refresh(p)
    return product_out(p, admin=True)


@router.delete("/{product_id}/images/{image_id}", status_code=204)
def delete_image(product_id: int, image_id: int, db=Depends(get_db)):
    img = db.get(ProductImage, image_id)
    if not img or img.product_id != product_id:
        raise AppError(404, "Image not found", "not_found")
    path = img.file_path
    db.delete(img)
    db.commit()
    storage.delete_file(path)


# ---- variants & stock ----
@router.post("/{product_id}/variants", status_code=201)
def create_variant(product_id: int, body: VariantIn, db=Depends(get_db)):
    p = _product(db, product_id)
    _add_variant(db, p, body)
    _commit(db)
    db.refresh(p)
    return product_out(p, admin=True)


@router.put("/{product_id}/variants/{variant_id}")
def update_variant(product_id: int, variant_id: int, body: VariantUpdate, db=Depends(get_db)):
    p = _product(db, product_id)
    v = db.get(ProductVariant, variant_id)
    if not v or v.product_id != p.id or v.deleted_at:
        raise AppError(404, "Variant not found", "not_found")
    for k, val in body.model_dump(exclude_unset=True).items():
        setattr(v, k, val)
    _commit(db)
    return product_out(p, admin=True)


@router.delete("/{product_id}/variants/{variant_id}", status_code=204)
def delete_variant(product_id: int, variant_id: int, db=Depends(get_db)):
    p = _product(db, product_id)
    v = db.get(ProductVariant, variant_id)
    if not v or v.product_id != p.id or v.deleted_at:
        raise AppError(404, "Variant not found", "not_found")
    v.deleted_at = utcnow()
    v.is_active = False
    db.commit()
