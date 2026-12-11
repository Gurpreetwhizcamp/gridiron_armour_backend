"""team code, player verification and player login link

Revision ID: gia0006
Revises: gia0005
"""
import secrets

import sqlalchemy as sa
from alembic import op

revision = "gia0006"
down_revision = "gia0005"
branch_labels = None
depends_on = None

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # same as app/team_code.py


def upgrade() -> None:
    connection = op.get_bind()

    # teams.team_code: add empty, fill the teams that already exist, then make it unique
    op.add_column("teams", sa.Column("team_code", sa.String(8)))
    teams = sa.table("teams", sa.column("id", sa.Integer), sa.column("team_code", sa.String))
    used: set[str] = set()
    for (team_id,) in connection.execute(sa.select(teams.c.id)).all():
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        while code in used:
            code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        used.add(code)
        connection.execute(teams.update().where(teams.c.id == team_id).values(team_code=code))
    with op.batch_alter_table("teams") as batch:
        batch.alter_column("team_code", existing_type=sa.String(8), nullable=False)
        batch.create_unique_constraint("uq_teams_team_code", ["team_code"])

    op.add_column("players", sa.Column("is_verified", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("players", sa.Column("verified_at", sa.DateTime))
    with op.batch_alter_table("players") as batch:
        batch.add_column(sa.Column("user_id", sa.Integer))
        batch.create_foreign_key("fk_players_user_id", "users", ["user_id"], ["id"], ondelete="SET NULL")
        batch.create_unique_constraint("uq_players_team_user", ["team_id", "user_id"])

    # roster role may enter a team code
    roles = sa.table("roles", sa.column("name", sa.String), sa.column("permissions", sa.JSON))
    row = connection.execute(sa.select(roles.c.permissions).where(roles.c.name == "roster")).first()
    if row is not None and "team.join" not in (row[0] or []):
        connection.execute(roles.update().where(roles.c.name == "roster")
                           .values(permissions=sorted({*(row[0] or []), "team.join"})))


def downgrade() -> None:
    with op.batch_alter_table("players") as batch:
        batch.drop_constraint("uq_players_team_user", type_="unique")
        batch.drop_constraint("fk_players_user_id", type_="foreignkey")
        batch.drop_column("user_id")
        batch.drop_column("verified_at")
        batch.drop_column("is_verified")
    with op.batch_alter_table("teams") as batch:
        batch.drop_constraint("uq_teams_team_code", type_="unique")
        batch.drop_column("team_code")
