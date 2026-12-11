import os
import tempfile

os.environ.update(DATABASE_URL="sqlite://", SECRET_KEY="test-secret-key-" * 3,
                  SMTP_HOST="", APP_BASE_URL="http://testserver",
                  UPLOAD_DIR=tempfile.mkdtemp())

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.roles import SUPERADMIN
from app.routers import auth as auth_router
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
        create_user(db, "Admin", "admin@example.com", PASSWORD, SUPERADMIN, is_verified=True)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def register(client, user_type=2, email="coach@example.com"):
    return client.post("/auth/register", json={
        "full_name": "Test Coach", "email": email, "password": PASSWORD, "user_type": user_type})


def login(client, email):
    return client.post("/auth/login", data={"username": email, "password": PASSWORD})


def headers(client, email):
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def test_register_verify_login(client, capsys):
    assert register(client).status_code == 201
    link = re.search(r"http://testserver\S+", capsys.readouterr().out).group()
    token = link.split("token=")[1]
    assert login(client, "coach@example.com").status_code == 403
    assert client.get(link).status_code == 200
    assert login(client, "coach@example.com").status_code == 403  # opening is not enough
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post("/auth/verify-email", data={"token": token}).status_code == 200
    assert login(client, "coach@example.com").status_code == 200


@pytest.mark.parametrize("user_type", [0, 1, 5, 99, "superadmin"])
def test_register_rejects_other_user_types(client, user_type):
    assert register(client, user_type).status_code == 422


def test_listing_hides_superadmin(client):
    register(client)
    users = client.get("/users", headers=headers(client, "admin@example.com")).json()
    assert [u["email"] for u in users] == ["coach@example.com"]


def test_social_login_removes_unverified_password(client, monkeypatch):
    register(client)
    monkeypatch.setattr(auth_router, "get_profile", lambda provider, token: {
        "id": "123", "email": "coach@example.com", "verified": True,
        "can_link": True, "full_name": "Real Owner"})
    body = {"provider": "google", "token": "x"}
    assert client.post("/auth/social-login", json=body).status_code == 200
    assert client.post("/auth/social-login", json=body).status_code == 200
    assert login(client, "coach@example.com").status_code == 401


def test_role_permissions_can_change(client):
    admin = headers(client, "admin@example.com")
    client.post("/users", headers=admin, json={
        "full_name": "C", "email": "c@example.com", "password": PASSWORD, "user_type": 2})
    coach = headers(client, "c@example.com")
    assert client.get("/users", headers=coach).status_code == 403
    client.put("/roles/coach", headers=admin, json={"permissions": ["user.view"]})
    assert client.get("/users", headers=coach).status_code == 200


def test_create_assign_delete_role(client):
    admin = headers(client, "admin@example.com")
    assert client.post("/roles", headers=admin, json={"name": "manager"}).status_code == 201
    user_id = register(client).json()["id"]
    res = client.patch(f"/users/{user_id}", headers=admin, json={"role": "manager"})
    assert res.json()["role"] == "manager"
    assert client.delete("/roles/manager", headers=admin).status_code == 409
    client.patch(f"/users/{user_id}", headers=admin, json={"user_type": 2})
    assert client.delete("/roles/manager", headers=admin).status_code == 200


def test_profile_update_and_photo(client):
    me = headers(client, "admin@example.com")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    res = client.patch("/profile", headers=me,
                       data={"full_name": "New Name", "country_code": "+91", "phone_number": "9876543210"},
                       files={"photo": ("a.png", png, "image/png")})
    assert res.status_code == 200 and res.json()["full_name"] == "New Name"
    url = res.json()["photo_url"]
    assert client.get(url).content == png

    res = client.patch("/profile", headers=me, data={"full_name": "Only Name"})
    assert res.json()["phone_number"] == "9876543210" and res.json()["photo_url"] == url

    bad = client.patch("/profile", headers=me, files={"photo": ("a.png", b"<html>", "image/png")})
    assert bad.status_code == 400
    assert client.delete("/profile/photo", headers=me).json()["photo_url"] is None


def test_address(client):
    me = headers(client, "admin@example.com")
    res = client.patch("/profile/address", headers=me, json={"city": "Mohali", "country": "IN"})
    assert res.status_code == 200 and res.json()["city"] == "Mohali"
    res = client.patch("/profile/address", headers=me, json={"city": None})
    assert res.json()["city"] is None and res.json()["country"] == "IN"


def test_forgot_password(client, capsys):
    old_session = headers(client, "admin@example.com")
    client.post("/auth/forgot-password", json={"email": "admin@example.com"})
    link = re.search(r"http://testserver\S+", capsys.readouterr().out).group()
    token = link.split("token=")[1]
    assert client.get(link).status_code == 200
    form = {"token": token, "new_password": "newpassword1", "confirm_password": "newpassword1"}
    assert client.post("/auth/reset-password", data=form).status_code == 200
    assert client.post("/auth/reset-password", data=form).status_code == 400  # one time only
    assert client.get("/profile", headers=old_session).status_code == 401
    assert login(client, "admin@example.com").status_code == 401


def test_change_password(client):
    me = headers(client, "admin@example.com")
    res = client.post("/profile/change-password", headers=me, json={
        "current_password": PASSWORD, "new_password": "newpassword1"})
    assert res.status_code == 200
    new = {"Authorization": f"Bearer {res.json()['access_token']}"}
    assert client.get("/profile", headers=new).status_code == 200
    assert client.get("/profile", headers=me).status_code == 401


def test_logout_only_this_device(client):
    phone = headers(client, "admin@example.com")
    laptop = headers(client, "admin@example.com")
    assert client.post("/auth/logout", headers=phone).status_code == 200
    assert client.get("/profile", headers=phone).status_code == 401
    assert client.post("/auth/logout", headers=phone).status_code == 401
    assert client.get("/profile", headers=laptop).status_code == 200


def test_me_returns_all_details(client):
    me = headers(client, "admin@example.com")
    client.patch("/profile", headers=me, data={"country_code": "+91", "phone_number": "9876543210"})
    client.patch("/profile/address", headers=me, json={"city": "Mohali"})
    data = client.get("/auth/me", headers=me).json()
    assert data["phone_number"] == "9876543210" and data["city"] == "Mohali"
    assert "photo_url" in data and "permissions" in data and "password_hash" not in data


def test_error_messages_have_one_format(client):
    res = client.get("/profile")
    assert res.json() == {"success": False, "message": "Please log in to continue.", "errors": []}
    res = client.post("/auth/register", json={})
    assert res.status_code == 422 and res.json()["message"] == "Full name is required."
    register(client)
    res = login(client, "coach@example.com")
    assert res.json()["message"] == "Please verify your email address before logging in."
