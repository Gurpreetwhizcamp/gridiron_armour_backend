"""rename uniform_designs -> uniform_customizers and design_assets -> uniform_customizer_assets

Revision ID: gia0007
Revises: gia0006

A database that was created before the rename still has the old table names, so they are
renamed here (data is kept). A fresh database already has the new names from 0004 / 0005,
so nothing happens there.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0007"
down_revision = "gia0006"
branch_labels = None
depends_on = None

RENAMES = [("uniform_designs", "uniform_customizers"),
           ("design_assets", "uniform_customizer_assets")]


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for old, new in RENAMES:
        if old in tables and new not in tables:
            op.rename_table(old, new)


def downgrade() -> None:
    pass  # 0004 / 0005 now create the new names, so there is nothing to undo
