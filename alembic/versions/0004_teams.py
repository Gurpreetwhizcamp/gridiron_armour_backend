"""teams, players, uniform customizers

Revision ID: gia0004
Revises: gia0003
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0004"
down_revision = "gia0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("creator_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("team_name", sa.String(150), nullable=False),
        sa.Column("state", sa.String(100)),
        sa.Column("conference", sa.String(100)),
        sa.Column("district", sa.String(100)),
        sa.Column("school", sa.String(150)),
        sa.Column("grade", sa.String(30)),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_teams_creator_id", "teams", ["creator_id"])

    op.create_table(
        "players",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("team_id", sa.Integer, sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("jersey_number", sa.SmallInteger, nullable=False),
        sa.Column("jersey_size", sa.String(10), nullable=False),
        sa.Column("pant_size", sa.String(10), nullable=False),
        sa.Column("sock_size", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("team_id", "jersey_number", name="uq_players_team_jersey"),
    )
    op.create_index("ix_players_team_id", "players", ["team_id"])

    op.create_table(
        "uniform_customizers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("team_id", sa.Integer, sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("creator_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("design_name", sa.String(100), nullable=False),
        sa.Column("jersey_color", sa.String(30)),
        sa.Column("pant_color", sa.String(30)),
        sa.Column("sock_color", sa.String(30)),
        sa.Column("number_color", sa.String(30)),
        sa.Column("customization", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_uniform_customizers_team_id", "uniform_customizers", ["team_id"])

    # Existing databases: the coach role was seeded without team.manage, so a coach
    # could not create a team. Add that one permission; nothing else is changed.
    roles = sa.table("roles", sa.column("name", sa.String), sa.column("permissions", sa.JSON))
    connection = op.get_bind()
    row = connection.execute(sa.select(roles.c.permissions).where(roles.c.name == "coach")).first()
    if row is not None and "team.manage" not in (row[0] or []):
        connection.execute(
            roles.update().where(roles.c.name == "coach")
            .values(permissions=sorted({*(row[0] or []), "team.manage"})))


def downgrade() -> None:
    op.drop_table("uniform_customizers")
    op.drop_table("players")
    op.drop_table("teams")
