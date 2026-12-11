import os
import tempfile

os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "test-secret-key-" * 3)
os.environ.setdefault("UPLOAD_DIR", tempfile.mkdtemp())

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.seed import seed
from app.services import create_user

PASSWORD = "password123"
USERS = {"admin": "superadmin", "organizer": "organizer", "coach1": "coach",
         "coach2": "coach", "roster": "roster", "plain": "user"}


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as db:
        seed(db)
        for name, role in USERS.items():
            create_user(db, name, f"{name}@example.com", PASSWORD, role, is_verified=True)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def who(client, name):
    res = client.post("/auth/login", data={"username": f"{name}@example.com", "password": PASSWORD})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
JPG = b"\xff\xd8\xff" + b"0" * 100


import json


def category(client, name="Sleeves", subs=None, **extra):
    res = client.post("/store/categories", json={"category_name": name, "subcategories": subs or [], **extra},
                      headers=who(client, "admin"))
    assert res.status_code == 201, res.text
    return res.json()


def stock(*groups):
    """Each group = (colors, sizes, quantity): the quantity goes to every colour + size combination."""
    return json.dumps([{"colors": c, "sizes": z, "quantity": q} for c, z, q in groups])


def product(client, cid, sid=None, name="GIA Sleeve", main=True, others=0, **extra):
    data = {"name": name, "category_id": cid, "price": "49.99", **extra}
    if sid:
        data["subcategory_id"] = sid
    files = [("main_photo", ("main.png", PNG, "image/png"))] if main else []
    files += [("other_photos", (f"o{i}.jpg", JPG, "image/jpeg")) for i in range(others)]
    return client.post("/store/products", headers=who(client, "admin"), data=data, files=files or None)


def test_category_is_created_with_its_subcategories_in_one_call(client):
    cat = category(client, subs=["Adult sleeves", "  Youth sleeves "])
    assert cat["category_name"] == "Sleeves"
    assert [s["subcategory_name"] for s in cat["subcategories"]] == ["Adult sleeves", "Youth sleeves"]
    assert all(s["category_id"] == cat["id"] for s in cat["subcategories"])
    h = who(client, "admin")
    assert category(client, "Socks")["subcategories"] == []  # sub categories are optional
    assert client.post("/store/categories", json={"category_name": "Sleeves"}, headers=h).status_code == 409
    assert client.post("/store/categories", json={"category_name": "X", "subcategories": ["A", "a"]}, headers=h).status_code == 422
    assert client.post("/store/categories", json={}, headers=h).status_code == 422
    # nothing half created when the name is repeated
    res = client.post("/store/categories", json={"category_name": "Sleeves", "subcategories": ["New one"]}, headers=h)
    assert res.status_code == 409
    listing = client.get("/store/categories", headers=who(client, "coach1")).json()
    assert sorted(c["category_name"] for c in listing) == ["Sleeves", "Socks"]


def test_edit_category_changes_the_subcategory_list(client):
    h = who(client, "admin")
    cat = category(client, subs=["Adult sleeves", "Youth sleeves"])
    url = f"/store/categories/{cat['id']}"
    res = client.patch(url, json={"category_name": "Arm sleeves", "subcategories": ["Youth sleeves", "Kids", "Adult sleeves"]}, headers=h)
    body = res.json()
    assert body["category_name"] == "Arm sleeves"
    assert [s["subcategory_name"] for s in body["subcategories"]] == ["Youth sleeves", "Kids", "Adult sleeves"]
    ids = {s["subcategory_name"]: s["id"] for s in cat["subcategories"]}
    assert {s["subcategory_name"]: s["id"] for s in body["subcategories"]}["Adult sleeves"] == ids["Adult sleeves"]  # kept
    res = client.patch(url, json={"subcategories": ["Kids"]}, headers=h)  # the others are removed
    assert [s["subcategory_name"] for s in res.json()["subcategories"]] == ["Kids"]
    assert client.patch(url, json={"is_active": False}, headers=h).json()["subcategories"][0]["subcategory_name"] == "Kids"
    assert client.patch(url, json={}, headers=h).status_code == 422
    assert client.patch(url, json={"subcategories": None}, headers=h).status_code == 422
    assert client.patch(url, json={"subcategories": []}, headers=h).json()["subcategories"] == []


