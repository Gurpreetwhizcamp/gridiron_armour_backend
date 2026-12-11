"""uniform types + sport uniforms (replaces sport_products / sport_product_photos)

Revision ID: gia0014
Revises: gia0013

New tables
  uniform_types               Pack, Game Uniform ... (is_pack = full kit with many products)
  sport_uniforms              uniform_name + uniform_type_id + sport_id
  sport_uniform_items         products of a uniform: product_name, product_type
  sport_uniform_item_photos   photo of an item: variant (default / home / away) + view (front / back)

Old data is kept: every old sport product becomes a "Game Uniform" with one item. Its first two home photos
become home front / back and its first two away photos become away front / back (extra photos are dropped,
their files stay in uploads/products). Then sport_product_photos and sport_products are dropped.
"""
import sqlalchemy as sa
from alembic import op

revision = "gia0014"
down_revision = "gia0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "uniform_types",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(50), nullable=False, unique=True),
        sa.Column("is_pack", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "sport_uniforms",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_id", sa.Integer, sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uniform_type_id", sa.Integer, sa.ForeignKey("uniform_types.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("uniform_name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sport_id", "uniform_name", name="uq_sport_uniforms_name"),
    )
    op.create_index("ix_sport_uniforms_sport_id", "sport_uniforms", ["sport_id"])
    op.create_index("ix_sport_uniforms_uniform_type_id", "sport_uniforms", ["uniform_type_id"])
    op.create_table(
        "sport_uniform_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_uniform_id", sa.Integer, sa.ForeignKey("sport_uniforms.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("product_name", sa.String(100), nullable=False),
        sa.Column("product_type", sa.String(50), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sport_uniform_items_sport_uniform_id", "sport_uniform_items", ["sport_uniform_id"])
    op.create_table(
        "sport_uniform_item_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_uniform_item_id", sa.Integer, sa.ForeignKey("sport_uniform_items.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("variant", sa.String(10), nullable=False),  # default, home, away
        sa.Column("view", sa.String(10), nullable=False),     # front, back
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sport_uniform_item_id", "variant", "view", name="uq_sport_uniform_item_photo"),
    )
    op.create_index("ix_sport_uniform_item_photos_item_id", "sport_uniform_item_photos", ["sport_uniform_item_id"])

    bind = op.get_bind()
    for order, (name, is_pack) in enumerate([("Pack", True), ("Game Uniform", False)], start=1):
        bind.execute(sa.text("INSERT INTO uniform_types (name, is_pack, is_active, sort_order) "
                             "VALUES (:n, :p, :a, :o)"), {"n": name, "p": is_pack, "a": True, "o": order})
    game_id = bind.execute(sa.text("SELECT id FROM uniform_types WHERE name = 'Game Uniform'")).scalar_one()

    # copy the old data (same ids for the uniform and its single item)
    for p in bind.execute(sa.text("SELECT id, sport_id, product_name, is_active, sort_order, created_at, updated_at "
                                  "FROM sport_products ORDER BY id")).mappings().all():
        bind.execute(sa.text(
            "INSERT INTO sport_uniforms (id, sport_id, uniform_type_id, uniform_name, is_active, sort_order, "
            "created_at, updated_at) VALUES (:id, :s, :t, :n, :a, :o, :c, :u)"),
            {"id": p["id"], "s": p["sport_id"], "t": game_id, "n": p["product_name"], "a": p["is_active"],
             "o": p["sort_order"], "c": p["created_at"], "u": p["updated_at"]})
        bind.execute(sa.text(
            "INSERT INTO sport_uniform_items (id, sport_uniform_id, product_name, product_type, sort_order, "
            "created_at, updated_at) VALUES (:id, :id, :n, :n, 0, :c, :u)"),
            {"id": p["id"], "n": p["product_name"], "c": p["created_at"], "u": p["updated_at"]})
        for variant in ("home", "away"):
            photos = bind.execute(sa.text(
                "SELECT file_name, created_at FROM sport_product_photos WHERE sport_product_id = :p "
                "AND variant = :v ORDER BY sort_order, id"), {"p": p["id"], "v": variant}).mappings().all()
            for view, photo in zip(("front", "back"), photos):
                bind.execute(sa.text(
                    "INSERT INTO sport_uniform_item_photos (sport_uniform_item_id, variant, view, file_name, "
                    "created_at) VALUES (:i, :v, :w, :f, :c)"),
                    {"i": p["id"], "v": variant, "w": view, "f": photo["file_name"], "c": photo["created_at"]})

    op.drop_table("sport_product_photos")
    op.drop_table("sport_products")


def downgrade() -> None:
    op.create_table(
        "sport_products",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_id", sa.Integer, sa.ForeignKey("sports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_name", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("sport_id", "product_name", name="uq_sport_products_name"),
    )
    op.create_index("ix_sport_products_sport_id", "sport_products", ["sport_id"])
    op.create_table(
        "sport_product_photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport_product_id", sa.Integer, sa.ForeignKey("sport_products.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("variant", sa.String(10), nullable=False),
        sa.Column("file_name", sa.String(100), nullable=False),
        sa.Column("sort_order", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_sport_product_photos_sport_product_id", "sport_product_photos", ["sport_product_id"])

    # every item becomes a product (the uniform's name is used when two items of one sport share a name);
    # pack photos (default) are saved as home photos
    bind = op.get_bind()
    items = bind.execute(sa.text(
        "SELECT i.id, u.sport_id, u.uniform_name, i.product_name, u.is_active, i.sort_order FROM sport_uniform_items i "
        "JOIN sport_uniforms u ON u.id = i.sport_uniform_id ORDER BY i.id")).mappings().all()
    used = set()
    for item in items:
        name = item["product_name"]
        if (item["sport_id"], name) in used:
            name = f"{item['uniform_name']} - {name}"[:100]
        used.add((item["sport_id"], name))
        bind.execute(sa.text("INSERT INTO sport_products (id, sport_id, product_name, is_active, sort_order) "
                             "VALUES (:id, :s, :n, :a, :o)"),
                     {"id": item["id"], "s": item["sport_id"], "n": name, "a": item["is_active"],
                      "o": item["sort_order"]})
    bind.execute(sa.text(
        "INSERT INTO sport_product_photos (sport_product_id, variant, file_name, sort_order, created_at) "
        "SELECT sport_uniform_item_id, CASE WHEN variant = 'default' THEN 'home' ELSE variant END, file_name, "
        "CASE WHEN view = 'front' THEN 0 ELSE 1 END, created_at FROM sport_uniform_item_photos"))

    op.drop_table("sport_uniform_item_photos")
    op.drop_table("sport_uniform_items")
    op.drop_table("sport_uniforms")
    op.drop_table("uniform_types")
