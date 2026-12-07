from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import decode_access_token
from app.models import ROLE_COACH, ROLE_SUPERADMIN, Permission, User, role_permissions

bearer = HTTPBearer(auto_error=False)


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                     db=Depends(get_db)) -> User:
    if not creds:
        raise AppError(401, "Not authenticated", "not_authenticated")
    payload = decode_access_token(creds.credentials)
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise AppError(401, "Account not found or disabled", "account_disabled")
    return user


def require_roles(*role_ids: int):
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role_id not in role_ids:
            raise AppError(403, "You do not have access to this resource", "forbidden")
        return user
    return dep


coach_user = require_roles(ROLE_COACH)
admin_user = require_roles(ROLE_SUPERADMIN)


def require_permission(code: str):
    """Permissions live in the DB (role_permissions). Superadmin always passes."""
    def dep(user: User = Depends(get_current_user), db=Depends(get_db)) -> User:
        if user.role_id == ROLE_SUPERADMIN:
            return user
        allowed = db.scalar(
            select(func.count()).select_from(role_permissions)
            .join(Permission, Permission.id == role_permissions.c.permission_id)
            .where(role_permissions.c.role_id == user.role_id, Permission.code == code))
        if not allowed:
            raise AppError(403, "Missing permission: " + code, "forbidden")
        return user
    return dep
