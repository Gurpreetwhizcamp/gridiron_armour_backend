from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.emails import render
from app.models import RevokedToken, SocialAccount, User
from app.roles import SUPERADMIN, USER_TYPES
from app.schemas import (EmailIn, ProfileOut, RegisterIn, RegisterOut,
                         SocialLoginIn, TokenOut)
from app.security import (create_access_token, get_current_user, hash_password,
                          oauth2_scheme, password_stamp, read_token,
                          verify_password)
from app.services import (create_user, queue_password_reset, queue_verification,
                          profile_out, user_out, utc_now)
from app.social import get_profile

router = APIRouter(prefix="/auth", tags=["Auth"])


def login_token(user: User) -> TokenOut:
    return TokenOut(access_token=create_access_token(user))


@router.post("/register", response_model=RegisterOut, status_code=201)
def register(data: RegisterIn, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    user = create_user(db, data.full_name, data.email, data.password, USER_TYPES[data.user_type])
    queue_verification(db, user, tasks)
    return RegisterOut(**user_out(user).model_dump(),
                       message="Registration successful. Please check your email to verify your account.")


@router.post("/login", response_model=TokenOut)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """username = email"""
    user = db.scalar(select(User).where(User.email == form.username.lower()))
    if not user or not user.is_active or not verify_password(form.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password.")
    if not user.is_verified:
        raise HTTPException(403, "Please verify your email address before logging in.")
    return login_token(user)


@router.post("/logout")
def logout(token: str = Depends(oauth2_scheme), _: User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    """Logs out this device only. Other devices stay logged in."""
    data = read_token(token, "access")
    expires_at = datetime.fromtimestamp(data["exp"], timezone.utc).replace(tzinfo=None)
    db.execute(delete(RevokedToken).where(RevokedToken.expires_at < utc_now()))
    db.merge(RevokedToken(jti=data["jti"], expires_at=expires_at))
    db.commit()
    return {"success": True, "message": "You have been logged out."}


@router.post("/social-login", response_model=TokenOut)
def social_login(data: SocialLoginIn, db: Session = Depends(get_db)):
    profile = get_profile(data.provider, data.token)
    account = db.scalar(select(SocialAccount).where(
        SocialAccount.provider == data.provider,
        SocialAccount.provider_user_id == profile["id"]))

    if account:
        user = account.user
    else:
        if not profile["email"] or not profile["verified"]:
            raise HTTPException(400, "We could not get a verified email from this account.")
        full_name = (profile["full_name"] or data.full_name or profile["email"].split("@")[0])[:100]
        role = USER_TYPES[data.user_type]
        user = db.scalar(select(User).where(User.email == profile["email"]))
        if not user:
            user = User(full_name=full_name, email=profile["email"], role=role)
            db.add(user)
        elif user.role == SUPERADMIN or not profile["can_link"]:
            raise HTTPException(403, "Please log in with your email and password.")
        elif not user.is_verified:
            # someone else may have registered this email, so drop that password
            user.password_hash, user.full_name, user.role = None, full_name, role
        user.is_verified = True
        user.social_accounts.append(SocialAccount(
            provider=data.provider, provider_user_id=profile["id"]))

    if not user.is_active:
        raise HTTPException(403, "Your account has been disabled. Please contact support.")
    db.commit()
    return login_token(user)


def page(title: str, message: str, action: str = "", status: int = 200) -> HTMLResponse:
    html = render("page.html", app_name=escape(settings.APP_NAME),
                  title=title, message=message, action=action)
    return HTMLResponse(html, status_code=status, headers={"Referrer-Policy": "no-referrer"})


def user_from_link(db: Session, token: str) -> User | None:
    data = read_token(token, "verify")
    user = db.get(User, int(data["sub"])) if data else None
    return user if user and user.email == data["email"] else None


BAD_LINK = ("Link not valid", "This link is wrong or expired. Please ask for a new one from the app.")


@router.get("/verify-email", response_class=HTMLResponse)
def verify_page(token: str, db: Session = Depends(get_db)):
    """Shows a button, so email scanners opening the link do not verify the account."""
    user = user_from_link(db, token)
    if not user:
        return page(*BAD_LINK, status=400)
    if user.is_verified:
        return page("Already verified", "You can log in now.")
    form = (f'<form method="post" action="verify-email">'
            f'<input type="hidden" name="token" value="{escape(token)}">'
            f'<button type="submit">Verify my email</button></form>')
    return page("Confirm your email", escape(user.email), form)


@router.post("/verify-email", response_class=HTMLResponse)
def verify_email(token: str = Form(...), db: Session = Depends(get_db)):
    user = user_from_link(db, token)
    if not user:
        return page(*BAD_LINK, status=400)
    user.is_verified = True
    db.commit()
    return page("Email verified", "Your account is active. You can log in now.")


@router.post("/resend-verification")
def resend_verification(data: EmailIn, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user and not user.is_verified and user.is_active:
        last = user.verification_sent_at
        if not last or utc_now() - last > timedelta(seconds=60):
            queue_verification(db, user, tasks)
    # same answer always, so nobody can find out which emails are registered
    return {"success": True, "message": "If your account needs verification, we have sent you an email."}


@router.get("/me", response_model=ProfileOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything about the logged-in user: account, photo, phone, address, permissions."""
    return profile_out(db, user)


@router.post("/forgot-password")
def forgot_password(data: EmailIn, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == data.email.lower()))
    if user and user.is_active:
        last = user.reset_sent_at
        if not last or utc_now() - last > timedelta(seconds=60):
            queue_password_reset(db, user, tasks)
    return {"success": True, "message": "If an account exists for this email, we have sent a password reset link."}


def user_from_reset_link(db: Session, token: str) -> User | None:
    data = read_token(token, "reset")
    user = db.get(User, int(data["sub"])) if data else None
    if not user or not user.is_active or data["pv"] != password_stamp(user):
        return None
    return user


def reset_form(token: str, message: str, status: int = 200) -> HTMLResponse:
    form = (f'<form method="post" action="reset-password">'
            f'<input type="hidden" name="token" value="{escape(token)}">'
            '<input type="password" name="new_password" placeholder="New password" required minlength="8">'
            '<input type="password" name="confirm_password" placeholder="Confirm password" required minlength="8">'
            '<button type="submit">Save password</button></form>')
    return page("Set a new password", message, form, status)


@router.get("/reset-password", response_class=HTMLResponse)
def reset_page(token: str, db: Session = Depends(get_db)):
    if not user_from_reset_link(db, token):
        return page(*BAD_LINK, status=400)
    return reset_form(token, "Use at least 8 characters.")


@router.post("/reset-password", response_class=HTMLResponse)
def reset_password(token: str = Form(...), new_password: str = Form(...),
                   confirm_password: str = Form(...), db: Session = Depends(get_db)):
    user = user_from_reset_link(db, token)
    if not user:
        return page(*BAD_LINK, status=400)
    if new_password != confirm_password:
        return reset_form(token, "Passwords do not match.", 400)
    if len(new_password) < 8 or len(new_password.encode()) > 72:
        return reset_form(token, "Password must be 8 to 72 characters.", 400)
    user.password_hash = hash_password(new_password)
    user.is_verified = True  # the link proves they own this email
    db.commit()
    return page("Password changed", "You can log in with your new password.")
