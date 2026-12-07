from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="email or username")
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailIn(BaseModel):
    token: str


class SocialLoginIn(BaseModel):
    id_token: str
    full_name: str | None = None  # Apple only sends the name on first sign-in


class GiuLoginIn(BaseModel):
    identifier: str
    password: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class ProfileUpdateIn(BaseModel):
    full_name: str | None = Field(None, min_length=2, max_length=150)
    phone: str | None = Field(None, max_length=40)


class UserOut(ORM):
    id: int
    role_id: int
    full_name: str
    email: str
    username: str | None = None
    phone: str | None = None
    is_active: bool
    email_verified: bool
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- teams / players ----------
class TeamIn(BaseModel):
    team_name: str = Field(min_length=1, max_length=150)
    state: str | None = None
    conference: str | None = None
    district: str | None = None
    school: str | None = None
    grade: str | None = None


class TeamUpdate(BaseModel):
    team_name: str | None = Field(None, min_length=1, max_length=150)
    state: str | None = None
    conference: str | None = None
    district: str | None = None
    school: str | None = None
    grade: str | None = None


class TeamOut(ORM):
    id: int
    coach_id: int
    team_name: str
    state: str | None
    conference: str | None
    district: str | None
    school: str | None
    grade: str | None
    source: str
    giu_team_id: str | None
    created_at: datetime


class PlayerIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    jersey_number: str | None = Field(None, max_length=10)
    pant_size: str | None = None
    jersey_size: str | None = None
    sock_size: str | None = None


class PlayerUpdate(BaseModel):
    first_name: str | None = Field(None, min_length=1, max_length=100)
    last_name: str | None = Field(None, min_length=1, max_length=100)
    jersey_number: str | None = Field(None, max_length=10)
    pant_size: str | None = None
    jersey_size: str | None = None
    sock_size: str | None = None


class PlayerOut(ORM):
    id: int
    team_id: int
    first_name: str
    last_name: str
    jersey_number: str | None
    pant_size: str | None
    jersey_size: str | None
    sock_size: str | None
    giu_player_id: str | None


class GiuImportIn(BaseModel):
    giu_team_ids: list[str] = Field(min_length=1, max_length=50)


class DesignOut(ORM):
    id: int
    coach_id: int
    team_id: int
    design_name: str
    status: str
    customization_data: dict | list | None
    created_at: datetime
    updated_at: datetime


# ---------- master data ----------
class SportIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True


class SportUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    is_active: bool | None = None


class SportOut(ORM):
    id: int
    name: str
    is_active: bool


class SportTypeIn(BaseModel):
    sport_id: int
    name: str = Field(min_length=1, max_length=100)
    is_active: bool = True


class SportTypeUpdate(BaseModel):
    sport_id: int | None = None
    name: str | None = Field(None, min_length=1, max_length=100)
    is_active: bool | None = None


class SportTypeOut(ORM):
    id: int
    sport_id: int
    name: str
    is_active: bool


HEX = r"^#[0-9A-Fa-f]{6}$"


class ColorIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    hex_code: str = Field(pattern=HEX)
    is_active: bool = True


class ColorUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    hex_code: str | None = Field(None, pattern=HEX)
    is_active: bool | None = None


class ColorOut(ORM):
    id: int
    name: str
    hex_code: str
    is_active: bool


class FontIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    family: str = Field(min_length=1, max_length=150)
    style: str | None = None
    preview_text: str | None = None
    is_active: bool = True


class FontUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    family: str | None = Field(None, min_length=1, max_length=150)
    style: str | None = None
    preview_text: str | None = None
    is_active: bool | None = None


class FontOut(ORM):
    id: int
    name: str
    family: str
    style: str | None
    preview_text: str | None
    is_active: bool


class SizeIn(BaseModel):
    label: str = Field(min_length=1, max_length=20)
    sort_order: int = 0
    is_active: bool = True


class SizeUpdate(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=20)
    sort_order: int | None = None
    is_active: bool | None = None


class SizeOut(ORM):
    id: int
    label: str
    sort_order: int
    is_active: bool


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: int | None = None
    sort_order: int = 0
    is_active: bool = True


class CategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    parent_id: int | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class CategoryOut(ORM):
    id: int
    parent_id: int | None
    name: str
    slug: str
    sort_order: int
    is_active: bool


# ---------- catalog ----------
class VariantIn(BaseModel):
    color_id: int | None = None
    size_id: int | None = None
    sku: str | None = Field(None, max_length=100)
    price_override: Decimal | None = Field(None, ge=0)
    stock: int = Field(0, ge=0)
    is_active: bool = True


