"""grades table (dropdown), teams.grade_id, one team name per coach per grade

Revision ID: gia0008
Revises: gia0007

Old teams have a free-text `grade`. Every different text becomes a row in `grades`
and the team is linked to it, then the text column is removed.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0008"
down_revision = "gia0007"
branch_labels = None
depends_on = None

GRADES = ["Varsity", "Junior Varsity", "Freshman", "Sophomore", "8th Grade", "7th Grade",
          "6th Grade", "Middle School", "Youth", "Open"]


def upgrade() -> None:
    connection = op.get_bind()

    grades = op.create_table(
        "grades",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
    )
    op.bulk_insert(grades, [{"name": name, "is_active": True, "sort_order": order}
                            for order, name in enumerate(GRADES, start=1)])

    op.add_column("teams", sa.Column("grade_id", sa.Integer))

    teams = sa.table("teams", sa.column("id", sa.Integer), sa.column("creator_id", sa.Integer),
                     sa.column("team_name", sa.String), sa.column("grade", sa.String),
                     sa.column("grade_id", sa.Integer))
    grade_rows = sa.table("grades", sa.column("id", sa.Integer), sa.column("name", sa.String),
                          sa.column("sort_order", sa.SmallInteger))

    # free-text grades of existing teams -> rows of the grades table
    ids = {name.lower(): gid for gid, name in connection.execute(sa.select(grade_rows.c.id, grade_rows.c.name))}
    order = len(GRADES)
    old = connection.execute(sa.select(teams.c.id, teams.c.creator_id, teams.c.team_name, teams.c.grade)).all()
    linked: list[tuple[int, int, int, str]] = []  # team id, creator, grade id, lower(team name)
    for team_id, creator_id, team_name, text in old:
        text = (text or "").strip()
        if not text:
            continue
        key = text.lower()
        if key not in ids:
            order += 1
            connection.execute(grade_rows.insert().values(name=text[:50], sort_order=order))
            ids[key] = connection.execute(sa.select(grade_rows.c.id).where(grade_rows.c.name == text[:50])).scalar_one()
        connection.execute(teams.update().where(teams.c.id == team_id).values(grade_id=ids[key]))
        linked.append((team_id, creator_id, ids[key], team_name.strip().lower()))

    # the new unique rule cannot be added while two teams of one coach already clash
    seen: dict[tuple, int] = {}
    for team_id, creator_id, grade_id, name in linked:
        if (creator_id, grade_id, name) in seen:
            raise RuntimeError(
                f"Teams {seen[(creator_id, grade_id, name)]} and {team_id} have the same coach, grade and "
                "name. Rename one of them, then run the migration again.")
        seen[(creator_id, grade_id, name)] = team_id

    with op.batch_alter_table("teams") as batch:
        batch.create_index("ix_teams_grade_id", ["grade_id"])
        batch.create_foreign_key("fk_teams_grade", "grades", ["grade_id"], ["id"])
        batch.create_unique_constraint("uq_teams_creator_grade_name", ["creator_id", "grade_id", "team_name"])
        batch.drop_column("grade")


def downgrade() -> None:
    connection = op.get_bind()
    op.add_column("teams", sa.Column("grade", sa.String(30)))
    teams = sa.table("teams", sa.column("id", sa.Integer), sa.column("grade", sa.String),
                     sa.column("grade_id", sa.Integer))
    grade_rows = sa.table("grades", sa.column("id", sa.Integer), sa.column("name", sa.String))
    for grade_id, name in connection.execute(sa.select(grade_rows.c.id, grade_rows.c.name)).all():
        connection.execute(teams.update().where(teams.c.grade_id == grade_id).values(grade=name[:30]))
    with op.batch_alter_table("teams") as batch:
        batch.drop_constraint("uq_teams_creator_grade_name", type_="unique")
        batch.drop_constraint("fk_teams_grade", type_="foreignkey")
        batch.drop_index("ix_teams_grade_id")
        batch.drop_column("grade_id")
    op.drop_table("grades")
