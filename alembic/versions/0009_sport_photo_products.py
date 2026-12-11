"""sport photo, products of a sport, product photos (home / away, front / back, any more)

Revision ID: gia0009
Revises: gia0008
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0009"
down_revision = "gia0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sports", sa.Column("photo", sa.String(100)))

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
        sa.Column("variant", sa.String(10), nullable=False),   # home, away
        sa.Column("view", sa.String(30), nullable=False),      # front, back, side ...
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_product_photos_product_id", "product_photos", ["product_id"])


def downgrade() -> None:
    op.drop_table("product_photos")
    op.drop_table("products")
    op.drop_column("sports", "photo")
