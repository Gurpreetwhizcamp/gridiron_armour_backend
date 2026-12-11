"""Creates the roles. Safe to run many times, it keeps your changes."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Grade, Role, Sport, UniformProductType, UniformType
from app.roles import DEFAULTS, USER_TYPES

SPORTS = ["American Football", "Basketball", "Soccer", "Baseball", "Volleyball", "Hockey", "Rugby"]
# (name, is_pack). The admin can add, edit and delete types with /uniform-types.
UNIFORM_TYPES = [("Pack", True), ("Game Uniform", False)]
# Kinds of product inside a uniform. The admin can add, edit and delete them with /uniform-product-types.
UNIFORM_PRODUCT_TYPES = ["T-Shirt", "Jersey", "Shorts", "Pant", "Jacket", "Socks", "Cap", "Bag"]
GRADES = ["Varsity", "Junior Varsity", "Freshman", "Sophomore", "8th Grade", "7th Grade",
          "6th Grade", "Middle School", "Youth", "Open"]


def slugify(name: str) -> str:
    return "-".join("".join(c if c.isalnum() else " " for c in name.lower()).split())


def seed(db: Session) -> None:
    for name in USER_TYPES.values():
        if not db.get(Role, name):
            db.add(Role(name=name, permissions=DEFAULTS.get(name, [])))
    for order, name in enumerate(SPORTS, start=1):
        if not db.scalar(select(Sport.id).where(Sport.slug == slugify(name))):
            db.add(Sport(name=name, slug=slugify(name), sort_order=order))
    for order, (name, is_pack) in enumerate(UNIFORM_TYPES, start=1):
        if not db.scalar(select(UniformType.id).where(UniformType.name == name)):
            db.add(UniformType(name=name, is_pack=is_pack, sort_order=order))
    for order, name in enumerate(UNIFORM_PRODUCT_TYPES, start=1):
        if not db.scalar(select(UniformProductType.id).where(UniformProductType.name == name)):
            db.add(UniformProductType(name=name, sort_order=order))
    db.flush()
    for order, name in enumerate(GRADES, start=1):
        if not db.scalar(select(Grade.id).where(Grade.name == name)):
            db.add(Grade(name=name, sort_order=order))
    db.commit()


if __name__ == "__main__":
    with SessionLocal() as session:
        seed(session)
    print("Roles, sports, uniform types, uniform product types and grades are ready.")