class VariantUpdate(BaseModel):
    sku: str | None = Field(None, max_length=100)
    price_override: Decimal | None = Field(None, ge=0)
    stock: int | None = Field(None, ge=0)
    is_active: bool | None = None


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    sku: str = Field(min_length=1, max_length=80)
    price: Decimal = Field(ge=0)
    category_id: int | None = None
    is_visible: bool = True
    stock: int = Field(0, ge=0, description="Stock of the default variant (used when no variants are given)")
    variants: list[VariantIn] = []


class ProductUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    sku: str | None = Field(None, min_length=1, max_length=80)
    price: Decimal | None = Field(None, ge=0)
    category_id: int | None = None
    is_visible: bool | None = None


# ---------- cart / checkout ----------
class CartProductIn(BaseModel):
    product_variant_id: int
    quantity: int = Field(1, ge=1, le=999)


class UniformSizes(BaseModel):
    jersey_size: str | None = None
    pant_size: str | None = None
    sock_size: str | None = None


class CartUniformIn(BaseModel):
    team_id: int
    player_id: int
    uniform_design_id: int
    quantity: int = Field(1, ge=1, le=99)
    sizes: UniformSizes | None = Field(None, description="Optional per-order override; roster is not changed")


class CartQtyIn(BaseModel):
    quantity: int = Field(ge=1, le=999)


class CouponApplyIn(BaseModel):
    code: str = Field(min_length=1, max_length=50)


class CustomerIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(None, max_length=40)


class ShippingIn(BaseModel):
    line1: str = Field(min_length=1, max_length=255)
    line2: str | None = None
    city: str = Field(min_length=1, max_length=100)
    state: str | None = None
    country: str = Field(min_length=2, max_length=100)
    postal_code: str = Field(min_length=1, max_length=20)


class CheckoutIn(BaseModel):
    customer: CustomerIn
    shipping: ShippingIn


# ---------- admin ----------
class RoleIn(BaseModel):
    name: str = Field(min_length=2, max_length=50)
    description: str | None = None


class RoleUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=50)
    description: str | None = None


class PermissionIn(BaseModel):
    code: str = Field(min_length=3, max_length=100)
    description: str | None = None


class RolePermissionsIn(BaseModel):
    permission_ids: list[int]


class CouponIn(BaseModel):
    code: str = Field(min_length=2, max_length=50)
    discount_type: Literal["percent", "fixed"]
    value: Decimal = Field(gt=0)
    min_order_amount: Decimal | None = Field(None, ge=0)
    max_discount_amount: Decimal | None = Field(None, ge=0)
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    usage_limit: int | None = Field(None, ge=1)
    per_user_limit: int | None = Field(None, ge=1)
    is_active: bool = True


class CouponUpdate(BaseModel):
    discount_type: Literal["percent", "fixed"] | None = None
    value: Decimal | None = Field(None, gt=0)
    min_order_amount: Decimal | None = Field(None, ge=0)
    max_discount_amount: Decimal | None = Field(None, ge=0)
    starts_at: datetime | None = None
    expires_at: datetime | None = None
    usage_limit: int | None = Field(None, ge=1)
    per_user_limit: int | None = Field(None, ge=1)
    is_active: bool | None = None


class CouponOut(ORM):
    id: int
    code: str
    discount_type: str
    value: Decimal
    min_order_amount: Decimal | None
    max_discount_amount: Decimal | None
    starts_at: datetime | None
    expires_at: datetime | None
    usage_limit: int | None
    per_user_limit: int | None
    used_count: int
    is_active: bool


class OrderStatusIn(BaseModel):
    status: Literal["processing", "shipped", "delivered", "cancelled"]


class RefundIn(BaseModel):
    amount: Decimal | None = Field(None, gt=0, description="Omit for a full refund")
    reason: str | None = Field(None, max_length=255)


class SendNotificationIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=2000)
    target: Literal["all", "selected", "single"] = "all"
    user_ids: list[int] = []


class CoachStatusIn(BaseModel):
    is_active: bool


class DeviceIn(BaseModel):
    fcm_token: str = Field(min_length=10, max_length=255)
    platform: Literal["ios", "android"]


class DeviceDeleteIn(BaseModel):
    fcm_token: str


class SettingsIn(BaseModel):
    store_name: str | None = Field(None, max_length=150)
    support_email: EmailStr | None = None
    currency: str | None = Field(None, min_length=3, max_length=3)
    timezone: str | None = Field(None, max_length=60)
    uniform_base_price: Decimal | None = Field(None, ge=0)
    uniform_customization_fee: Decimal | None = Field(None, ge=0)
    shipping_flat_rate: Decimal | None = Field(None, ge=0)
    tax_percent: Decimal | None = Field(None, ge=0, le=100)
