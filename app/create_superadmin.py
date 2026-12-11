from getpass import getpass

from fastapi import HTTPException
from pydantic import ValidationError

from app.database import SessionLocal
from app.roles import SUPERADMIN
from app.schemas import RegisterIn
from app.seed import seed
from app.services import create_user


def main() -> None:
    try:
        data = RegisterIn(full_name=input("Full name: "), email=input("Email: "),
                          password=getpass("Password (min 8): "), user_type=4)
    except ValidationError as error:
        raise SystemExit(str(error))

    with SessionLocal() as db:
        seed(db)
        try:
            create_user(db, data.full_name, data.email, data.password, SUPERADMIN, is_verified=True)
        except HTTPException as error:
            raise SystemExit(error.detail)
    print("Superadmin created.")


if __name__ == "__main__":
    main()
