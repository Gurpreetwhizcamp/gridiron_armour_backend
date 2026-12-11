"""Kinds of product inside a uniform (T-Shirt, Pant, Bag ...). Managed by the admin (catalog.manage), readable by every login.

The number (id) of a kind is what a uniform product stores as uniform_product_type_id.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SportUniformItem, UniformProductType, User
from app.security import get_current_user, permissions_of, require_permission
from app.team_schemas import UniformProductTypeOut

router = APIRouter(prefix="/uniform-product-types", tags=["Uniform product types"])

EXISTS = "A uniform product type with this name already exists."


class ProductTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


class ProductTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


def get_product_type(db: Session, type_id: int) -> UniformProductType:
    product_type = db.get(UniformProductType, type_id)
    if not product_type:
        raise HTTPException(404, "Uniform product type not found.")
    return product_type


def clean_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Name cannot be empty.")
    return name


@router.get("", response_model=list[UniformProductTypeOut])
def list_product_types(include_inactive: bool = False, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Product types for the dropdown. Admin can add include_inactive=true."""
    query = select(UniformProductType).order_by(UniformProductType.sort_order, UniformProductType.id)
    if not (include_inactive and "catalog.manage" in permissions_of(db, user.role)):
        query = query.where(UniformProductType.is_active)
    return db.scalars(query).all()


@router.get("/{type_id}", response_model=UniformProductTypeOut)
def get_one(type_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return get_product_type(db, type_id)


@router.post("", response_model=UniformProductTypeOut, status_code=201)
def add_product_type(data: ProductTypeIn, db: Session = Depends(get_db),
                     _: User = Depends(require_permission("catalog.manage"))):
    product_type = UniformProductType(name=clean_name(data.name), is_active=data.is_active, sort_order=data.sort_order)
    db.add(product_type)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, EXISTS)
    return product_type


@router.patch("/{type_id}", response_model=UniformProductTypeOut)
def update_product_type(type_id: int, data: ProductTypeUpdate, db: Session = Depends(get_db),
                        _: User = Depends(require_permission("catalog.manage"))):
    """Send only what changes."""
    product_type = get_product_type(db, type_id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Please send something to change.")
    if changes.get("name") is not None:
        product_type.name = clean_name(changes["name"])
    for field in ("is_active", "sort_order"):
        if changes.get(field) is not None:
            setattr(product_type, field, changes[field])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, EXISTS)
    db.refresh(product_type)
    return product_type


@router.delete("/{type_id}")
def delete_product_type(type_id: int, db: Session = Depends(get_db),
                        _: User = Depends(require_permission("catalog.manage"))):
    product_type = get_product_type(db, type_id)
    if db.scalar(select(SportUniformItem.id).where(SportUniformItem.uniform_product_type_id == type_id).limit(1)):
        raise HTTPException(409, "Uniform products use this type. Turn it off instead of deleting it.")
    db.delete(product_type)
    db.commit()
    return {"success": True, "message": "Uniform product type deleted successfully."}
