from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Role, User
from app.roles import PERMISSIONS, SUPERADMIN, USER_TYPES, type_of
from app.schemas import RoleCreate, RolePermissionsIn
from app.security import require_superadmin

router = APIRouter(prefix="/roles", tags=["Roles"])


@router.get("")
def list_roles(db: Session = Depends(get_db), _: User = Depends(require_superadmin)):
    roles = [{"role": r.name, "user_type": type_of(r.name), "permissions": r.permissions}
             for r in db.scalars(select(Role)) if r.name != SUPERADMIN]
    return {"all_permissions": PERMISSIONS, "roles": roles}


def check_permissions(permissions: list[str]) -> list[str]:
    unknown = set(permissions) - set(PERMISSIONS)
    if unknown:
        raise HTTPException(400, f"Unknown permissions: {', '.join(sorted(unknown))}.")
    return sorted(set(permissions))


@router.post("", status_code=201)
def create_role(data: RoleCreate, db: Session = Depends(get_db),
                _: User = Depends(require_superadmin)):
    if db.get(Role, data.name):
        raise HTTPException(409, "A role with this name already exists.")
    row = Role(name=data.name, permissions=check_permissions(data.permissions))
    db.add(row)
    db.commit()
    return {"role": row.name, "permissions": row.permissions}


@router.delete("/{role}")
def delete_role(role: str, db: Session = Depends(get_db), _: User = Depends(require_superadmin)):
    if role == SUPERADMIN or role in USER_TYPES.values():
        raise HTTPException(400, "Default roles cannot be deleted.")
    row = db.get(Role, role)
    if not row:
        raise HTTPException(404, "Role not found.")
    if db.scalar(select(User.id).where(User.role == role).limit(1)):
        raise HTTPException(409, "This role is assigned to users and cannot be deleted.")
    db.delete(row)
    db.commit()
    return {"success": True, "message": "Role deleted successfully."}


@router.put("/{role}")
def set_permissions(role: str, data: RolePermissionsIn, db: Session = Depends(get_db),
                    _: User = Depends(require_superadmin)):
    row = db.get(Role, role)
    if not row or role == SUPERADMIN:
        raise HTTPException(404, "Role not found.")
    row.permissions = check_permissions(data.permissions)
    db.commit()
    return {"role": row.name, "permissions": row.permissions}
