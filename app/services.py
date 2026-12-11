from datetime import datetime, timezone

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.emails import send_reset_email, send_verification_email
from app.models import User
from app.roles import type_of
from app.schemas import ProfileOut, UserOut
from app.security import create_token, hash_password, password_stamp, permissions_of
from app.storage import photo_url


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, full_name=user.full_name, email=user.email,
                   user_type=type_of(user.role), role=user.role,
                   is_active=user.is_active, is_verified=user.is_verified)


def create_user(db: Session, full_name: str, email: str, password: str,
                role: str, is_verified: bool = False) -> User:
    user = User(full_name=full_name, email=email.lower(), role=role,
                password_hash=hash_password(password), is_verified=is_verified)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.")
    return user


def queue_verification(db: Session, user: User, tasks: BackgroundTasks) -> None:
    token = create_token({"sub": str(user.id), "email": user.email}, "verify", 24 * 60)
    link = f"{settings.APP_BASE_URL.rstrip('/')}/auth/verify-email?token={token}"
    user.verification_sent_at = utc_now()
    db.commit()
    tasks.add_task(send_verification_email, user.email, user.full_name, link)


def queue_password_reset(db: Session, user: User, tasks: BackgroundTasks) -> None:
    token = create_token({"sub": str(user.id), "pv": password_stamp(user)}, "reset", 30)
    link = f"{settings.APP_BASE_URL.rstrip('/')}/auth/reset-password?token={token}"
    user.reset_sent_at = utc_now()
    db.commit()
    tasks.add_task(send_reset_email, user.email, user.full_name, link)


PROFILE_FIELDS = ["country_code", "phone_number", "address_line1", "address_line2",
                  "city", "state", "postal_code", "country"]


def profile_out(db: Session, user: User) -> ProfileOut:
    details = {name: getattr(user.profile, name, None) for name in PROFILE_FIELDS}
    return ProfileOut(
        **user_out(user).model_dump(), **details,
        photo_url=photo_url(getattr(user.profile, "photo", None)),
        permissions=permissions_of(db, user.role),
        social_accounts=[a.provider for a in user.social_accounts],
        has_password=bool(user.password_hash),
        created_at=user.created_at)
