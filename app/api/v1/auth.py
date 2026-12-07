from datetime import timedelta

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import func, or_, select

from app.api.deps import get_current_user, require_roles
from app.core.config import settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.ratelimit import rate_limit
from app.core.security import (create_access_token, hash_password, hash_token, new_token, utcnow,
                               verify_password)
from app.models import (ROLE_COACH, ROLE_SUPERADMIN, EmailVerificationToken, GiuAccountLink,
                        PasswordResetToken, RefreshToken, SocialAccount, User)
from app.schemas import (ChangePasswordIn, ForgotIn, GiuLoginIn, LoginIn, ProfileUpdateIn, RefreshIn,
                         RegisterIn, ResetIn, SocialLoginIn, TokenOut, UserOut, VerifyEmailIn)
from app.services import giu_service
from app.services.email_service import send_email
from fastapi.responses import HTMLResponse
router = APIRouter(prefix="/auth", tags=["Auth (coach)"])
admin_router = APIRouter(prefix="/admin/auth", tags=["Admin: auth & profile"])


# ---------------- helpers ----------------
def issue_tokens(db, user: User) -> TokenOut:
    refresh = new_token()
    db.add(RefreshToken(user_id=user.id, token_hash=hash_token(refresh),
                        expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_DAYS)))
    user.last_login_at = utcnow()
    db.commit()
    return TokenOut(access_token=create_access_token(user.id, user.role_id), refresh_token=refresh,
                    user=UserOut.model_validate(user))


def revoke_all_refresh_tokens(db, user_id: int) -> None:
    now = utcnow()
    for t in db.scalars(select(RefreshToken).where(RefreshToken.user_id == user_id,
                                                   RefreshToken.revoked_at.is_(None))):
        t.revoked_at = now



def send_verification(db, user: User, bg: BackgroundTasks) -> None:
    raw = new_token()
    db.add(EmailVerificationToken(user_id=user.id, token_hash=hash_token(raw),
                                  expires_at=utcnow() + timedelta(hours=24)))
    db.commit()
    bg.add_task(send_email, user.email, "verify_email",
                {"name": user.full_name, "url": f"{settings.EMAIL_VERIFY_URL}?token={raw}"})


def authenticate(db, identifier: str, password: str, allowed_roles: tuple[int, ...]) -> User:
    ident = identifier.strip().lower()
    user = db.scalar(select(User).where(or_(func.lower(User.email) == ident,
                                            func.lower(User.username) == ident)))
    # same error for unknown user / wrong password / wrong role: no account enumeration
    if not user or not verify_password(password, user.password_hash) or user.role_id not in allowed_roles:
        raise AppError(401, "Invalid credentials", "invalid_credentials")
    if not user.is_active:
        raise AppError(403, "Account is disabled", "account_disabled")
    if user.role_id == ROLE_COACH and settings.REQUIRE_EMAIL_VERIFICATION and not user.email_verified:
        raise AppError(403, "Please verify your email before logging in", "email_not_verified")
    return user


def _social_user(db, provider: str, sub: str, email: str | None, name: str | None) -> User:
    link = db.scalar(select(SocialAccount).where(SocialAccount.provider == provider,
                                                 SocialAccount.provider_user_id == sub))
    if link:
        user = db.get(User, link.user_id)
    else:
        if not email:
            raise AppError(400, "The provider did not return an email address", "no_email")
        user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if not user:
            user = User(role_id=ROLE_COACH, full_name=name or email.split("@")[0], email=email.lower(),
                        email_verified=True)
            db.add(user)
            db.flush()
        db.add(SocialAccount(user_id=user.id, provider=provider, provider_user_id=sub, email=email))
        user.email_verified = True  # provider verified the address
        db.flush()
    if not user.is_active:
        raise AppError(403, "Account is disabled", "account_disabled")
    if user.role_id != ROLE_COACH:
        raise AppError(403, "Social login is only for coach accounts", "forbidden")
    return user


# ---------------- coach endpoints ----------------
@router.post("/register", status_code=201, dependencies=[Depends(rate_limit("register", 10, 3600))])
def register(body: RegisterIn, bg: BackgroundTasks, db=Depends(get_db)):
    if db.scalar(select(User.id).where(func.lower(User.email) == body.email.lower())):
        raise AppError(409, "Email is already registered", "email_exists")
    user = User(role_id=ROLE_COACH, full_name=body.full_name.strip(), email=body.email.lower(),
                password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    send_verification(db, user, bg)
    return {"user": UserOut.model_validate(user),
            "verification_required": settings.REQUIRE_EMAIL_VERIFICATION,
            "message": "Registered. Please check your email to verify your account."}


@router.post("/verify-email")
def verify_email(body: VerifyEmailIn, db=Depends(get_db)):
    t = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.token_hash == hash_token(body.token)))
    if not t or t.used_at or t.expires_at < utcnow():
        raise AppError(400, "Invalid or expired verification link", "invalid_token")
    t.used_at = utcnow()
    db.get(User, t.user_id).email_verified = True
    db.commit()
    return {"message": "Email verified"}



