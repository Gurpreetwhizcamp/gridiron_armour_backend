from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.models import User, RolePermission, Permission

oauth = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
def current_user(token: str=Depends(oauth), db: Session=Depends(get_db)):
    try:
        payload=jwt.decode(token, settings.secret_key, algorithms=["HS256"])
        uid=int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(401, "Invalid or expired token")
    user=db.get(User, uid)
    if not user or not user.is_active: raise HTTPException(401, "User is inactive")
    return user

def allow_roles(*ids):
    def checker(user=Depends(current_user)):
        if user.role_id not in ids: raise HTTPException(403, "Forbidden")
        return user
    return checker

def permission(code):
    def checker(user=Depends(current_user), db: Session=Depends(get_db)):
        row=db.query(RolePermission).join(Permission).filter(
            RolePermission.role_id==user.role_id, Permission.code==code).first()
        if not row: raise HTTPException(403, f"Permission required: {code}")
        return user
    return checker
