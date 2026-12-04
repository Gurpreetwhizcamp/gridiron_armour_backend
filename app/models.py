from sqlalchemy import String, Integer, Boolean, ForeignKey, Numeric, Text, DateTime, UniqueConstraint, JSON
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.core.database import Base

class Role(Base):
    __tablename__="roles"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    name: Mapped[str]=mapped_column(String(50), unique=True)
class Permission(Base):
    __tablename__="permissions"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    code: Mapped[str]=mapped_column(String(100), unique=True)
class RolePermission(Base):
    __tablename__="role_permissions"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    role_id: Mapped[int]=mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    permission_id: Mapped[int]=mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"))
    __table_args__=(UniqueConstraint("role_id","permission_id"),)
class User(Base):
    __tablename__="users"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    full_name: Mapped[str]=mapped_column(String(150))
    username: Mapped[str]=mapped_column(String(80), unique=True, index=True)
    email: Mapped[str]=mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str]=mapped_column(String(255))
    role_id: Mapped[int]=mapped_column(ForeignKey("roles.id"))
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
    created_at: Mapped[object]=mapped_column(DateTime(timezone=True), server_default=func.now())

class Team(Base):
    __tablename__="teams"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    coach_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    team_name: Mapped[str]=mapped_column(String(150))
    team_code: Mapped[str]=mapped_column(String(40), unique=True, index=True)
    state: Mapped[str|None]=mapped_column(String(80), nullable=True)
    conference: Mapped[str|None]=mapped_column(String(100), nullable=True)
    district: Mapped[str|None]=mapped_column(String(100), nullable=True)
    school: Mapped[str|None]=mapped_column(String(150), nullable=True)
    grade: Mapped[str|None]=mapped_column(String(40), nullable=True)
class Player(Base):
    __tablename__="players"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    team_id: Mapped[int]=mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    first_name: Mapped[str]=mapped_column(String(80))
    last_name: Mapped[str]=mapped_column(String(80))
    jersey_number: Mapped[str|None]=mapped_column(String(10), nullable=True)
    jersey_size: Mapped[str|None]=mapped_column(String(30), nullable=True)
    pant_size: Mapped[str|None]=mapped_column(String(30), nullable=True)
    sock_size: Mapped[str|None]=mapped_column(String(30), nullable=True)
    verification_status: Mapped[str]=mapped_column(String(30), default="Pending")
    requested_changes: Mapped[str|None]=mapped_column(Text, nullable=True)

class Color(Base):
    __tablename__="colors"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    name: Mapped[str]=mapped_column(String(60), unique=True)
    hex_code: Mapped[str]=mapped_column(String(7))
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
class Size(Base):
    __tablename__="sizes"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    group_name: Mapped[str]=mapped_column(String(30))
    name: Mapped[str]=mapped_column(String(30))
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
    __table_args__=(UniqueConstraint("group_name","name"),)
class Category(Base):
    __tablename__="categories"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    name: Mapped[str]=mapped_column(String(100), unique=True)
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
class Product(Base):
    __tablename__="products"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    category_id: Mapped[int|None]=mapped_column(ForeignKey("categories.id"), nullable=True)
    name: Mapped[str]=mapped_column(String(180), index=True)
    description: Mapped[str|None]=mapped_column(Text, nullable=True)
    status: Mapped[bool]=mapped_column(Boolean, default=True)
class ProductImage(Base):
    __tablename__="product_images"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    product_id: Mapped[int]=mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    image_url: Mapped[str]=mapped_column(String(500))
    image_type: Mapped[str]=mapped_column(String(20))
    display_order: Mapped[int]=mapped_column(Integer, default=0)
class ProductColor(Base):
    __tablename__="product_colors"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    product_id: Mapped[int]=mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    color_id: Mapped[int]=mapped_column(ForeignKey("colors.id"))
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
    __table_args__=(UniqueConstraint("product_id","color_id"),)
class ProductColorImage(Base):
    __tablename__="product_color_images"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    product_color_id: Mapped[int]=mapped_column(ForeignKey("product_colors.id", ondelete="CASCADE"), index=True)
    image_url: Mapped[str]=mapped_column(String(500))
    image_type: Mapped[str]=mapped_column(String(20), default="additional")
    display_order: Mapped[int]=mapped_column(Integer, default=0)