@router.post("/resend-verification", dependencies=[Depends(rate_limit("resend", 5, 3600))])
def resend_verification(body: ForgotIn, bg: BackgroundTasks, db=Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user and not user.email_verified and user.role_id == ROLE_COACH:
        send_verification(db, user, bg)
    return {"message": "If the account exists and is unverified, a new email was sent."}


@router.post("/login", response_model=TokenOut, dependencies=[Depends(rate_limit("login", 10, 60))])
def login(body: LoginIn, db=Depends(get_db)):
    return issue_tokens(db, authenticate(db, body.identifier, body.password, (ROLE_COACH,)))


@router.post("/google", response_model=TokenOut, dependencies=[Depends(rate_limit("social", 20, 60))])
def google_login(body: SocialLoginIn, db=Depends(get_db)):
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token
    try:
        info = id_token.verify_oauth2_token(body.id_token, g_requests.Request())
    except ValueError:
        raise AppError(401, "Invalid Google token", "invalid_token")
    if info.get("aud") not in settings.GOOGLE_CLIENT_IDS:
        raise AppError(401, "Google token audience mismatch", "invalid_token")
    if not info.get("email_verified"):
        raise AppError(401, "Google email is not verified", "invalid_token")
    user = _social_user(db, "google", info["sub"], info.get("email"), info.get("name") or body.full_name)
    return issue_tokens(db, user)


@router.post("/apple", response_model=TokenOut, dependencies=[Depends(rate_limit("social", 20, 60))])
def apple_login(body: SocialLoginIn, db=Depends(get_db)):
    if not settings.APPLE_CLIENT_ID:
        raise AppError(503, "Apple sign-in is not configured", "apple_not_configured")
    try:
        jwks = jwt.PyJWKClient("https://appleid.apple.com/auth/keys")
        key = jwks.get_signing_key_from_jwt(body.id_token).key
        info = jwt.decode(body.id_token, key, algorithms=["RS256"], audience=settings.APPLE_CLIENT_ID,
                          issuer="https://appleid.apple.com")
    except jwt.PyJWTError:
        raise AppError(401, "Invalid Apple token", "invalid_token")
    user = _social_user(db, "apple", info["sub"], info.get("email"), body.full_name)
    return issue_tokens(db, user)


@router.post("/giu", response_model=TokenOut, dependencies=[Depends(rate_limit("giu", 10, 60))])
def giu_login(body: GiuLoginIn, db=Depends(get_db)):
    """Sign in with a GIU account. Credentials are validated by GIU itself, never by us."""
    ident = giu_service.authenticate(body.identifier, body.password)
    link = db.scalar(select(GiuAccountLink).where(GiuAccountLink.giu_user_id == ident.giu_user_id))
    if link:
        user = db.get(User, link.user_id)
    else:
        if not ident.email:
            raise AppError(400, "GIU did not return an email; log in and link from your account instead", "no_email")
        user = db.scalar(select(User).where(func.lower(User.email) == ident.email.lower()))
        if user is None:
            user = User(role_id=ROLE_COACH, full_name=ident.name or ident.email.split("@")[0],
                        email=ident.email.lower(), email_verified=True)
            db.add(user)
            db.flush()
        elif user.role_id != ROLE_COACH:
            raise AppError(403, "Not a coach account", "forbidden")
        db.add(GiuAccountLink(user_id=user.id, giu_user_id=ident.giu_user_id, giu_email=ident.email))
        db.flush()
    if not user.is_active:
        raise AppError(403, "Account is disabled", "account_disabled")
    return issue_tokens(db, user)


def _refresh(body: RefreshIn, db, allowed_roles: tuple[int, ...]) -> TokenOut:
    t = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(body.refresh_token)))
    if not t:
        raise AppError(401, "Invalid refresh token", "invalid_token")
    if t.revoked_at:  # reuse of a rotated token => assume theft, kill every session
        revoke_all_refresh_tokens(db, t.user_id)
        db.commit()
        raise AppError(401, "Refresh token was already used", "token_reuse")
    user = db.get(User, t.user_id)
    if t.expires_at < utcnow() or not user or not user.is_active or user.role_id not in allowed_roles:
        raise AppError(401, "Refresh token expired", "invalid_token")
    t.revoked_at = utcnow()  # rotate
    return issue_tokens(db, user)


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db=Depends(get_db)):
    return _refresh(body, db, (ROLE_COACH,))


