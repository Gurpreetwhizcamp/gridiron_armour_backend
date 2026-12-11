"""rename store tables: store_categories -> categories, store_subcategories -> sub_categories,
store_product_stock -> store_product_stocks

Revision ID: gia0013
Revises: gia0012

The data and the links between the tables are kept (a rename does not change them).
"""
from alembic import op

revision = "gia0013"
down_revision = "gia0012"
branch_labels = None
depends_on = None

RENAMES = [("store_categories", "categories"),
           ("store_subcategories", "sub_categories"),
           ("store_product_stock", "store_product_stocks")]


def upgrade() -> None:
    for old, new in RENAMES:
        op.rename_table(old, new)


def downgrade() -> None:
    for old, new in reversed(RENAMES):
        op.rename_table(new, old)
