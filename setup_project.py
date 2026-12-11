"""Run by setup.bat. Creates .env, the database, tables, roles and superadmin."""
import secrets
import subprocess
import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import quote

ENV = Path(".env")


def create_env() -> None:
    if ENV.exists():
        print("Using your existing .env file.")
        return
    user = input("MySQL username [root]: ").strip() or "root"
    password = getpass("MySQL password (typing stays hidden): ")
    values = {
        "DATABASE_URL": f"mysql+pymysql://{quote(user, safe='')}:{quote(password, safe='')}"
                        "@localhost:3306/gia_auth_db",
        "SECRET_KEY": secrets.token_hex(32),
    }
    lines = []
    for line in Path(".env.example").read_text(encoding="utf-8").splitlines():
        key = line.split("=")[0]
        lines.append(f"{key}={values[key]}" if key in values else line)
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(".env created.")


def create_database() -> None:
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import SQLAlchemyError

    from app.config import settings

    url = make_url(settings.DATABASE_URL)
    try:
        with create_engine(url.set(database="")).connect() as connection:
            connection.execute(text(f"CREATE DATABASE IF NOT EXISTS `{url.database}` CHARACTER SET utf8mb4"))
    except SQLAlchemyError as error:
        raise SystemExit(f"\nCannot connect to MySQL: {error.orig if hasattr(error, 'orig') else error}\n"
                         "Check MySQL is running and the password is right. "
                         "Then delete the .env file and run setup.bat again.")
    print(f"Database {url.database} is ready.")


def create_tables_and_admin() -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)

    from sqlalchemy import select

    from app.create_superadmin import main as create_superadmin
    from app.database import SessionLocal
    from app.models import User
    from app.roles import SUPERADMIN
    from app.seed import seed

    with SessionLocal() as db:
        seed(db)
        has_admin = db.scalar(select(User.id).where(User.role == SUPERADMIN).limit(1))
    if not has_admin:
        print("\nCreate your superadmin account:")
        create_superadmin()


if __name__ == "__main__":
    create_env()
    create_database()
    create_tables_and_admin()