@router.post("/logout")
def logout(body: RefreshIn, db=Depends(get_db)):
    t = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(body.refresh_token)))
    if t and not t.revoked_at:
        t.revoked_at = utcnow()
        db.commit()
    return {"message": "Logged out"}


def _forgot(body: ForgotIn, bg: BackgroundTasks, db, roles: tuple[int, ...]):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if user and user.is_active and user.role_id in roles:
        raw = new_token()
        db.add(PasswordResetToken(user_id=user.id, token_hash=hash_token(raw),
                                  expires_at=utcnow() + timedelta(hours=1)))
        db.commit()
        bg.add_task(send_email, user.email, "reset_password",
                    {"name": user.full_name, "url": f"{settings.PASSWORD_RESET_URL}?token={raw}"})
    return {"message": "If that email exists, a reset link has been sent."}  # never reveal existence


def _reset(body: ResetIn, db):
    t = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(body.token)))
    if not t or t.used_at or t.expires_at < utcnow():
        raise AppError(400, "Invalid or expired reset link", "invalid_token")
    user = db.get(User, t.user_id)
    user.password_hash = hash_password(body.new_password)
    t.used_at = utcnow()  # single use
    revoke_all_refresh_tokens(db, user.id)
    db.commit()
    return {"message": "Password updated. Please log in."}


@router.post("/forgot-password", dependencies=[Depends(rate_limit("forgot", 5, 3600))])
def forgot_password(body: ForgotIn, bg: BackgroundTasks, db=Depends(get_db)):
    return _forgot(body, bg, db, (ROLE_COACH,))


@router.post("/reset-password", dependencies=[Depends(rate_limit("reset", 10, 3600))])
def reset_password(body: ResetIn, db=Depends(get_db)):
    return _reset(body, db)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: ProfileUpdateIn, user: User = Depends(get_current_user), db=Depends(get_db)):
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(user, k, v)
    db.commit()
    return user


@router.post("/change-password")
def change_password(body: ChangePasswordIn, user: User = Depends(get_current_user), db=Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise AppError(400, "Current password is incorrect", "invalid_credentials")
    user.password_hash = hash_password(body.new_password)
    revoke_all_refresh_tokens(db, user.id)
    db.commit()
    return {"message": "Password changed"}


# ---------------- admin endpoints ----------------
@admin_router.post("/login", response_model=TokenOut, dependencies=[Depends(rate_limit("admin-login", 10, 60))])
def admin_login(body: LoginIn, db=Depends(get_db)):
    return issue_tokens(db, authenticate(db, body.identifier, body.password, (ROLE_SUPERADMIN,)))


@admin_router.post("/refresh", response_model=TokenOut)
def admin_refresh(body: RefreshIn, db=Depends(get_db)):
    return _refresh(body, db, (ROLE_SUPERADMIN,))


@admin_router.post("/logout")
def admin_logout(body: RefreshIn, db=Depends(get_db)):
    return logout(body, db)


@admin_router.post("/forgot-password", dependencies=[Depends(rate_limit("admin-forgot", 5, 3600))])
def admin_forgot(body: ForgotIn, bg: BackgroundTasks, db=Depends(get_db)):
    return _forgot(body, bg, db, (ROLE_SUPERADMIN,))


@admin_router.post("/reset-password", dependencies=[Depends(rate_limit("admin-reset", 10, 3600))])
def admin_reset(body: ResetIn, db=Depends(get_db)):
    return _reset(body, db)


@admin_router.get("/profile", response_model=UserOut)
def admin_profile(user: User = Depends(require_roles(ROLE_SUPERADMIN))):
    return user


@admin_router.patch("/profile", response_model=UserOut)
def admin_update_profile(body: ProfileUpdateIn, user: User = Depends(require_roles(ROLE_SUPERADMIN)),
                         db=Depends(get_db)):
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(user, k, v)
    db.commit()
    return user


@admin_router.post("/change-password")
def admin_change_password(body: ChangePasswordIn, user: User = Depends(require_roles(ROLE_SUPERADMIN)),
                          db=Depends(get_db)):
    return change_password(body, user, db)
