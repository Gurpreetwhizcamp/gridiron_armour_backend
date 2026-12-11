import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-123456"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Role
from app.seed import seed
from app.services import create_user

PASSWORD = "password123"


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        seed(db)
        for name in ("superadmin", "coach"):
            role = db.scalar(select(Role).where(Role.name == name))
            create_user(db, name, f"{name}@example.com", PASSWORD, role)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def auth(client, name):
    res = client.post("/auth/login", data={"username": f"{name}@example.com", "password": PASSWORD})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def role_id(client, name):
    roles = client.get("/roles", headers=auth(client, "superadmin")).json()
    return next(r["id"] for r in roles if r["name"] == name)


def test_superadmin_has_all_permissions(client):
    headers = auth(client, "superadmin")
    me = client.get("/auth/me", headers=headers).json()
    everything = client.get("/permissions", headers=headers).json()
    assert len(me["permissions"]) == len(everything)


def test_coach_is_blocked(client):
    assert client.get("/users", headers=auth(client, "coach")).status_code == 403
    assert client.get("/users").status_code == 401


def test_permission_change_applies_immediately(client):
    coach = auth(client, "coach")
    url = f"/roles/{role_id(client, 'coach')}/permissions"
    res = client.put(url, json={"permissions": ["user.view"]}, headers=auth(client, "superadmin"))
    assert res.status_code == 200
    assert client.get("/users", headers=coach).status_code == 200


def test_cannot_make_yourself_superadmin(client):
    url = f"/roles/{role_id(client, 'coach')}/permissions"
    client.put(url, json={"permissions": ["user.update"]}, headers=auth(client, "superadmin"))
    coach = auth(client, "coach")
    me = client.get("/auth/me", headers=coach).json()
    res = client.patch(f"/users/{me['id']}", json={"role_id": role_id(client, "superadmin")}, headers=coach)
    assert res.status_code == 403


def test_last_superadmin_is_protected(client):
    headers = auth(client, "superadmin")
    me = client.get("/auth/me", headers=headers).json()
    assert client.delete(f"/users/{me['id']}", headers=headers).status_code == 400


def test_register_gets_default_role(client):
    res = client.post("/auth/register", json={
        "name": "New", "email": "new@example.com", "password": PASSWORD, "role_id": 1})
    assert res.json()["role"] == "user"