def test_subcategory_cannot_be_removed_while_products_use_it(client):
    h = who(client, "admin")
    cat = category(client, subs=["Adult sleeves", "Youth sleeves"])
    adult = cat["subcategories"][0]
    assert product(client, cat["id"], adult["id"]).status_code == 201
    res = client.patch(f"/store/categories/{cat['id']}", json={"subcategories": ["Youth sleeves"]}, headers=h)
    assert res.status_code == 409 and "Adult sleeves" in res.json()["message"]
    assert client.delete(f"/store/subcategories/{adult['id']}", headers=h).status_code == 409
    assert client.delete(f"/store/categories/{cat['id']}", headers=h).status_code == 409


def test_single_subcategory_calls_and_permissions(client):
    h = who(client, "admin")
    cat = category(client, subs=["Adult sleeves"])
    sid = cat["subcategories"][0]["id"]
    res = client.post(f"/store/categories/{cat['id']}/subcategories", json={"subcategory_name": "Youth sleeves"}, headers=h)
    assert res.status_code == 201 and res.json()["subcategory_name"] == "Youth sleeves"
    assert client.post(f"/store/categories/{cat['id']}/subcategories", json={"subcategory_name": "Youth sleeves"}, headers=h).status_code == 409
    assert client.patch(f"/store/subcategories/{sid}", json={"subcategory_name": "Adult"}, headers=h).json()["subcategory_name"] == "Adult"
    assert client.patch(f"/store/subcategories/{sid}", json={"is_active": False}, headers=h).json()["is_active"] is False
    coach = who(client, "coach1")
    assert [s["subcategory_name"] for s in client.get(f"/store/categories/{cat['id']}/subcategories", headers=coach).json()] == ["Youth sleeves"]
    assert client.post("/store/categories", json={"category_name": "X"}, headers=coach).status_code == 403
    assert client.patch(f"/store/categories/{cat['id']}", json={"category_name": "X"}, headers=coach).status_code == 403
    assert client.delete(f"/store/categories/{cat['id']}", headers=coach).status_code == 403
    assert client.post("/store/products", headers=coach, data={"name": "X", "category_id": cat["id"], "price": "1"}).status_code == 403
    assert client.get("/store/categories").status_code == 401
    assert client.delete(f"/store/subcategories/{sid}", headers=h).status_code == 200
    assert client.delete(f"/store/categories/{cat['id']}", headers=h).status_code == 200


def test_product_is_created_in_one_call_with_main_photo_other_photos_and_stock(client):
    cat = category(client, subs=["Adult sleeves"])
    sid = cat["subcategories"][0]["id"]
    res = product(client, cat["id"], sid, others=2, description="Fits well",
                  stock_items=stock((["Red", "Blue"], ["M", "L"], 10), (["Green"], ["S"], 5)))
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["sku"] == f"GIA-{body['id']:05d}"                      # SKU is made by the code
    assert (body["category_name"], body["subcategory_name"], body["price"], body["currency"]) == ("Sleeves", "Adult sleeves", "49.99", "USD")
    assert body["is_active"] is True
    assert body["total_stock"] == 45 and len(body["stock_items"]) == 5      # 2 colours x 2 sizes + 1
    assert {(s["color"], s["size"]): s["quantity"] for s in body["stock_items"]}[("Blue", "L")] == 10
    assert body["main_photo"]["is_main"] is True and body["main_photo"]["photo_url"].endswith(".png")
    assert len(body["other_photos"]) == 2 and not any(p["is_main"] for p in body["other_photos"])
    # only other photos: the first one becomes the main photo
    only_others = product(client, cat["id"], name="Two", main=False, others=2).json()
    assert only_others["main_photo"]["photo_url"].endswith(".jpg") and len(only_others["other_photos"]) == 1
    # no photos and no stock are fine
    bare = product(client, cat["id"], name="Three", main=False).json()
    assert bare["main_photo"] is None and bare["other_photos"] == [] and bare["total_stock"] == 0
    # a SKU sent by the client is ignored: the code makes it
    assert product(client, cat["id"], name="Four", sku="MINE").json()["sku"].startswith("GIA-")


