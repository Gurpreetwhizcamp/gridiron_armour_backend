from pydantic import BaseModel, Field, EmailStr
from decimal import Decimal

class RegisterIn(BaseModel):
    full_name: str
    username: str
    email: EmailStr
    password: str = Field(min_length=8)
class LoginIn(BaseModel):
    username_or_email: str
    password: str
class TeamIn(BaseModel):
    team_name: str
    state: str|None=None
    conference: str|None=None
    district: str|None=None
    school: str|None=None
    grade: str|None=None
class PlayerIn(BaseModel):
    first_name: str
    last_name: str
    jersey_number: str|None=None
    jersey_size: str|None=None
    pant_size: str|None=None
    sock_size: str|None=None
class ColorIn(BaseModel):
    name: str
    hex_code: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
class SizeIn(BaseModel):
    group_name: str
    name: str
class CategoryIn(BaseModel):
    name: str
class VariantIn(BaseModel):
    color_id: int
    size_id: int
    sku: str
    price: Decimal = Field(gt=0)
    stock_quantity: int = Field(ge=0)
class ProductIn(BaseModel):
    name: str
    description: str|None=None
    category_id: int|None=None
    color_ids: list[int]=[]
    variants: list[VariantIn]=[]
class CartStoreIn(BaseModel):
    variant_id: int
    quantity: int = Field(gt=0, le=300)
class CartUniformIn(BaseModel):
    team_id: int
    uniform_type: str
    home_away: str
    design_id: int
    player_ids: list[int]
    unit_price: Decimal = Field(gt=0)
class CheckoutIn(BaseModel):
    shipping_name: str
    shipping_email: EmailStr
    shipping_address: str
