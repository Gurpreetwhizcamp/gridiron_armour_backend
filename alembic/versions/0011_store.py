"""store categories, sub categories, store products and their photos

Revision ID: gia0011
Revises: gia0010
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0011"
down_revision = "gia0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "store_categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "store_subcategories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("store_categories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("category_id", "name", name="uq_store_subcategories_name"),
    )
    op.create_index("ix_store_subcategories_category_id", "store_subcategories", ["category_id"])
    op.create_table(
        "store_products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("store_categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("subcategory_id", sa.Integer, sa.ForeignKey("store_subcategories.id", ondelete="RESTRICT")),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("sku", sa.String(50), unique=True),
        sa.Column("price", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("stock", sa.Integer, nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_store_products_category_id", "store_products", ["category_id"])
    op.create_index("ix_store_products_subcategory_id", "store_products", ["subcategory_id"])
    op.create_index("ix_store_products_name", "store_products", ["name"])
    op.create_table(
        "store_product_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_product_id", sa.Integer, sa.ForeignKey("store_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_store_product_photos_store_product_id", "store_product_photos", ["store_product_id"])


def downgrade() -> None:
    op.drop_table("store_product_photos")
    op.drop_table("store_products")
    op.drop_table("store_subcategories")
    op.drop_table("store_categories")