def test_stock_groups_are_added_together_and_checked(client):
    cat = category(client)
    same = product(client, cat["id"], stock_items=stock((["Red"], ["M"], 3), (["red", "Blue"], ["m"], 4)))
    rows = {(s["color"], s["size"]): s["quantity"] for s in same.json()["stock_items"]}
    assert rows == {("Red", "M"): 7, ("Blue", "m"): 4}
    for bad in ("not json", '{"colors": ["Red"]}', stock(([], ["M"], 1)), stock((["Red"], [], 1)),
                stock((["Red"], ["M"], -1)), stock(([" "], ["M"], 1)), '[{"color": "Red", "size": "M", "quantity": 1}]'):
        assert product(client, cat["id"], name="S", stock_items=bad).status_code == 422, bad
    assert product(client, cat["id"], name="Ok", stock_items="[]").status_code == 201


def test_product_validation(client):
    cat, other = category(client), category(client, "Socks", subs=["Crew"])
    assert product(client, 9999).status_code == 404
    assert product(client, cat["id"], other["subcategories"][0]["id"]).status_code == 422
    assert product(client, cat["id"], price="-1").status_code == 422
    assert client.post("/store/products", headers=who(client, "admin"), data={"name": "X", "category_id": cat["id"]}).status_code == 422  # price required
    bad = client.post("/store/products", headers=who(client, "admin"), data={"name": "X", "category_id": cat["id"], "price": "1"},
                      files={"other_photos": ("p.txt", b"hello", "text/plain")})
    assert bad.status_code == 400
    bad = client.post("/store/products", headers=who(client, "admin"), data={"name": "X", "category_id": cat["id"], "price": "1"},
                      files={"main_photo": ("p.txt", b"hello", "text/plain")})
    assert bad.status_code == 400
    names = [p["name"] for p in client.get("/store/products", headers=who(client, "admin")).json()["items"]]
    assert names == []  # nothing half created


def test_store_product_list_filter_and_search(client):
    cat = category(client, subs=["Adult sleeves", "Youth sleeves"])
    s1, s2 = (s["id"] for s in cat["subcategories"])
    first = product(client, cat["id"], s1, "Camo Sleeve", stock_items=stock((["Green"], ["M"], 4))).json()
    product(client, cat["id"], s2, "Kids Sleeve", main=False)
    coach = who(client, "coach1")
    everything = client.get("/store/products", headers=coach).json()
    assert everything["total"] == 2 and everything["items"][0]["main_photo"]["photo_url"]
    assert everything["items"][0]["total_stock"] == 4 and everything["items"][0]["currency"] == "USD"
    assert client.get(f"/store/products?subcategory_id={s1}", headers=coach).json()["total"] == 1
    assert client.get(f"/store/products?category_id={cat['id']}", headers=coach).json()["total"] == 2
    assert client.get(f"/store/products?search={first['sku'].lower()}", headers=coach).json()["total"] == 1
    page = client.get("/store/products?limit=1&offset=1", headers=coach).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    assert client.get("/store/products/9999", headers=coach).status_code == 404
    assert client.get("/store/products").status_code == 401


