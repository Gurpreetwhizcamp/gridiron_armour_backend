"""user profile and password reset

Revision ID: gia0002
Revises: gia0001
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0002"
down_revision = "gia0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("reset_sent_at", sa.DateTime))
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("photo", sa.String(100)),
        sa.Column("country_code", sa.String(5)),
        sa.Column("phone_number", sa.String(15)),
        sa.Column("address_line1", sa.String(255)),
        sa.Column("address_line2", sa.String(255)),
        sa.Column("city", sa.String(100)),
        sa.Column("state", sa.String(100)),
        sa.Column("postal_code", sa.String(20)),
        sa.Column("country", sa.String(2)),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("user_profiles")
    op.drop_column("users", "reset_sent_at")
