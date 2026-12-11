from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Role, Team, User
from app.roles import SUPERADMIN, USER_TYPES
from app.schemas import ProfileOut, UserCreate, UserOut, UserUpdate
from app.security import require_permission, require_superadmin
from app.services import create_user, profile_out, user_out
from app.storage import delete_photo

router = APIRouter(prefix="/users", tags=["Users"])


def get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if not user or user.role == SUPERADMIN:  # superadmin is hidden and protected
        raise HTTPException(404, "User not found.")
    return user


@router.get("", response_model=list[UserOut])
def list_users(user_type: int | None = None, skip: int = Query(0, ge=0),
               limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db),
               _: User = Depends(require_permission("user.view"))):
    query = select(User).where(User.role != SUPERADMIN)
    if user_type is not None:
        query = query.where(User.role == USER_TYPES.get(user_type, ""))
    return [user_out(u) for u in db.scalars(query.order_by(User.id).offset(skip).limit(limit))]


@router.get("/{user_id}", response_model=ProfileOut)
def user_details(user_id: int, db: Session = Depends(get_db),
                 _: User = Depends(require_permission("user.view"))):
    return profile_out(db, get_user(db, user_id))


@router.post("", response_model=UserOut, status_code=201)
def add_user(data: UserCreate, db: Session = Depends(get_db), _: User = Depends(require_superadmin)):
    return user_out(create_user(db, data.full_name, data.email, data.password,
                                USER_TYPES[data.user_type], is_verified=True))


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db),
                _: User = Depends(require_superadmin)):
    user = get_user(db, user_id)
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.user_type is not None:
        user.role = USER_TYPES[data.user_type]
    if data.role is not None:
        if data.role == SUPERADMIN or not db.get(Role, data.role):
            raise HTTPException(400, "This role cannot be assigned.")
        user.role = data.role
    if data.is_active is not None:
        user.is_active = data.is_active
    db.commit()
    return user_out(user)


@router.delete("/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), _: User = Depends(require_superadmin)):
    user = get_user(db, user_id)
    if db.scalar(select(Team.id).where(Team.creator_id == user.id).limit(1)):
        raise HTTPException(409, "This user has created teams. Delete or move the teams first.")
    photo = user.profile.photo if user.profile else None
    db.delete(user)
    db.commit()
    delete_photo(photo)
    return {"success": True, "message": "User deleted successfully."}
