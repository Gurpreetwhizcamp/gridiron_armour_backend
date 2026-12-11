"""sports, customizer artwork (previews, layers version), team logo / sponsor logo images

Revision ID: gia0005
Revises: gia0004
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0005"
down_revision = "gia0004"
branch_labels = None
depends_on = None

SPORTS = ["American Football", "Basketball", "Soccer", "Baseball", "Volleyball", "Hockey", "Rugby"]


def upgrade() -> None:
    sports = op.create_table(
        "sports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("slug", sa.String(60), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
    )
    op.bulk_insert(sports, [
        {"name": name, "slug": "-".join(name.lower().split()), "is_active": True, "sort_order": order}
        for order, name in enumerate(SPORTS, start=1)])

    with op.batch_alter_table("uniform_customizers") as batch:
        batch.add_column(sa.Column("sport_id", sa.Integer))
        batch.add_column(sa.Column("layers_version", sa.SmallInteger, nullable=False, server_default="1"))
        batch.add_column(sa.Column("preview_front", sa.String(100)))
        batch.add_column(sa.Column("preview_back", sa.String(100)))
        batch.create_foreign_key("fk_uniform_customizers_sport", "sports", ["sport_id"], ["id"])
        batch.create_index("ix_uniform_customizers_sport_id", ["sport_id"])

    op.create_table(
        "uniform_customizer_assets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("team_id", sa.Integer, sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploaded_by", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("original_name", sa.String(150), nullable=False),
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_uniform_customizer_assets_team_id", "uniform_customizer_assets", ["team_id"])


def downgrade() -> None:
    op.drop_table("uniform_customizer_assets")
    with op.batch_alter_table("uniform_customizers") as batch:
        batch.drop_index("ix_uniform_customizers_sport_id")
        batch.drop_constraint("fk_uniform_customizers_sport", type_="foreignkey")
        batch.drop_column("preview_back")
        batch.drop_column("preview_front")
        batch.drop_column("layers_version")
        batch.drop_column("sport_id")
    op.drop_table("sports")
