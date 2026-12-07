"""Seed roles, permissions, default settings and the first superadmin.
Run once after migrations:  python -m scripts.seed
Safe to re-run (idempotent)."""
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import (ROLE_COACH, ROLE_PLAYER, ROLE_SUPERADMIN, ROLE_USER,ApplicationSetting, Permission, Role, User)
from app.services.settings_service import DEFAULT_SETTINGS

ROLES = [(ROLE_SUPERADMIN, "Superadmin", "Full access"), (ROLE_COACH, "Coach", "Own teams, store, orders"),
         (ROLE_PLAYER, "Player", "Reserved; features not defined yet"), (ROLE_USER,"User","Can access Store items and purchase")]
PERMISSIONS = {
    "dashboard.view": "View admin dashboard", "roles.manage": "Manage roles & permissions",
    "coaches.manage": "Manage coaches", "sports.manage": "Manage sports & sport types",
    "colors.manage": "Manage colors", "fonts.manage": "Manage fonts", "sizes.manage": "Manage sizes",
    "categories.manage": "Manage categories", "products.manage": "Manage products, variants, stock",
    "orders.manage": "Manage orders", "payments.manage": "Manage payments & refunds",
    "coupons.manage": "Manage coupons", "notifications.manage": "Send/view notifications",
    "settings.manage": "Manage application settings",
}


def main():
    with SessionLocal() as db:
        for rid, name, desc in ROLES:
            role = db.get(Role, rid)
            if not role:
                db.add(Role(id=rid, name=name, description=desc))
        for code, desc in PERMISSIONS.items():
            if not db.scalar(select(Permission).where(Permission.code == code)):
                db.add(Permission(code=code, description=desc))
        db.flush()
        sa = db.get(Role, ROLE_SUPERADMIN)
        sa.permissions = list(db.scalars(select(Permission)))  # superadmin gets everything
        for k, v in DEFAULT_SETTINGS.items():
            if not db.scalar(select(ApplicationSetting).where(ApplicationSetting.key == k)):
                db.add(ApplicationSetting(key=k, value=v))
        email = settings.SEED_ADMIN_EMAIL.lower()
        if not db.scalar(select(User).where(User.email == email)):
            db.add(User(role_id=ROLE_SUPERADMIN, full_name="Super Admin", email=email,
                        password_hash=hash_password(settings.SEED_ADMIN_PASSWORD), email_verified=True))
            print(f"Created superadmin {email}  (change the password after first login!)")
        db.commit()
    print("Seed complete")


if __name__ == "__main__":
    main()