class ProductVariant(Base):
    __tablename__="product_variants"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    product_id: Mapped[int]=mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    product_color_id: Mapped[int]=mapped_column(ForeignKey("product_colors.id", ondelete="CASCADE"), index=True)
    size_id: Mapped[int]=mapped_column(ForeignKey("sizes.id"))
    sku: Mapped[str]=mapped_column(String(100), unique=True)
    price: Mapped[float]=mapped_column(Numeric(10,2))
    stock_quantity: Mapped[int]=mapped_column(Integer, default=0)
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
    __table_args__=(UniqueConstraint("product_id","product_color_id","size_id"),)
class TeamCuratedProduct(Base):
    __tablename__="team_curated_products"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    team_id: Mapped[int]=mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    product_id: Mapped[int]=mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    __table_args__=(UniqueConstraint("team_id","product_id"),)
class UniformAttribute(Base):
    __tablename__="uniform_attributes"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    uniform_type: Mapped[str]=mapped_column(String(30))
    attribute_name: Mapped[str]=mapped_column(String(80))
    options: Mapped[dict]=mapped_column(JSON)
    is_active: Mapped[bool]=mapped_column(Boolean, default=True)
class UniformDesign(Base):
    __tablename__="uniform_designs"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    team_id: Mapped[int]=mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    uniform_type: Mapped[str]=mapped_column(String(30))
    home_away: Mapped[str]=mapped_column(String(10))
    design_data: Mapped[dict]=mapped_column(JSON)
class Cart(Base):
    __tablename__="carts"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str]=mapped_column(String(20), default="active")
class CartItem(Base):
    __tablename__="cart_items"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    cart_id: Mapped[int]=mapped_column(ForeignKey("carts.id", ondelete="CASCADE"), index=True)
    item_type: Mapped[str]=mapped_column(String(20))
    variant_id: Mapped[int|None]=mapped_column(ForeignKey("product_variants.id"), nullable=True)
    uniform_type: Mapped[str|None]=mapped_column(String(30), nullable=True)
    home_away: Mapped[str|None]=mapped_column(String(10), nullable=True)
    team_id: Mapped[int|None]=mapped_column(ForeignKey("teams.id"), nullable=True)
    design_id: Mapped[int|None]=mapped_column(ForeignKey("uniform_designs.id"), nullable=True)
    player_ids: Mapped[list|None]=mapped_column(JSON, nullable=True)
    quantity: Mapped[int]=mapped_column(Integer, default=1)
    unit_price: Mapped[float]=mapped_column(Numeric(10,2))
class Order(Base):
    __tablename__="orders"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str]=mapped_column(String(30), default="Pending")
    subtotal: Mapped[float]=mapped_column(Numeric(10,2))
    total: Mapped[float]=mapped_column(Numeric(10,2))
    shipping_name: Mapped[str]=mapped_column(String(150))
    shipping_email: Mapped[str]=mapped_column(String(255))
    shipping_address: Mapped[str]=mapped_column(String(500))
class OrderItem(Base):
    __tablename__="order_items"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    order_id: Mapped[int]=mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    item_type: Mapped[str]=mapped_column(String(20))
    description_snapshot: Mapped[str]=mapped_column(String(500))
    quantity: Mapped[int]=mapped_column(Integer)
    unit_price: Mapped[float]=mapped_column(Numeric(10,2))
    line_total: Mapped[float]=mapped_column(Numeric(10,2))
class Payment(Base):
    __tablename__="payments"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    order_id: Mapped[int]=mapped_column(ForeignKey("orders.id"), index=True)
    provider: Mapped[str]=mapped_column(String(30), default="mock")
    provider_reference: Mapped[str|None]=mapped_column(String(180), nullable=True)
    status: Mapped[str]=mapped_column(String(30), default="Pending")
class Notification(Base):
    __tablename__="notifications"
    id: Mapped[int]=mapped_column(Integer, primary_key=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str]=mapped_column(String(180))
    message: Mapped[str]=mapped_column(Text)
    is_read: Mapped[bool]=mapped_column(Boolean, default=False)
