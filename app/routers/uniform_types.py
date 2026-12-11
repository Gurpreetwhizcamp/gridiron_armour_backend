"""Sports uniform types (Pack, Game Uniform ...). Managed by the admin (catalog.manage), readable by every login.

The number (id) of a type is what a sport uniform stores as uniform_type_id.
is_pack = true: the uniform is a full kit with many products (t-shirt, pant, bag ...), each with a front and back photo.
is_pack = false: the uniform has ONE product with 4 photos (home front / back, away front / back).
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SportUniform, SportUniformItem, UniformType, User
from app.security import get_current_user, permissions_of, require_permission
from app.team_schemas import UniformTypeOut

router = APIRouter(prefix="/uniform-types", tags=["Uniform types"])

EXISTS = "A uniform type with this name already exists."


class UniformTypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    is_pack: bool = False
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


class UniformTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    is_pack: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


def get_type(db: Session, type_id: int) -> UniformType:
    uniform_type = db.get(UniformType, type_id)
    if not uniform_type:
        raise HTTPException(404, "Uniform type not found.")
    return uniform_type


def clean_type_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Name cannot be empty.")
    return name


@router.get("", response_model=list[UniformTypeOut])
def list_types(include_inactive: bool = False, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Uniform types for the dropdown. Admin can add include_inactive=true."""
    query = select(UniformType).order_by(UniformType.sort_order, UniformType.id)
    if not (include_inactive and "catalog.manage" in permissions_of(db, user.role)):
        query = query.where(UniformType.is_active)
    return db.scalars(query).all()


@router.get("/{type_id}", response_model=UniformTypeOut)
def get_one(type_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return get_type(db, type_id)


@router.post("", response_model=UniformTypeOut, status_code=201)
def add_type(data: UniformTypeIn, db: Session = Depends(get_db),
             _: User = Depends(require_permission("catalog.manage"))):
    uniform_type = UniformType(name=clean_type_name(data.name), is_pack=data.is_pack,
                               is_active=data.is_active, sort_order=data.sort_order)
    db.add(uniform_type)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, EXISTS)
    return uniform_type


@router.patch("/{type_id}", response_model=UniformTypeOut)
def update_type(type_id: int, data: UniformTypeUpdate, db: Session = Depends(get_db),
                _: User = Depends(require_permission("catalog.manage"))):
    """Send only what changes. is_pack cannot be changed while uniforms of this type already have products."""
    uniform_type = get_type(db, type_id)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Please send something to change.")
    if "is_pack" in changes and changes["is_pack"] is not None and changes["is_pack"] != uniform_type.is_pack:
        has_products = db.scalar(
            select(SportUniformItem.id).join(SportUniform, SportUniform.id == SportUniformItem.sport_uniform_id)
            .where(SportUniform.uniform_type_id == type_id).limit(1))
        if has_products:
            raise HTTPException(409, "Uniforms of this type already have products. Change is_pack only on a type without products.")
    if changes.get("name") is not None:
        uniform_type.name = clean_type_name(changes["name"])
    for field in ("is_pack", "is_active", "sort_order"):
        if changes.get(field) is not None:
            setattr(uniform_type, field, changes[field])
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, EXISTS)
    db.refresh(uniform_type)
    return uniform_type


@router.delete("/{type_id}")
def delete_type(type_id: int, db: Session = Depends(get_db),
                _: User = Depends(require_permission("catalog.manage"))):
    uniform_type = get_type(db, type_id)
    if db.scalar(select(SportUniform.id).where(SportUniform.uniform_type_id == type_id).limit(1)):
        raise HTTPException(409, "Uniforms use this type. Turn it off instead of deleting it.")
    db.delete(uniform_type)
    db.commit()
    return {"success": True, "message": "Uniform type deleted successfully."}