def test_edit_product_main_photo_other_photos_stock_and_category(client):
    h = who(client, "admin")
    cat, other = category(client, subs=["Adult sleeves"]), category(client, "Socks")
    sid = cat["subcategories"][0]["id"]
    created = product(client, cat["id"], sid, others=1, stock_items=stock((["Red"], ["M"], 10))).json()
    pid, sku = created["id"], created["sku"]
    url = f"/store/products/{pid}"
    old_main, second = created["main_photo"]["id"], created["other_photos"][0]["id"]
    # an existing photo becomes the main one, the old main stays as a normal photo
    body = client.patch(url, headers=h, data={"main_photo_id": second}).json()
    assert body["main_photo"]["id"] == second and [p["id"] for p in body["other_photos"]] == [old_main]
    assert client.patch(url, headers=h, data={"main_photo_id": 99999}).status_code == 404
    # a new main_photo file replaces the main photo (the old main photo is deleted)
    body = client.patch(url, headers=h, files={"main_photo": ("n.png", PNG, "image/png")}).json()
    assert body["main_photo"]["id"] not in (old_main, second) and body["main_photo"]["photo_url"].endswith(".png")
    assert [p["id"] for p in body["other_photos"]] == [old_main]
    assert client.patch(url, headers=h, data={"main_photo_id": old_main},
                        files={"main_photo": ("n.png", PNG, "image/png")}).status_code == 422
    # other photos are added, the main photo stays
    kept = client.patch(url, headers=h, files=[("other_photos", ("a.png", PNG, "image/png")),
                                                ("other_photos", ("b.jpg", JPG, "image/jpeg"))]).json()
    assert kept["main_photo"]["id"] == body["main_photo"]["id"] and len(kept["other_photos"]) == 3
    # deleting the main photo promotes another one
    main_id = kept["main_photo"]["id"]
    assert client.delete(f"{url}/photos/{main_id}", headers=h).status_code == 200
    assert client.delete(f"{url}/photos/{main_id}", headers=h).status_code == 404
    after = client.get(url, headers=h).json()
    assert after["main_photo"] is not None and after["main_photo"]["id"] != main_id and len(after["other_photos"]) == 2
    # stock is replaced by the list you send
    body = client.patch(url, headers=h, data={"stock_items": stock((["Red", "Blue"], ["L"], 4))}).json()
    assert body["total_stock"] == 8 and sorted((s["color"], s["size"]) for s in body["stock_items"]) == [("Blue", "L"), ("Red", "L")]
    assert client.patch(url, headers=h, data={"stock_items": "[]"}).json()["total_stock"] == 0
    # fields: the SKU never changes by itself
    body = client.patch(url, headers=h, data={"name": "Pro", "price": "59.5", "is_active": "false"}).json()
    assert (body["name"], body["price"], body["sku"], body["is_active"]) == ("Pro", "59.50", sku, False)
    moved = client.patch(url, headers=h, data={"category_id": other["id"]}).json()
    assert moved["category_name"] == "Socks" and moved["subcategory_id"] is None
    assert client.patch(url, headers=h).status_code == 422
    assert client.get("/store/products", headers=who(client, "coach1")).json()["total"] == 0
    assert client.get("/store/products?include_inactive=true", headers=h).json()["total"] == 1
    assert client.delete(url, headers=h).status_code == 200
    assert client.get(url, headers=h).status_code == 404


def test_stock_has_its_own_json_api(client):
    h = who(client, "admin")
    pid = product(client, category(client)["id"], main=False).json()["id"]
    url = f"/store/products/{pid}/stock"
    res = client.put(url, headers=h, json=[{"colors": ["Red", "Blue"], "sizes": ["M", "L"], "quantity": 10},
                                           {"colors": ["Green"], "sizes": ["S"], "quantity": 5}])
    assert res.status_code == 200, res.text
    assert res.json()["total_stock"] == 45 and len(res.json()["stock_items"]) == 5
    coach = who(client, "coach1")
    assert client.get(url, headers=coach).json()["total_stock"] == 45
    assert client.get(f"/store/products/{pid}", headers=coach).json()["total_stock"] == 45
    # the list is the full stock: other rows are removed
    res = client.put(url, headers=h, json=[{"colours": ["Red"], "sizes": ["M"], "quantity": 2}])
    assert res.json()["total_stock"] == 2 and len(res.json()["stock_items"]) == 1
    assert client.put(url, headers=h, json=[{"colors": [], "sizes": ["M"], "quantity": 2}]).status_code == 422
    assert client.put(url, headers=h, json=[{"colors": ["Red"], "sizes": ["M"], "quantity": -1}]).status_code == 422
    assert client.put(url, headers=coach, json=[]).status_code == 403
    assert client.put("/store/products/9999/stock", headers=h, json=[]).status_code == 404
    assert client.put(url, headers=h, json=[]).json() == {"total_stock": 0, "stock_items": []}
