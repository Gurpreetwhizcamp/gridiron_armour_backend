from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def check_password_size(value: str) -> str:
    if len(value.encode()) > 72:
        raise ValueError("Password must be at most 72 bytes")
    return value


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8)
    user_type: Literal[2, 3, 4]  # 2=coach, 3=roster, 4=user

    @field_validator("password")
    @classmethod
    def bcrypt_limit(cls, value: str) -> str:
        return check_password_size(value)


class UserCreate(RegisterIn):
    user_type: Literal[2, 3, 4, 5]  # superadmin may also create an organizer


class RoleCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$")
    permissions: list[str] = []


class UserUpdate(BaseModel):
    role: str | None = None  # for roles you created yourself
    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    user_type: Literal[2, 3, 4, 5] | None = None
    is_active: bool | None = None


class SocialLoginIn(BaseModel):
    provider: Literal["google", "apple", "giu"]
    token: str
    user_type: Literal[2, 3, 4] = 4          # used only for a new account
    full_name: str | None = Field(default=None, max_length=100)  # Apple: send it from the app


class EmailIn(BaseModel):
    email: EmailStr


class RolePermissionsIn(BaseModel):
    permissions: list[str]


class UserOut(BaseModel):
    id: int
    full_name: str
    email: str
    user_type: int | None
    role: str
    is_active: bool
    is_verified: bool


class RegisterOut(UserOut):
    success: bool = True
    message: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)

    @field_validator("new_password")
    @classmethod
    def bcrypt_limit(cls, value: str) -> str:
        return check_password_size(value)


class AddressUpdate(BaseModel):
    """Send only the fields you want to change. Send null to clear a field."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    address_line1: str | None = Field(default=None, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @field_validator("*", mode="before")
    @classmethod
    def empty_is_null(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ProfileOut(UserOut):
    photo_url: str | None
    country_code: str | None
    phone_number: str | None
    address_line1: str | None
    address_line2: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country: str | None
    permissions: list[str]
    social_accounts: list[str]
    has_password: bool
    created_at: datetime
