from datetime import datetime
from typing import Optional

from decimal import Decimal

from sqlalchemy import JSON, Boolean, ForeignKey, Numeric, SmallInteger, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.storage import ASSETS, DESIGNS, PRODUCTS, SPORTS, STORE, upload_url


class Role(Base):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(30), primary_key=True)
    permissions: Mapped[list] = mapped_column(JSON, default=list)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # empty for social-only
    role: Mapped[str] = mapped_column(ForeignKey("roles.name"))
    is_active: Mapped[bool] = mapped_column(default=True)
    is_verified: Mapped[bool] = mapped_column(default=False)
    verification_sent_at: Mapped[datetime | None]
    reset_sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    social_accounts: Mapped[list["SocialAccount"]] = relationship(
        back_populates="user", cascade="all, delete-orphan")
    profile: Mapped[Optional["UserProfile"]] = relationship(cascade="all, delete-orphan")


class UserProfile(Base):
    """Extra details, one row per user. Login data stays in users."""

    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    photo: Mapped[str | None] = mapped_column(String(100))  # file name only
    country_code: Mapped[str | None] = mapped_column(String(5))  # +91
    phone_number: Mapped[str | None] = mapped_column(String(15))
    address_line1: Mapped[str | None] = mapped_column(String(255))
    address_line2: Mapped[str | None] = mapped_column(String(255))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(2))  # IN, US
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class SocialAccount(Base):
    __tablename__ = "social_accounts"
    __table_args__ = (UniqueConstraint("provider", "provider_user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))  # google, apple, giu
    provider_user_id: Mapped[str] = mapped_column(String(255))

    user: Mapped[User] = relationship(back_populates="social_accounts")


class RevokedToken(Base):
    """Tokens that were logged out. Rows are removed after the token expires."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(32), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)


class Grade(Base):
    """Dropdown list for the team form. Rows are added by seed / migration."""

    __tablename__ = "grades"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        # one coach cannot have the same team name twice in the same grade
        UniqueConstraint("creator_id", "grade_id", "team_name", name="uq_teams_creator_grade_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)  # from the login token
    team_code: Mapped[str] = mapped_column(String(8), unique=True)  # coach shares it with players
    team_name: Mapped[str] = mapped_column(String(150))
    state: Mapped[str | None] = mapped_column(String(100))
    conference: Mapped[str | None] = mapped_column(String(100))
    district: Mapped[str | None] = mapped_column(String(100))
    school: Mapped[str | None] = mapped_column(String(150))
    grade_id: Mapped[int | None] = mapped_column(ForeignKey("grades.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    grade: Mapped[Optional["Grade"]] = relationship(lazy="joined")
    assets: Mapped[list["CustomizerAsset"]] = relationship(
        back_populates="team", cascade="all, delete-orphan", order_by="CustomizerAsset.id")
    players: Mapped[list["Player"]] = relationship(
        back_populates="team", cascade="all, delete-orphan", order_by="Player.jersey_number")
    uniform_customizers: Mapped[list["UniformCustomizer"]] = relationship(
        back_populates="team", cascade="all, delete-orphan", order_by="UniformCustomizer.id")

    @property
    def grade_name(self) -> str | None:
        return self.grade.name if self.grade else None

    @property
    def player_count(self) -> int:
        return len(self.players)

    @property
    def verified_count(self) -> int:
        return sum(1 for p in self.players if p.is_verified)

    @property
    def uniforms(self) -> list["UniformCustomizer"]:
        return self.uniform_customizers


class Player(Base):
    """A roster entry. This is not a login account."""

    __tablename__ = "players"
    __table_args__ = (
        UniqueConstraint("team_id", "jersey_number", name="uq_players_team_jersey"),
        UniqueConstraint("team_id", "user_id", name="uq_players_team_user"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    jersey_number: Mapped[int] = mapped_column(SmallInteger)
    jersey_size: Mapped[str] = mapped_column(String(10))
    pant_size: Mapped[str] = mapped_column(String(10))
    sock_size: Mapped[str] = mapped_column(String(10))
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # 0 / 1
    verified_at: Mapped[datetime | None]
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # player's login
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    team: Mapped[Team] = relationship(back_populates="players")
    user: Mapped[User | None] = relationship()

    @property
    def is_claimed(self) -> bool:
        return self.user_id is not None

    @property
    def claimed_by_name(self) -> str | None:
        return self.user.full_name if self.user else None


class UniformCustomizer(Base):
    """One uniform customization of a team (Home, Away ...): colors, layers JSON and
    front/back previews. Sizes and numbers come from the players."""

    __tablename__ = "uniform_customizers"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    creator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    design_name: Mapped[str] = mapped_column(String(100))
    jersey_color: Mapped[str | None] = mapped_column(String(30))
    pant_color: Mapped[str | None] = mapped_column(String(30))
    sock_color: Mapped[str | None] = mapped_column(String(30))
    number_color: Mapped[str | None] = mapped_column(String(30))
    sport_id: Mapped[int | None] = mapped_column(ForeignKey("sports.id"), index=True)
    # The customizer's layers JSON, stored exactly as the app sends it (object or list).
    customization: Mapped[dict | list] = mapped_column(JSON, default=dict)
    layers_version: Mapped[int] = mapped_column(SmallInteger, default=1)  # app's JSON format version
    preview_front: Mapped[str | None] = mapped_column(String(100))  # file names in uploads/designs
    preview_back: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    team: Mapped[Team] = relationship(back_populates="uniform_customizers")
    sport: Mapped[Optional["Sport"]] = relationship(lazy="joined")

    @property
    def sport_name(self) -> str | None:
        return self.sport.name if self.sport else None

    @property
    def preview_front_url(self) -> str | None:
        return upload_url(DESIGNS, self.preview_front)

    @property
    def preview_back_url(self) -> str | None:
        return upload_url(DESIGNS, self.preview_back)


class Sport(Base):
    """Managed by admin. A uniform customization belongs to one sport."""

    __tablename__ = "sports"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    photo: Mapped[str | None] = mapped_column(String(100))  # file name in uploads/sports
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)

    uniforms: Mapped[list["SportUniform"]] = relationship(
        back_populates="sport", cascade="all, delete-orphan", order_by="SportUniform.sort_order, SportUniform.id")

    @property
    def photo_url(self) -> str | None:
        return upload_url(SPORTS, self.photo)


class UniformType(Base):
    """Kind of sports uniform (Pack, Game Uniform ...). Managed by the admin.
    A "pack" is a full kit (t-shirt, pant, bag ...) made of many products, each with a front and a back photo.
    Any other type has ONE product with 4 photos: home front / back and away front / back."""

    __tablename__ = "uniform_types"

    id: Mapped[int] = mapped_column(primary_key=True)  # this number is what sport_uniforms stores
    name: Mapped[str] = mapped_column(String(50), unique=True)
    is_pack: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class UniformProductType(Base):
    """Kind of product inside a uniform (T-Shirt, Pant, Bag ...). Managed by the admin.
    A uniform product stores the number (id) of its type as uniform_product_type_id."""

    __tablename__ = "uniform_product_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class SportUniform(Base):
    """A uniform of a sport: uniform_name + uniform type + sport. Created by the admin.
    A pack also has a main photo (uniform_pack_main_photo).
    Sport -> sport_uniforms -> sport_uniform_items -> sport_uniform_item_photos."""

    __tablename__ = "sport_uniforms"
    __table_args__ = (UniqueConstraint("sport_id", "uniform_name", name="uq_sport_uniforms_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sport_id: Mapped[int] = mapped_column(ForeignKey("sports.id", ondelete="CASCADE"), index=True)
    uniform_type_id: Mapped[int] = mapped_column(ForeignKey("uniform_types.id", ondelete="RESTRICT"), index=True)
    uniform_name: Mapped[str] = mapped_column(String(100))
    uniform_pack_main_photo: Mapped[Optional[str]] = mapped_column(String(100))  # file name in uploads/products, packs only
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    sport: Mapped[Sport] = relationship(back_populates="uniforms")
    uniform_type: Mapped[UniformType] = relationship(lazy="joined")
    items: Mapped[list["SportUniformItem"]] = relationship(
        back_populates="uniform", cascade="all, delete-orphan",
        order_by="SportUniformItem.sort_order, SportUniformItem.id")

    @property
    def uniform_type_name(self) -> str:
        return self.uniform_type.name

    @property
    def is_pack(self) -> bool:
        return self.uniform_type.is_pack

    @property
    def uniform_pack_main_photo_url(self) -> str | None:
        return upload_url(PRODUCTS, self.uniform_pack_main_photo)

    # Not a pack (Jersey, Pants, Socks ...): home 2 photos + away 2 photos, shown on the uniform itself.
    # They are null for a pack (a pack has its photos inside every product).
    def _single_photo(self, name: str) -> str | None:
        if self.is_pack or not self.items:
            return None
        return getattr(self.items[0], name)

    @property
    def home_front_photo_url(self) -> str | None:
        return self._single_photo("home_front_photo_url")

    @property
    def home_back_photo_url(self) -> str | None:
        return self._single_photo("home_back_photo_url")

    @property
    def away_front_photo_url(self) -> str | None:
        return self._single_photo("away_front_photo_url")

    @property
    def away_back_photo_url(self) -> str | None:
        return self._single_photo("away_back_photo_url")


class SportUniformItem(Base):
    """A product inside a uniform. A pack has many (t-shirt, pant, bag ...), any other type has one."""

    __tablename__ = "sport_uniform_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    sport_uniform_id: Mapped[int] = mapped_column(ForeignKey("sport_uniforms.id", ondelete="CASCADE"), index=True)
    product_name: Mapped[str] = mapped_column(String(100))  # sent / shown as uniform_product_name
    uniform_product_type_id: Mapped[Optional[int]] = mapped_column(  # a pack product has one; a not-pack product may not
        ForeignKey("uniform_product_types.id", ondelete="RESTRICT"), index=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    uniform: Mapped[SportUniform] = relationship(back_populates="items")
    uniform_product_type: Mapped[Optional[UniformProductType]] = relationship(lazy="joined")
    photos: Mapped[list["SportUniformItemPhoto"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", order_by="SportUniformItemPhoto.id")

    @property
    def uniform_product_name(self) -> str:
        return self.product_name

    @property
    def uniform_product_type_name(self) -> str | None:
        return self.uniform_product_type.name if self.uniform_product_type else None

    def photo(self, variant: str, view: str) -> Optional["SportUniformItemPhoto"]:
        return next((p for p in self.photos if p.variant == variant and p.view == view), None)

    def _url(self, variant: str, view: str) -> str | None:
        photo = self.photo(variant, view)
        return photo.photo_url if photo else None

    # pack item: front + back
    @property
    def front_photo_url(self) -> str | None:
        return self._url("default", "front")

    @property
    def back_photo_url(self) -> str | None:
        return self._url("default", "back")

    # item of any other type: home / away, front / back
    @property
    def home_front_photo_url(self) -> str | None:
        return self._url("home", "front")

    @property
    def home_back_photo_url(self) -> str | None:
        return self._url("home", "back")

    @property
    def away_front_photo_url(self) -> str | None:
        return self._url("away", "front")

    @property
    def away_back_photo_url(self) -> str | None:
        return self._url("away", "back")


class SportUniformItemPhoto(Base):
    """One photo of an item. variant: default (pack item), home or away. view: front or back."""

    __tablename__ = "sport_uniform_item_photos"
    __table_args__ = (UniqueConstraint("sport_uniform_item_id", "variant", "view", name="uq_sport_uniform_item_photo"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sport_uniform_item_id: Mapped[int] = mapped_column(
        ForeignKey("sport_uniform_items.id", ondelete="CASCADE"), index=True)
    variant: Mapped[str] = mapped_column(String(10))  # default, home, away
    view: Mapped[str] = mapped_column(String(10))  # front, back
    file_name: Mapped[str] = mapped_column(String(100))  # file name in uploads/products
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    item: Mapped[SportUniformItem] = relationship(back_populates="photos")

    @property
    def photo_url(self) -> str | None:
        return upload_url(PRODUCTS, self.file_name)


class CustomizerAsset(Base):
    """A logo or sponsor logo uploaded by a team. Layers in the customizer JSON can point to it."""

    __tablename__ = "uniform_customizer_assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20))  # logo, sponsor
    original_name: Mapped[str] = mapped_column(String(150))
    file_name: Mapped[str] = mapped_column(String(100))  # file name in uploads/assets
    size_bytes: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    team: Mapped[Team] = relationship(back_populates="assets")

    @property
    def file_url(self) -> str | None:
        return upload_url(ASSETS, self.file_name)


# ---------- store: categories, sub categories and store products (not the same as sport products) ----------

class StoreCategory(Base):
    """A category of the store (Sleeves, Footwear ...). Managed by admin."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    subcategories: Mapped[list["StoreSubcategory"]] = relationship(
        back_populates="category", cascade="all, delete-orphan",
        order_by="StoreSubcategory.sort_order, StoreSubcategory.id")

    @property
    def category_name(self) -> str:
        return self.name


class StoreSubcategory(Base):
    """A sub category inside one category (Sleeves -> Adult sleeves)."""

    __tablename__ = "sub_categories"
    __table_args__ = (UniqueConstraint("category_id", "name", name="uq_store_subcategories_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(default=True)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    category: Mapped[StoreCategory] = relationship(back_populates="subcategories")

    @property
    def subcategory_name(self) -> str:
        return self.name


class StoreProduct(Base):
    """A product sold in the store. Belongs to a category and (optionally) a sub category.
    Stock is kept per colour and size (store_product_stocks); total_stock is the sum of it."""

    __tablename__ = "store_products"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    subcategory_id: Mapped[int | None] = mapped_column(
        ForeignKey("sub_categories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(150), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    sku: Mapped[str | None] = mapped_column(String(50), unique=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    is_active: Mapped[bool] = mapped_column(default=True)  # "Live on store"
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    category: Mapped[StoreCategory] = relationship()
    subcategory: Mapped[StoreSubcategory | None] = relationship()
    photos: Mapped[list["StoreProductPhoto"]] = relationship(
        back_populates="product", cascade="all, delete-orphan",
        order_by="StoreProductPhoto.sort_order, StoreProductPhoto.id")
    stock_items: Mapped[list["StoreProductStock"]] = relationship(
        back_populates="product", cascade="all, delete-orphan",
        order_by="StoreProductStock.color, StoreProductStock.size, StoreProductStock.id")

    @property
    def category_name(self) -> str:
        return self.category.name

    @property
    def subcategory_name(self) -> str | None:
        return self.subcategory.name if self.subcategory else None

    @property
    def total_stock(self) -> int:
        return sum(item.quantity for item in self.stock_items)

    @property
    def main_photo(self) -> "StoreProductPhoto | None":
        return next((p for p in self.photos if p.is_main), self.photos[0] if self.photos else None)

    @property
    def other_photos(self) -> list["StoreProductPhoto"]:
        main = self.main_photo
        return [p for p in self.photos if p is not main]


class StoreProductPhoto(Base):
    """Photos of a store product. Exactly one of them is the main photo (shown in the store)."""

    __tablename__ = "store_product_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_product_id: Mapped[int] = mapped_column(ForeignKey("store_products.id", ondelete="CASCADE"), index=True)
    file_name: Mapped[str] = mapped_column(String(100))  # file name in uploads/store
    is_main: Mapped[bool] = mapped_column(default=False)
    sort_order: Mapped[int] = mapped_column(SmallInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    product: Mapped[StoreProduct] = relationship(back_populates="photos")

    @property
    def photo_url(self) -> str | None:
        return upload_url(STORE, self.file_name)


class StoreProductStock(Base):
    """Quantity of one colour + size combination of a store product."""

    __tablename__ = "store_product_stocks"
    __table_args__ = (UniqueConstraint("store_product_id", "color", "size", name="uq_store_product_stock"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store_product_id: Mapped[int] = mapped_column(ForeignKey("store_products.id", ondelete="CASCADE"), index=True)
    color: Mapped[str] = mapped_column(String(40))
    size: Mapped[str] = mapped_column(String(20))
    quantity: Mapped[int] = mapped_column(default=0)

    product: Mapped[StoreProduct] = relationship(back_populates="stock_items")
