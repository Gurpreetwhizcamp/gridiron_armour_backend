"""uniform_product_type_id can be empty (a not-pack uniform has one product without a product type)

Revision ID: gia0016
Revises: gia0015
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0016"
down_revision = "gia0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sport_uniform_items") as batch:
        batch.alter_column("uniform_product_type_id", existing_type=sa.Integer, nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    first = bind.execute(sa.text("SELECT id FROM uniform_product_types ORDER BY id LIMIT 1")).scalar()
    if first is None:
        bind.execute(sa.text("INSERT INTO uniform_product_types (name, is_active, sort_order) VALUES ('Other', 1, 0)"))
        first = bind.execute(sa.text("SELECT id FROM uniform_product_types WHERE name = 'Other'")).scalar_one()
    bind.execute(sa.text("UPDATE sport_uniform_items SET uniform_product_type_id = :t WHERE uniform_product_type_id IS NULL"),
                 {"t": first})
    with op.batch_alter_table("sport_uniform_items") as batch:
        batch.alter_column("uniform_product_type_id", existing_type=sa.Integer, nullable=False)
