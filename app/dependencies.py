from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import SUPERADMIN
from app.core.security import decode_access_token
from app.database import get_db
from app.models import Permission, Role, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    user_id = decode_access_token(token)
    user = db.get(User, user_id) if user_id else None
    if not user or not user.is_active:
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    return user


def permission_codes(db: Session, role: Role) -> set[str]:
    if role.name == SUPERADMIN:
        return set(db.scalars(select(Permission.code)))
    return {p.code for p in role.permissions}


def require_permission(code: str):
    """Use on any route: Depends(require_permission("order.create"))"""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role.name == SUPERADMIN or code in {p.code for p in user.role.permissions}:
            return user
        raise HTTPException(403, f"Missing permission: {code}")

    return checker


def ensure_can_manage(db: Session, actor: User, role: Role) -> None:
    """Nobody can touch or hand out a role that is more powerful than their own."""
    if actor.role.name == SUPERADMIN:
        return
    if role.name == SUPERADMIN or not permission_codes(db, role) <= permission_codes(db, actor.role):
        raise HTTPException(403, "This role has more access than yours")
