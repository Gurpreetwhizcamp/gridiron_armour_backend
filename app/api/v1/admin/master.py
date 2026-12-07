import re

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import require_permission
from app.api.v1.admin.crud import build_crud_router
from app.api.v1.store import category_tree
from app.core.database import get_db
from app.core.errors import AppError
from app.models import Category, Color, Font, Size, Sport, SportType
from app.schemas import (CategoryIn, CategoryOut, CategoryUpdate, ColorIn, ColorOut, ColorUpdate, FontIn,
                         FontOut, FontUpdate, SizeIn, SizeOut, SizeUpdate, SportIn, SportOut, SportTypeIn,
                         SportTypeOut, SportTypeUpdate, SportUpdate)

routers = [
    build_crud_router(prefix="/admin/sports", tag="Admin: Sports", model=Sport, create_schema=SportIn,
                      update_schema=SportUpdate, out_schema=SportOut, permission="sports.manage",
                      search_cols=[Sport.name], sort_map={"created_at": Sport.created_at, "name": Sport.name}),
    build_crud_router(prefix="/admin/sport-types", tag="Admin: Sport types", model=SportType,
                      create_schema=SportTypeIn, update_schema=SportTypeUpdate, out_schema=SportTypeOut,
                      permission="sports.manage", search_cols=[SportType.name],
                      sort_map={"created_at": SportType.created_at, "name": SportType.name}),
    build_crud_router(prefix="/admin/colors", tag="Admin: Colors", model=Color, create_schema=ColorIn,
                      update_schema=ColorUpdate, out_schema=ColorOut, permission="colors.manage",
                      search_cols=[Color.name, Color.hex_code],
                      sort_map={"created_at": Color.created_at, "name": Color.name}),
    build_crud_router(prefix="/admin/fonts", tag="Admin: Fonts", model=Font, create_schema=FontIn,
                      update_schema=FontUpdate, out_schema=FontOut, permission="fonts.manage",
                      search_cols=[Font.name, Font.family],
                      sort_map={"created_at": Font.created_at, "name": Font.name}),
    build_crud_router(prefix="/admin/sizes", tag="Admin: Sizes", model=Size, create_schema=SizeIn,
                      update_schema=SizeUpdate, out_schema=SizeOut, permission="sizes.manage",
                      search_cols=[Size.label],
                      sort_map={"created_at": Size.created_at, "sort_order": Size.sort_order, "label": Size.label}),
]


# ---- categories (nested, slug generation, cycle protection) ----
def _slugify(db, name: str, own_id: int | None) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "category"
    slug, n = base, 2
    while True:
        existing = db.scalar(select(Category.id).where(Category.slug == slug))
        if not existing or existing == own_id:
            return slug
        slug, n = f"{base}-{n}", n + 1


def _category_prep(db, data: dict, obj):
    if data.get("parent_id"):
        if not db.get(Category, data["parent_id"]):
            raise AppError(400, "Parent category not found", "invalid_parent")
        if obj:
            cur = data["parent_id"]
            while cur:  # walk up: parent must not be the category itself or one of its descendants
                if cur == obj.id:
                    raise AppError(400, "A category cannot be moved under itself", "invalid_parent")
                cur = db.scalar(select(Category.parent_id).where(Category.id == cur))
    if "name" in data and data["name"] and (obj is None or data["name"] != obj.name):
        data["slug"] = _slugify(db, data["name"], obj.id if obj else None)
    return data


categories = build_crud_router(prefix="/admin/categories", tag="Admin: Categories", model=Category,
                               create_schema=CategoryIn, update_schema=CategoryUpdate, out_schema=CategoryOut,
                               permission="categories.manage", search_cols=[Category.name],
                               sort_map={"created_at": Category.created_at, "name": Category.name,
                                         "sort_order": Category.sort_order},
                               before_save=_category_prep)


@categories.get("/tree/all")
def tree(db=Depends(get_db)):
    return {"items": category_tree(db, only_active=False)}


routers.append(categories)
