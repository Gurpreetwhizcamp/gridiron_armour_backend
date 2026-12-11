import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import RevokedToken, Role, User
from app.roles import PERMISSIONS, SUPERADMIN

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    raw = password.encode()
    if not password_hash or len(raw) > 72:
        return False
    return bcrypt.checkpw(raw, password_hash.encode())


def password_stamp(user: User) -> str:
    """Changes when the password changes, so old tokens and reset links stop working."""
    value = (user.password_hash or "").encode()
    return hmac.new(settings.SECRET_KEY.encode(), value, hashlib.sha256).hexdigest()[:16]


def create_access_token(user: User) -> str:
    return create_token({"sub": str(user.id), "pv": password_stamp(user), "jti": uuid.uuid4().hex},
                        "access", settings.ACCESS_TOKEN_EXPIRE_MINUTES)


def create_token(data: dict, purpose: str, minutes: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return jwt.encode({**data, "purpose": purpose, "exp": expire},
                      settings.SECRET_KEY, algorithm="HS256")


def read_token(token: str, purpose: str) -> dict | None:
    try:
        data = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return None
    # an email link token must never work as a login token
    return data if data.get("purpose") == purpose else None


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    data = read_token(token, "access")
    if data and ("jti" not in data or db.get(RevokedToken, data["jti"])):
        data = None  # logged out
    user = db.get(User, int(data["sub"])) if data else None
    if not user or not user.is_active or data.get("pv") != password_stamp(user):
        raise HTTPException(401, "Your session has expired. Please log in again.")
    return user


def permissions_of(db: Session, role: str) -> list[str]:
    if role == SUPERADMIN:
        return PERMISSIONS
    row = db.get(Role, role)
    return row.permissions if row else []


def require_permission(permission: str):
    def checker(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if permission not in permissions_of(db, user.role):
            raise HTTPException(403, "You do not have permission to access this feature.")
        return user

    return checker


def require_superadmin(user: User = Depends(get_current_user)) -> User:
    if user.role != SUPERADMIN:
        raise HTTPException(403, "Only an administrator can perform this action.")
    return user
