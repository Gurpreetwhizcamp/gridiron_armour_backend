"""rename products -> sport_products and product_photos -> sport_product_photos

Revision ID: gia0010
Revises: gia0009

Sport -> sport_products -> sport_product_photos. Photos are now only home or away (the "view" column is
dropped; a variant can have many photos, their order is kept in sort_order).
The old tables are copied into the new ones (data is kept) and then dropped.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0010"
down_revision = "gia0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sport_products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_id", sa.Integer, sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sport_id", "product_name", name="uq_sport_products_name"),
    )
    op.create_index("ix_sport_products_sport_id", "sport_products", ["sport_id"])

    op.create_table(
        "sport_product_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_product_id", sa.Integer, sa.ForeignKey("sport_products.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("variant", sa.String(10), nullable=False),  # home, away
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sport_product_photos_sport_product_id", "sport_product_photos", ["sport_product_id"])

    op.execute("INSERT INTO sport_products (id, sport_id, product_name, is_active, sort_order, created_at, updated_at) "
               "SELECT id, sport_id, product_name, is_active, sort_order, created_at, updated_at FROM products")
    op.execute("INSERT INTO sport_product_photos (id, sport_product_id, variant, file_name, sort_order, created_at) "
               "SELECT id, product_id, variant, file_name, sort_order, created_at FROM product_photos")

    op.drop_table("product_photos")
    op.drop_table("products")


def downgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_id", sa.Integer, sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sport_id", "product_name", name="uq_products_sport_name"),
    )
    op.create_index("ix_products_sport_id", "products", ["sport_id"])
    op.create_table(
        "product_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant", sa.String(10), nullable=False),
        sa.Column("view", sa.String(30), nullable=False, server_default="front"),
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_product_photos_product_id", "product_photos", ["product_id"])
    op.execute("INSERT INTO products (id, sport_id, product_name, is_active, sort_order, created_at, updated_at) "
               "SELECT id, sport_id, product_name, is_active, sort_order, created_at, updated_at FROM sport_products")
    op.execute("INSERT INTO product_photos (id, product_id, variant, file_name, sort_order, created_at) "
               "SELECT id, sport_product_id, variant, file_name, sort_order, created_at FROM sport_product_photos")
    op.drop_table("sport_product_photos")
    op.drop_table("sport_products")
