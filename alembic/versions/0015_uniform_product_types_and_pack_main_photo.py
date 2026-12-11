"""uniform product types (uniform_product_type_id) + pack main photo

Revision ID: gia0015
Revises: gia0014

Changes
  uniform_product_types                   NEW table: T-Shirt, Pant, Bag ... (managed with /uniform-product-types)
  sport_uniform_items.uniform_product_type_id   NEW column (FK), replaces the free text column product_type
  sport_uniforms.uniform_pack_main_photo  NEW column: file name of the main photo of a pack (uploads/products)

Old data is kept: every different old product_type text (ignoring upper / lower case) becomes a row in
uniform_product_types and the items point to it. Then product_type is dropped.
Packs that already exist have no main photo (NULL) until the admin sends one with PATCH /uniforms/{id}.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0015"
down_revision = "gia0014"
branch_labels = None
depends_on = None

FK_NAME = "fk_sport_uniform_items_product_type"


def upgrade() -> None:
    op.create_table(
        "uniform_product_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.add_column("sport_uniforms", sa.Column("uniform_pack_main_photo", sa.String(100), nullable=True))
    op.add_column("sport_uniform_items", sa.Column("uniform_product_type_id", sa.Integer, nullable=True))

    bind = op.get_bind()
    ids: dict[str, int] = {}  # lower case old text -> id of the new row
    old_values = bind.execute(sa.text("SELECT DISTINCT product_type FROM sport_uniform_items ORDER BY product_type")).scalars().all()
    for value in old_values:
        text = (value or "").strip() or "Other"
        key = text.lower()
        if key not in ids:
            bind.execute(sa.text("INSERT INTO uniform_product_types (name, is_active, sort_order) VALUES (:n, :a, :o)"),
                         {"n": text, "a": True, "o": len(ids) + 1})
            ids[key] = bind.execute(sa.text("SELECT id FROM uniform_product_types WHERE name = :n"), {"n": text}).scalar_one()
    for value in old_values:
        text = (value or "").strip() or "Other"
        bind.execute(sa.text("UPDATE sport_uniform_items SET uniform_product_type_id = :t WHERE product_type = :v"),
                     {"t": ids[text.lower()], "v": value})

    with op.batch_alter_table("sport_uniform_items") as batch:
        batch.alter_column("uniform_product_type_id", existing_type=sa.Integer, nullable=False)
        batch.create_index("ix_sport_uniform_items_uniform_product_type_id", ["uniform_product_type_id"])
        batch.create_foreign_key(FK_NAME, "uniform_product_types", ["uniform_product_type_id"], ["id"], ondelete="RESTRICT")
        batch.drop_column("product_type")


def downgrade() -> None:
    op.add_column("sport_uniform_items", sa.Column("product_type", sa.String(50), nullable=True))
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE sport_uniform_items SET product_type = "
                         "(SELECT name FROM uniform_product_types WHERE uniform_product_types.id = "
                         "sport_uniform_items.uniform_product_type_id)"))
    with op.batch_alter_table("sport_uniform_items") as batch:
        batch.alter_column("product_type", existing_type=sa.String(50), nullable=False)
        batch.drop_constraint(FK_NAME, type_="foreignkey")
        batch.drop_index("ix_sport_uniform_items_uniform_product_type_id")
        batch.drop_column("uniform_product_type_id")
    op.drop_column("sport_uniforms", "uniform_pack_main_photo")
    op.drop_table("uniform_product_types")
