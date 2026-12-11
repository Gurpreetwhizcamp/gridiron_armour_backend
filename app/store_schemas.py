from decimal import Decimal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.team_schemas import Trimmed


# ---------- categories and sub categories ----------

class CategoryCreate(Trimmed):
    """category_name and, if you want, the names of its sub categories in the same call."""

    model_config = ConfigDict(str_strip_whitespace=True, json_schema_extra={
        "example": {"category_name": "Sleeves", "subcategories": ["Adult sleeves", "Youth sleeves"],
                    "is_active": True, "sort_order": 0}})

    category_name: str = Field(min_length=1, max_length=80)
    subcategories: list[str] = Field(default_factory=list, max_length=100)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


class CategoryUpdate(Trimmed):
    """Send only what changes. subcategories is the FULL list of names the category should have:
    new names are added, names that are missing are removed (not allowed while store products use them)."""

    model_config = ConfigDict(str_strip_whitespace=True, json_schema_extra={
        "example": {"category_name": "Arm sleeves", "subcategories": ["Adult sleeves", "Youth sleeves", "Kids"]}})

    category_name: str | None = Field(default=None, min_length=1, max_length=80)
    subcategories: list[str] | None = Field(default=None, max_length=100)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


class SubcategoryCreate(Trimmed):
    subcategory_name: str = Field(min_length=1, max_length=80)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=999)


class SubcategoryUpdate(Trimmed):
    subcategory_name: str | None = Field(default=None, min_length=1, max_length=80)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=999)


class SubcategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    subcategory_name: str
    is_active: bool
    sort_order: int


class CategoryOut(BaseModel):
    """A category with its sub categories."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category_name: str
    is_active: bool
    sort_order: int
    subcategories: list[SubcategoryOut] = []


# ---------- store products ----------

CURRENCY = "USD"  # all store prices are in US dollars


class StockGroupIn(BaseModel):
    """What the admin picks on the screen: several colours, several sizes and ONE quantity.
    The quantity is given to every colour + size combination."""

    model_config = ConfigDict(json_schema_extra={"example": {"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10}})

    colors: list[str] = Field(min_length=1, max_length=50, validation_alias=AliasChoices("colors", "colours"),
                              description="One or more colours, e.g. [\"Red\", \"Blue\"]")
    sizes: list[str] = Field(min_length=1, max_length=50, description="One or more sizes, e.g. [\"M\", \"L\"]")
    quantity: int = Field(ge=0, le=1_000_000, description="Quantity given to EACH colour + size combination")


class StockItemIn(BaseModel):
    """One colour + size combination with its quantity."""

    color: str = Field(min_length=1, max_length=40)
    size: str = Field(min_length=1, max_length=20)
    quantity: int = Field(ge=0, le=1_000_000)


class StockItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    color: str
    size: str
    quantity: int


class StockOut(BaseModel):
    """The stock of a product: one row per colour + size, and the total."""

    model_config = ConfigDict(from_attributes=True)

    total_stock: int
    stock_items: list[StockItemOut]


class StorePhotoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    photo_url: str | None
    is_main: bool


class StoreProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    sku: str | None
    price: Decimal
    currency: str = CURRENCY
    is_active: bool
    sort_order: int
    category_id: int
    category_name: str
    subcategory_id: int | None
    subcategory_name: str | None
    total_stock: int
    main_photo: StorePhotoOut | None
    other_photos: list[StorePhotoOut]
    stock_items: list[StockItemOut]


class StoreProductList(BaseModel):
    total: int
    items: list[StoreProductOut]
