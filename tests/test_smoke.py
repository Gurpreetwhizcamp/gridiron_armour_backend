"""Smoke tests on in-memory SQLite (no MySQL / Stripe needed).  Run:  ENV=test pytest -q"""
import os

os.environ.update({"ENV": "test", "DATABASE_URL": "sqlite://", "JWT_SECRET": "test-secret",
                   "REQUIRE_EMAIL_VERIFICATION": "false"})

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app.core import database
from app.core.database import Base, SessionLocal, engine  # noqa: E402

# one shared in-memory connection for every session
database.engine.dispose()
from sqlalchemy import create_engine  # noqa: E402

test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
SessionLocal.configure(bind=test_engine)

from app.main import app  # noqa: E402
from scripts import seed  # noqa: E402


@pytest.fixture(scope="module")
def client():
    Base.metadata.create_all(test_engine)
    seed.main()
    with TestClient(app) as c:
        yield c


def _login(client, email, password, admin=False):
    path = "/api/v1/admin/auth/login" if admin else "/api/v1/auth/login"
    r = client.post(path, json={"identifier": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_admin_and_coach_flow(client):
    admin = _login(client, "admin@example.com", "ChangeMe123!", admin=True)
    assert client.get("/api/v1/admin/dashboard", headers=admin).status_code == 200

    # master data + product with default variant
    assert client.post("/api/v1/admin/colors", json={"name": "Red", "hex_code": "#FF0000"}, headers=admin).status_code == 201
    r = client.post("/api/v1/admin/products", headers=admin,
                    json={"name": "Water Bottle", "sku": "BOT-1", "price": "10.00", "stock": 5})
    assert r.status_code == 201, r.text
    variant_id = r.json()["variants"][0]["id"]

    # coach registers, logs in, creates team + player
    assert client.post("/api/v1/auth/register", json={"full_name": "Coach One", "email": "c1@example.com",
                                                      "password": "Passw0rd!"}).status_code == 201
    c1 = _login(client, "c1@example.com", "Passw0rd!")
    team = client.post("/api/v1/coach/teams", json={"team_name": "Tigers"}, headers=c1).json()
    p = client.post(f"/api/v1/coach/teams/{team['id']}/players", headers=c1,
                    json={"first_name": "A", "last_name": "B", "jersey_size": "M"})
    assert p.status_code == 201

    # another coach cannot see the first coach's team
    client.post("/api/v1/auth/register", json={"full_name": "Coach Two", "email": "c2@example.com", "password": "Passw0rd!"})
    c2 = _login(client, "c2@example.com", "Passw0rd!")
    assert client.get(f"/api/v1/coach/teams/{team['id']}", headers=c2).status_code == 404

    # coach cannot call admin APIs
    assert client.get("/api/v1/admin/dashboard", headers=c1).status_code == 403

    # cart: product line with stock validation
    assert client.post("/api/v1/cart/items/product", json={"product_variant_id": variant_id, "quantity": 99},
                       headers=c1).status_code == 400
    r = client.post("/api/v1/cart/items/product", json={"product_variant_id": variant_id, "quantity": 2}, headers=c1)
    assert r.status_code == 201 and str(r.json()["subtotal"]) in ("20.0", "20.00", "20")
