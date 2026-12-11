"""store products: main photo, stock by colour and size (replaces the single stock number)

Revision ID: gia0012
Revises: gia0011

- store_product_photos.is_main: the main photo of a product (the first photo of every old product becomes main)
- store_product_stock: quantity per colour + size. Total stock is now the sum of these rows, so the old
  store_products.stock column is removed.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0012"
down_revision = "gia0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("store_product_photos", sa.Column("is_main", sa.Boolean, nullable=False, server_default=sa.false()))
    op.execute(
        "UPDATE store_product_photos SET is_main = true WHERE id IN ("
        "SELECT first_id FROM (SELECT MIN(id) AS first_id FROM store_product_photos GROUP BY store_product_id) AS firsts)")

    op.create_table(
        "store_product_stock",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_product_id", sa.Integer, sa.ForeignKey("store_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("color", sa.String(40), nullable=False),
        sa.Column("size", sa.String(20), nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("store_product_id", "color", "size", name="uq_store_product_stock"),
    )
    op.create_index("ix_store_product_stock_store_product_id", "store_product_stock", ["store_product_id"])

    op.drop_column("store_products", "stock")


def downgrade() -> None:
    op.add_column("store_products", sa.Column("stock", sa.Integer, nullable=False, server_default="0"))
    op.execute("UPDATE store_products SET stock = COALESCE("
               "(SELECT SUM(quantity) FROM store_product_stock WHERE store_product_id = store_products.id), 0)")
    op.drop_table("store_product_stock")
    op.drop_column("store_product_photos", "is_main")
