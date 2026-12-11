from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserProfile
from app.schemas import AddressUpdate, ChangePasswordIn, ProfileOut, TokenOut
from app.security import (create_access_token, get_current_user, hash_password,
                          verify_password)
from app.services import profile_out
from app.storage import delete_photo, save_photo

router = APIRouter(prefix="/profile", tags=["Profile"])


def profile_of(user: User) -> UserProfile:
    if not user.profile:
        user.profile = UserProfile()
    return user.profile


@router.get("", response_model=ProfileOut)
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return profile_out(db, user)


@router.patch("", response_model=ProfileOut)
def update_profile(
    full_name: str | None = Form(None, max_length=100),
    country_code: str | None = Form(None, pattern=r"^\+[1-9][0-9]{0,3}$"),
    phone_number: str | None = Form(None, pattern=r"^[0-9]{4,15}$"),
    photo: UploadFile | None = File(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Name, phone and photo in one call (form-data). Fields not sent stay the same."""
    if full_name is not None and not full_name.strip():
        raise HTTPException(422, "Full name cannot be empty.")

    profile = profile_of(user)
    code = country_code or profile.country_code
    number = phone_number or profile.phone_number
    if bool(code) != bool(number):
        raise HTTPException(422, "Please enter both country code and phone number.")

    # saved after the checks above, so a rejected request leaves no file behind
    new_photo = save_photo(photo) if photo else None

    if full_name:
        user.full_name = full_name.strip()
    profile.country_code, profile.phone_number = code, number
    old_photo = None
    if new_photo:
        old_photo, profile.photo = profile.photo, new_photo
    db.commit()
    delete_photo(old_photo)
    return profile_out(db, user)


@router.patch("/address", response_model=ProfileOut)
def update_address(data: AddressUpdate, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    profile = profile_of(user)
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(profile, name, value)
    db.commit()
    return profile_out(db, user)


@router.delete("/photo", response_model=ProfileOut)
def remove_photo(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.profile and user.profile.photo:
        old, user.profile.photo = user.profile.photo, None
        db.commit()
        delete_photo(old)
    return profile_out(db, user)


@router.post("/change-password", response_model=TokenOut)
def change_password(data: ChangePasswordIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Old tokens stop working, use the new token from the response."""
    if not user.password_hash:
        raise HTTPException(400, "No password is set for this account. Use Forgot Password to create one.")
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(400, "Your current password is incorrect.")
    user.password_hash = hash_password(data.new_password)
    db.commit()
    return TokenOut(access_token=create_access_token(user))
