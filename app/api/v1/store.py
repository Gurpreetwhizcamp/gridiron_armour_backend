from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.models import Category, Product, User
from app.services.storage import media_url

router = APIRouter(prefix="/store", tags=["Store (coach)"], dependencies=[Depends(get_current_user)])


def category_tree(db, only_active: bool = True) -> list[dict]:
    stmt = select(Category).order_by(Category.sort_order, Category.name)
    if only_active:
        stmt = stmt.where(Category.is_active.is_(True))
    rows = db.scalars(stmt).all()
    nodes = {c.id: {"id": c.id, "name": c.name, "slug": c.slug, "parent_id": c.parent_id,
                    "is_active": c.is_active, "children": []} for c in rows}
    roots = []
    for n in nodes.values():
        parent = nodes.get(n["parent_id"])
        (parent["children"] if parent else roots).append(n)
    return roots


def descendant_ids(db, category_id: int) -> list[int]:
    pairs = db.execute(select(Category.id, Category.parent_id)).all()
    ids, frontier = {category_id}, [category_id]
    while frontier:
        cur = frontier.pop()
        for cid, pid in pairs:
            if pid == cur and cid not in ids:
                ids.add(cid)
                frontier.append(cid)
    return list(ids)


def variant_out(v) -> dict:
    return {"id": v.id, "sku": v.sku, "color": {"id": v.color.id, "name": v.color.name, "hex_code": v.color.hex_code}
            if v.color else None, "size": {"id": v.size.id, "label": v.size.label} if v.size else None,
            "price_override": v.price_override, "stock": v.stock, "is_default": v.is_default,
            "is_active": v.is_active, "in_stock": v.stock > 0}


def product_out(p: Product, admin: bool = False) -> dict:
    variants = [v for v in p.variants if not v.deleted_at and (admin or v.is_active)]
    out = {"id": p.id, "name": p.name, "description": p.description, "sku": p.sku, "price": p.price,
           "category_id": p.category_id, "is_visible": p.is_visible, "main_image": media_url(p.main_image_path),
           "images": [{"id": i.id, "url": media_url(i.file_path)} for i in p.images],
           "variants": [variant_out(v) for v in variants],
           "in_stock": any(v.stock > 0 and v.is_active for v in variants), "created_at": p.created_at}
    return out


def product_list(db, params: PageParams, *, admin: bool, category_id=None, in_stock=None, visible=None):
    stmt = select(Product).where(Product.deleted_at.is_(None))
    if not admin:
        stmt = stmt.where(Product.is_visible.is_(True))
    elif visible is not None:
        stmt = stmt.where(Product.is_visible.is_(visible))
    if category_id:
        stmt = stmt.where(Product.category_id.in_(descendant_ids(db, category_id)))
    if in_stock is not None:
        from sqlalchemy import exists
        from app.models import ProductVariant
        ex = exists().where(ProductVariant.product_id == Product.id, ProductVariant.stock > 0,
                            ProductVariant.is_active.is_(True), ProductVariant.deleted_at.is_(None))
        stmt = stmt.where(ex if in_stock else ~ex)
    return paginate(db, stmt, params, id_col=Product.id,
                    sort_map={"created_at": Product.created_at, "name": Product.name, "price": Product.price},
                    search_cols=[Product.name, Product.sku, Product.description],
                    serializer=lambda p: product_out(p, admin))


@router.get("/categories")
def categories(db=Depends(get_db)):
    return {"items": category_tree(db, only_active=True)}


@router.get("/products")
def products(params: PageParams = Depends(), category_id: int | None = None, in_stock: bool | None = None,
             db=Depends(get_db)):
    return product_list(db, params, admin=False, category_id=category_id, in_stock=in_stock)


@router.get("/products/{product_id}")
def product_detail(product_id: int, db=Depends(get_db)):
    p = db.get(Product, product_id)
    if not p or p.deleted_at or not p.is_visible:
        raise AppError(404, "Product not found", "not_found")
    return product_out(p)
