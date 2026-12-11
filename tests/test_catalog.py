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


def sport_id(client, name="Basketball"):
    sports = client.get("/sports", headers=who(client, "admin")).json()
    return next(s["id"] for s in sports if s["name"] == name)


def type_id(client, name="Pack"):
    types = client.get("/uniform-types", headers=who(client, "admin")).json()
    return next(t["id"] for t in types if t["name"] == name)


def ptype_id(client, name="T-Shirt"):
    types = client.get("/uniform-product-types?include_inactive=true", headers=who(client, "admin")).json()
    return next(t["id"] for t in types if t["name"] == name)


def png(field):
    return (field, (f"{field}.png", PNG, "image/png"))


def jpg(field):
    return (field, (f"{field}.jpg", JPG, "image/jpeg"))


PACK_PRODUCTS = (("Shirt", "T-Shirt"), ("Pant", "Pant"))


def pack_request(client, product=("Shirt", "T-Shirt"), main=True):
    """(data, files) of a Pack: main photo + the first item (name, type id, front, back)."""
    data, files = {}, [png("uniform_pack_main_photo")] if main else []
    if product:
        data = {"uniform_product_name": product[0], "uniform_product_type_id": ptype_id(client, product[1])}
        files += [png("front"), png("back")]
    return data, files


def game_request(client, product=("Jersey", "Jersey")):
    """(data, files) of a not-pack uniform: ONE product, home 2 photos + away 2 photos, no main photo."""
    data = {"uniform_product_name": product[0], "uniform_product_type_id": ptype_id(client, product[1])}
    return data, [png("home_front"), png("home_back"), jpg("away_front"), jpg("away_back")]


def post_uniform(client, sid, name, utype, data, files, **extra):
    return client.post(f"/sports/{sid}/uniforms", headers=who(client, "admin"), files=files or None,
                       data={"uniform_name": name, "uniform_type_id": type_id(client, utype), **data, **extra})


def new_pack(client, sid, name="Full Kit", products=PACK_PRODUCTS, **extra):
    """Pack with the main photo and the first item in one call; the other items are added one by one."""
    res = post_uniform(client, sid, name, "Pack", *pack_request(client, products[0]), **extra)
    assert res.status_code == 201, res.text
    uniform = res.json()
    for product_name, kind in products[1:]:
        add = client.post(f"/uniforms/{uniform['id']}/items", headers=who(client, "admin"), files=[png("front"), png("back")],
                          data={"uniform_product_name": product_name, "uniform_product_type_id": ptype_id(client, kind)})
        assert add.status_code == 201, add.text
    return client.get(f"/uniforms/{uniform['id']}", headers=who(client, "admin")).json()


def new_game(client, sid, name="Game Day", product=("Jersey", "Jersey"), utype="Game Uniform", **extra):
    res = post_uniform(client, sid, name, utype, *game_request(client, product), **extra)
    assert res.status_code == 201, res.text
    return res.json()


def count_files(folder):
    from pathlib import Path

    from app.config import settings
    return len(list((Path(settings.UPLOAD_DIR) / folder).glob("*")))


def test_sport_name_and_photo_are_created_and_updated_in_one_call(client):
    h = who(client, "admin")
    res = client.post("/sports", headers=h, data={"name": "Cricket"}, files={"photo": ("c.jpg", JPG, "image/jpeg")})
    assert res.status_code == 201, res.text
    sport = res.json()
    assert sport["name"] == "Cricket" and sport["slug"] == "cricket"
    assert sport["photo_url"].endswith(".jpg") and "/uploads/sports/" in sport["photo_url"]
    sid = sport["id"]

    # name only: the photo stays
    res = client.patch(f"/sports/{sid}", headers=h, data={"name": "Cricket 2"})
    assert res.json()["name"] == "Cricket 2" and res.json()["photo_url"] == sport["photo_url"]
    # photo only: replaced
    res = client.patch(f"/sports/{sid}", headers=h, files={"photo": ("c.png", PNG, "image/png")})
    assert res.json()["photo_url"].endswith(".png") and res.json()["name"] == "Cricket 2"
    # name and photo together
    res = client.patch(f"/sports/{sid}", headers=h, data={"name": "Cricket 3"}, files={"photo": ("c.jpg", JPG, "image/jpeg")})
    assert res.json()["name"] == "Cricket 3" and res.json()["photo_url"].endswith(".jpg")
    # remove the photo in the same API
    res = client.patch(f"/sports/{sid}", headers=h, data={"remove_photo": "true"})
    assert res.json()["photo_url"] is None
    assert client.patch(f"/sports/{sid}", headers=h).status_code == 422                       # nothing to change
    assert client.patch(f"/sports/{sid}", headers=h, data={"name": "  "}).status_code == 422   # empty name
    assert client.patch("/sports/9999", headers=h, data={"name": "X"}).status_code == 404
    assert client.delete(f"/sports/{sid}", headers=h).status_code == 200


def test_sport_without_photo_and_bad_input(client):
    h = who(client, "admin")
    res = client.post("/sports", headers=h, data={"name": "Ice Hockey", "sort_order": "20"})
    assert res.status_code == 201 and res.json()["photo_url"] is None and res.json()["slug"] == "ice-hockey"
    assert client.post("/sports", headers=h, data={"name": "Ice Hockey"}).status_code == 409
    assert client.post("/sports", headers=h, data={"name": "Squash"},
                       files={"photo": ("s.txt", b"hello", "text/plain")}).status_code == 400
    assert "Squash" not in [s["name"] for s in client.get("/sports", headers=h).json()]  # nothing half created
    assert client.post("/sports", headers=h, data={"name": " "}).status_code == 422
    assert client.post("/sports", headers=h, data={"name": "X", "slug": "Bad Slug"}).status_code == 422
    coach = who(client, "coach1")
    assert client.post("/sports", headers=coach, data={"name": "Squash"},
                       files={"photo": ("s.png", PNG, "image/png")}).status_code == 403
    sid = res.json()["id"]
    assert client.patch(f"/sports/{sid}", headers=coach, data={"name": "X"}).status_code == 403


def test_default_uniform_types_exist_and_admin_manages_them(client):
    h = who(client, "admin")
    types = client.get("/uniform-types", headers=h).json()
    assert [(t["name"], t["is_pack"]) for t in types] == [("Pack", True), ("Game Uniform", False)]
    assert types[0]["id"] == 1  # the number a uniform stores

    res = client.post("/uniform-types", headers=h, json={"name": "Practice", "is_pack": False, "sort_order": 5})
    assert res.status_code == 201 and res.json()["name"] == "Practice"
    tid = res.json()["id"]
    assert client.post("/uniform-types", headers=h, json={"name": "Practice"}).status_code == 409
    assert client.post("/uniform-types", headers=h, json={"name": "  "}).status_code == 422
    res = client.patch(f"/uniform-types/{tid}", headers=h, json={"name": "Practice Kit", "is_active": False})
    assert res.json()["name"] == "Practice Kit" and res.json()["is_active"] is False
    assert client.patch(f"/uniform-types/{tid}", headers=h, json={}).status_code == 422
    assert client.patch(f"/uniform-types/{tid}", headers=h, json={"name": "Pack"}).status_code == 409
    assert client.patch("/uniform-types/9999", headers=h, json={"name": "X"}).status_code == 404

    coach = who(client, "coach1")
    assert "Practice Kit" not in [t["name"] for t in client.get("/uniform-types", headers=coach).json()]  # inactive hidden
    assert "Practice Kit" in [t["name"] for t in client.get("/uniform-types?include_inactive=true", headers=h).json()]
    assert client.post("/uniform-types", headers=coach, json={"name": "X"}).status_code == 403
    assert client.patch(f"/uniform-types/{tid}", headers=coach, json={"name": "X"}).status_code == 403
    assert client.delete(f"/uniform-types/{tid}", headers=coach).status_code == 403
    assert client.get("/uniform-types").status_code == 401
    assert client.delete(f"/uniform-types/{tid}", headers=h).status_code == 200
    assert client.delete(f"/uniform-types/{tid}", headers=h).status_code == 404


def test_default_product_types_exist_and_admin_manages_them(client):
    h = who(client, "admin")
    names = [t["name"] for t in client.get("/uniform-product-types", headers=h).json()]
    assert "T-Shirt" in names and "Pant" in names and "Bag" in names

    res = client.post("/uniform-product-types", headers=h, json={"name": "Gloves", "sort_order": 50})
    assert res.status_code == 201 and res.json()["name"] == "Gloves"
    tid = res.json()["id"]
    assert client.post("/uniform-product-types", headers=h, json={"name": "Gloves"}).status_code == 409
    assert client.post("/uniform-product-types", headers=h, json={"name": "  "}).status_code == 422
    res = client.patch(f"/uniform-product-types/{tid}", headers=h, json={"name": "Gloves Pro", "is_active": False})
    assert res.json()["name"] == "Gloves Pro" and res.json()["is_active"] is False
    assert client.patch(f"/uniform-product-types/{tid}", headers=h, json={}).status_code == 422
    assert client.patch(f"/uniform-product-types/{tid}", headers=h, json={"name": "Pant"}).status_code == 409
    assert client.patch("/uniform-product-types/9999", headers=h, json={"name": "X"}).status_code == 404

    coach = who(client, "coach1")
    assert "Gloves Pro" not in [t["name"] for t in client.get("/uniform-product-types", headers=coach).json()]
    assert "Gloves Pro" in [t["name"] for t in client.get("/uniform-product-types?include_inactive=true", headers=h).json()]
    assert client.post("/uniform-product-types", headers=coach, json={"name": "X"}).status_code == 403
    assert client.patch(f"/uniform-product-types/{tid}", headers=coach, json={"name": "X"}).status_code == 403
    assert client.delete(f"/uniform-product-types/{tid}", headers=coach).status_code == 403
    assert client.get("/uniform-product-types").status_code == 401
    assert client.delete(f"/uniform-product-types/{tid}", headers=h).status_code == 200
    assert client.delete(f"/uniform-product-types/{tid}", headers=h).status_code == 404


def test_product_type_in_use_cannot_be_deleted_and_inactive_cannot_be_chosen(client):
    h = who(client, "admin")
    sid = sport_id(client)
    new_pack(client, sid, products=(("Shirt", "T-Shirt"),))
    assert client.delete(f"/uniform-product-types/{ptype_id(client, 'T-Shirt')}", headers=h).status_code == 409
    sock = ptype_id(client, "Socks")
    client.patch(f"/uniform-product-types/{sock}", headers=h, json={"is_active": False})
    data, files = pack_request(client, ("Sock", "Socks"))
    res = post_uniform(client, sid, "Socks Kit", "Pack", data, files)
    assert res.status_code == 422
    assert [u["uniform_name"] for u in client.get(f"/sports/{sid}/uniforms", headers=h).json()] == ["Full Kit"]


def test_type_in_use_cannot_be_deleted_or_change_kind(client):
    h = who(client, "admin")
    sid = sport_id(client)
    pack = type_id(client, "Pack")
    uniform = new_pack(client, sid, products=(("Shirt", "T-Shirt"),))
    assert uniform["uniform_type_id"] == pack and uniform["is_pack"] is True
    assert client.delete(f"/uniform-types/{pack}", headers=h).status_code == 409
    assert client.patch(f"/uniform-types/{pack}", headers=h, json={"is_pack": False}).status_code == 409
    assert client.patch(f"/uniform-types/{pack}", headers=h, json={"sort_order": 9}).status_code == 200


def test_pack_is_created_in_one_call_with_main_photo_and_many_products(client):
    h = who(client, "admin")
    sid = sport_id(client)
    uniform = new_pack(client, sid, "Full Kit", (("Shirt", "T-Shirt"), ("Pant", "Pant"), ("Bag", "Bag")))
    assert uniform["sport_id"] == sid and uniform["uniform_name"] == "Full Kit" and uniform["uniform_type_name"] == "Pack"
    assert "/uploads/products/" in uniform["uniform_pack_main_photo_url"]
    assert uniform["home_front_photo_url"] is None and uniform["away_back_photo_url"] is None  # a pack has none on top
    assert [(i["uniform_product_name"], i["uniform_product_type_name"]) for i in uniform["items"]] == \
        [("Shirt", "T-Shirt"), ("Pant", "Pant"), ("Bag", "Bag")]
    assert [i["uniform_product_type_id"] for i in uniform["items"]] == [ptype_id(client, k) for k in ("T-Shirt", "Pant", "Bag")]
    for item in uniform["items"]:
        assert "/uploads/products/" in item["front_photo_url"] and "/uploads/products/" in item["back_photo_url"]
        assert item["home_front_photo_url"] is None and item["away_back_photo_url"] is None
    assert len({i["front_photo_url"] for i in uniform["items"]}) == 3  # every product has its own photos

    # one more product later: product type id + both photos
    res = client.post(f"/uniforms/{uniform['id']}/items", headers=h, files=[png("front"), jpg("back")],
                      data={"uniform_product_name": "Cap", "uniform_product_type_id": ptype_id(client, "Cap")})
    assert res.status_code == 201, res.text
    assert res.json()["uniform_product_type_name"] == "Cap" and res.json()["back_photo_url"].endswith(".jpg")
    assert len(client.get(f"/uniforms/{uniform['id']}", headers=h).json()["items"]) == 4

    base = {"uniform_product_name": "Hat", "uniform_product_type_id": ptype_id(client, "Cap")}
    assert client.post(f"/uniforms/{uniform['id']}/items", headers=h, data=base,
                       files=[png("front"), png("back"), png("home_front")]).status_code == 422   # not for a pack
    assert client.post(f"/uniforms/{uniform['id']}/items", headers=h, files=[png("front"), png("back")],
                       data={**base, "uniform_product_type_id": 9999}).status_code == 404
    assert client.post(f"/uniforms/{uniform['id']}/items", headers=h, data={"uniform_product_name": "Hat"}).status_code == 422  # type needed
    assert client.post(f"/uniforms/{uniform['id']}/items", headers=h, files=[png("front"), png("back")],
                       data={**base, "uniform_product_name": " "}).status_code == 422
    assert len(client.get(f"/uniforms/{uniform['id']}", headers=h).json()["items"]) == 4  # nothing half created
    # photos can come later
    res = client.post(f"/uniforms/{uniform['id']}/items", headers=h, data=base)
    assert res.status_code == 201 and res.json()["front_photo_url"] is None


def test_pack_checks_nothing_is_saved_when_one_check_fails(client):
    h = who(client, "admin")
    sid = sport_id(client)
    before = count_files("products")
    shirt = {"uniform_product_name": "Shirt", "uniform_product_type_id": ptype_id(client)}
    main = png("uniform_pack_main_photo")

    def fails(code, data, files):
        assert post_uniform(client, sid, "Bad", "Pack", data, files).status_code == code

    fails(422, {}, [main])                                                         # at least one product
    fails(422, shirt, [main, png("front"), png("back"), png("home_front")])        # home photo is not for a pack
    fails(422, {"uniform_product_name": "Shirt"}, [main, png("front"), png("back")])        # type id missing
    fails(422, {"uniform_product_type_id": ptype_id(client)}, [main, png("front"), png("back")])  # name missing
    fails(404, {**shirt, "uniform_product_type_id": 9999}, [main, png("front"), png("back")])    # unknown product type
    fails(422, {**shirt, "uniform_product_name": " "}, [main, png("front"), png("back")])        # blank name
    fails(400, shirt, [("uniform_pack_main_photo", ("m.txt", b"hello", "text/plain")), png("front"), png("back")])
    fails(400, shirt, [main, ("front", ("f.txt", b"hello", "text/plain")), png("back")])
    # lists must line up
    two = {"uniform_product_name": ["Shirt", "Pant"], "uniform_product_type_id": [ptype_id(client), ptype_id(client, "Pant")]}
    fails(422, {"uniform_product_name": ["Shirt", "Pant"], "uniform_product_type_id": [ptype_id(client)]}, [main])  # 1 type id
    fails(422, two, [main, png("front"), png("back")])                             # photos for 1 of 2 products
    fails(422, two, [png("front"), png("front"), png("back")])                     # back photos for 1 of 2 products
    fails(422, two, [png("front"), png("back"), png("front_0")])                   # lists and front_0 together
    fails(422, shirt, [png("front"), png("back"), png("front_1")])                 # photo of a product that is not there
    fails(404, {**two, "uniform_product_type_id": [ptype_id(client), 9999]}, [])   # unknown product type in the list
    assert count_files("products") == before                                       # no file was left behind
    assert client.get(f"/sports/{sid}/uniforms", headers=h).json() == []          # no uniform was created

    # main photo and product photos are optional
    res = post_uniform(client, sid, "Plain Pack", "Pack", shirt, [])
    assert res.status_code == 201 and res.json()["uniform_pack_main_photo_url"] is None
    assert res.json()["items"][0]["front_photo_url"] is None
    # too many products
    many = {"uniform_product_name": [f"P{i}" for i in range(31)], "uniform_product_type_id": [ptype_id(client)] * 31}
    assert post_uniform(client, sid, "Big", "Pack", many, []).status_code == 422
    assert count_files("products") == before


def test_pack_with_many_products_and_their_photos_in_one_call(client):
    h = who(client, "admin")
    sid = sport_id(client)
    kinds = ["Jacket", "Pant", "Bag"]
    data = {"uniform_product_name": ["Hoodie", "Pant", "Bag"], "uniform_product_type_id": [ptype_id(client, k) for k in kinds]}
    # lists in the same order: 3 front photos and 3 back photos (this is what Swagger sends)
    files = [png("uniform_pack_main_photo")] + [png("front") for _ in kinds] + [jpg("back") for _ in kinds]
    res = post_uniform(client, sid, "Big Pack", "Pack", data, files)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["uniform_pack_main_photo_url"]
    assert [(i["uniform_product_name"], i["uniform_product_type_name"]) for i in body["items"]] == \
        [("Hoodie", "Jacket"), ("Pant", "Pant"), ("Bag", "Bag")]
    assert all(i["front_photo_url"] and i["back_photo_url"].endswith(".jpg") for i in body["items"])
    assert len({i["front_photo_url"] for i in body["items"]}) == 3

    # no photos at all is fine, they can come later
    data["uniform_product_name"] = ["A", "B", "C"]
    res = post_uniform(client, sid, "No Photos", "Pack", data, [])
    assert res.status_code == 201 and all(i["front_photo_url"] is None for i in res.json()["items"])
    pant = res.json()["items"][1]
    res = client.patch(f"/uniform-items/{pant['id']}", headers=h, files=[png("front")])
    assert res.status_code == 200 and res.json()["front_photo_url"]

    # a product without photos keeps its place: an empty box in the list (what a form sends for an empty file input)
    data["uniform_product_name"] = ["P", "Q", "R"]
    files = [("front", ("", b"", "application/octet-stream")), png("front"), png("front"),
             png("back"), ("back", ("", b"", "application/octet-stream")), jpg("back")]
    res = post_uniform(client, sid, "Gaps", "Pack", data, files)
    assert res.status_code == 201, res.text
    p, q, r = res.json()["items"]
    assert p["front_photo_url"] is None and p["back_photo_url"]
    assert q["front_photo_url"] and q["back_photo_url"] is None
    assert r["front_photo_url"] and r["back_photo_url"].endswith(".jpg")
    # wrong number of boxes is refused, and a photo sent twice (list + front_0) too
    assert post_uniform(client, sid, "Gaps 2", "Pack", data, [png("front"), png("front")]).status_code == 422
    assert post_uniform(client, sid, "Gaps 3", "Pack", data, [png("front")] * 3 + [png("front_0")]).status_code == 422

    # a frontend can send photos for only some products with front_N / back_N (N = place of the product, from 0)
    data["uniform_product_name"] = ["X", "Y", "Z"]
    files = [png("front_0"), jpg("back_0"), png("back_2")]
    res = post_uniform(client, sid, "Some Photos", "Pack", data, files)
    assert res.status_code == 201, res.text
    x, y, z = res.json()["items"]
    assert x["front_photo_url"] and x["back_photo_url"].endswith(".jpg")
    assert y["front_photo_url"] is None and z["front_photo_url"] is None and z["back_photo_url"]


def test_pack_accepts_swagger_comma_joined_lists(client):
    sid = sport_id(client)
    t = ptype_id(client)
    data = {"uniform_product_name": "Shirt,Pant", "uniform_product_type_id": f"{t},{t}", "home_back": "string", "away_front": "string"}
    res = post_uniform(client, sid, "Swagger Pack", "Pack", data, [png("uniform_pack_main_photo"), png("front"), png("front"),
                                                                    png("back"), png("back")])
    assert res.status_code == 201, res.text
    assert [i["uniform_product_name"] for i in res.json()["items"]] == ["Shirt", "Pant"]
    assert all(i["front_photo_url"] and i["back_photo_url"] for i in res.json()["items"])


def test_not_pack_uniform_has_no_main_photo_and_one_product_with_home_and_away_photos(client):
    h = who(client, "admin")
    sid = sport_id(client)
    uniform = new_game(client, sid, "Game Day", ("Jersey", "Jersey"))
    assert uniform["is_pack"] is False and uniform["uniform_pack_main_photo_url"] is None and len(uniform["items"]) == 1
    item = uniform["items"][0]
    assert (item["uniform_product_name"], item["uniform_product_type_name"]) == ("Jersey", "Jersey")
    for field in ("home_front", "home_back", "away_front", "away_back"):
        assert "/uploads/products/" in item[f"{field}_photo_url"]
    assert item["front_photo_url"] is None and item["back_photo_url"] is None
    # the same 4 photos are on the uniform itself (home 2 + away 2)
    for field in ("home_front", "home_back", "away_front", "away_back"):
        assert uniform[f"{field}_photo_url"] == item[f"{field}_photo_url"]

    # only the uniform name and the photos you have: the product is named like the uniform, no product type
    res = post_uniform(client, sid, "Baseball Jersey 1", "Game Uniform", {}, [png("home_front"), png("away_back")])
    assert res.status_code == 201, res.text
    item2 = res.json()["items"][0]
    assert item2["uniform_product_name"] == "Baseball Jersey 1" and item2["uniform_product_type_id"] is None
    assert item2["uniform_product_type_name"] is None
    assert item2["home_front_photo_url"] and item2["home_back_photo_url"] is None and item2["away_back_photo_url"]
    res = post_uniform(client, sid, "No photos", "Game Uniform", {}, [])
    assert res.status_code == 201 and len(res.json()["items"]) == 1

    before = count_files("products")
    data, files = game_request(client)
    for bad_files in (files + [png("front")], files + [png("uniform_pack_main_photo")], files + [png("front_0")]):
        assert post_uniform(client, sid, "Other", "Game Uniform", data, bad_files).status_code == 422
    two = {"uniform_product_name": ["A", "B"], "uniform_product_type_id": [ptype_id(client), ptype_id(client, "Pant")]}
    assert post_uniform(client, sid, "Other", "Game Uniform", two, files).status_code == 422  # only ONE product
    assert post_uniform(client, sid, "Other", "Game Uniform", {**data, "uniform_product_type_id": 9999}, files).status_code == 404
    assert count_files("products") == before

    # only one product is allowed; front / back are for packs only
    res = client.post(f"/uniforms/{uniform['id']}/items", headers=h, files=files,
                      data={"uniform_product_name": "Pant", "uniform_product_type_id": ptype_id(client, "Pant")})
    assert res.status_code == 409
    assert client.patch(f"/uniform-items/{item['id']}", headers=h, files=[png("front")]).status_code == 422
    # after the product is deleted a new one can be added (type is optional)
    assert client.delete(f"/uniform-items/{item['id']}", headers=h).status_code == 200
    res = client.post(f"/uniforms/{uniform['id']}/items", headers=h, data={"uniform_product_name": "Pant"}, files=files[:2])
    assert res.status_code == 201 and res.json()["uniform_product_type_id"] is None


def test_edit_product_replaces_photo_in_its_place_and_removes_old_file(client):
    h = who(client, "admin")
    uniform = new_game(client, sport_id(client), "Game Day")
    item = uniform["items"][0]
    before = count_files("products")
    res = client.patch(f"/uniform-items/{item['id']}", headers=h, files=[jpg("away_front")],
                       data={"uniform_product_name": "Jersey Pro", "uniform_product_type_id": ptype_id(client, "Pant")})
    body = res.json()
    assert body["uniform_product_name"] == "Jersey Pro" and body["uniform_product_type_name"] == "Pant"
    assert body["uniform_product_type_id"] == ptype_id(client, "Pant")
    assert body["away_front_photo_url"].endswith(".jpg") and body["away_front_photo_url"] != item["away_front_photo_url"]
    assert body["home_front_photo_url"] == item["home_front_photo_url"]  # the others did not change
    assert count_files("products") == before  # old file was removed, no leftover
    assert client.patch(f"/uniform-items/{item['id']}", headers=h).status_code == 422
    assert client.patch(f"/uniform-items/{item['id']}", headers=h, data={"uniform_product_name": " "}).status_code == 422
    assert client.patch(f"/uniform-items/{item['id']}", headers=h, data={"uniform_product_type_id": "9999"}).status_code == 404
    assert client.patch("/uniform-items/9999", headers=h, data={"uniform_product_name": "X"}).status_code == 404

    assert client.delete(f"/uniform-items/{item['id']}/photos/home_back", headers=h).status_code == 200
    assert client.delete(f"/uniform-items/{item['id']}/photos/home_back", headers=h).status_code == 404
    assert client.delete(f"/uniform-items/{item['id']}/photos/nonsense", headers=h).status_code == 422
    left = client.get(f"/uniforms/{uniform['id']}", headers=h).json()["items"][0]
    assert left["home_back_photo_url"] is None and left["home_front_photo_url"]


def test_validation_duplicates_and_nothing_half_created(client):
    h = who(client, "admin")
    sid, other = sport_id(client), sport_id(client, "Soccer")
    new_game(client, sid, "Home Kit")
    before = count_files("products")
    data, files = game_request(client)
    res = post_uniform(client, sid, "Home Kit", "Game Uniform", data, files)
    assert res.status_code == 409 and res.json()["message"] == "This sport already has a uniform with this name."
    assert count_files("products") == before  # the files of the refused uniform were not kept
    new_game(client, other, "Home Kit")  # same name in another sport is fine
    pack = type_id(client)
    assert client.post(f"/sports/{sid}/uniforms", data={}, headers=h).status_code == 422
    assert client.post(f"/sports/{sid}/uniforms", data={"uniform_name": " ", "uniform_type_id": pack}, headers=h).status_code == 422
    assert client.post(f"/sports/{sid}/uniforms", data={"uniform_name": "X", "uniform_type_id": 9999}, headers=h).status_code == 404
    assert client.post("/sports/9999/uniforms", data={"uniform_name": "X", "uniform_type_id": pack}, headers=h).status_code == 404
    # a uniform without any product is not accepted
    assert client.post(f"/sports/{sid}/uniforms", headers=h, data={"uniform_name": "Y", "uniform_type_id": pack}).status_code == 422
    assert [u["uniform_name"] for u in client.get(f"/sports/{sid}/uniforms", headers=h).json()] == ["Home Kit"]


def test_only_admin_manages_uniforms_but_any_login_can_read(client):
    sid = sport_id(client)
    uid = new_game(client, sid, "Home Kit")["id"]
    item = client.get(f"/uniforms/{uid}", headers=who(client, "admin")).json()["items"][0]["id"]
    coach = who(client, "coach1")
    pack = type_id(client)
    product = {"uniform_product_name": "X", "uniform_product_type_id": ptype_id(client)}
    assert client.post(f"/sports/{sid}/uniforms", data={"uniform_name": "X", "uniform_type_id": pack, **product}, headers=coach).status_code == 403
    assert client.patch(f"/uniforms/{uid}", data={"uniform_name": "X"}, headers=coach).status_code == 403
    assert client.delete(f"/uniforms/{uid}", headers=coach).status_code == 403
    assert client.post(f"/uniforms/{uid}/items", data=product, headers=coach).status_code == 403
    assert client.patch(f"/uniform-items/{item}", data={"uniform_product_name": "X"}, headers=coach).status_code == 403
    assert client.delete(f"/uniform-items/{item}", headers=coach).status_code == 403
    assert client.delete(f"/uniform-items/{item}/photos/home_front", headers=coach).status_code == 403
    assert [u["uniform_name"] for u in client.get(f"/sports/{sid}/uniforms", headers=coach).json()] == ["Home Kit"]
    assert client.get(f"/uniforms/{uid}", headers=coach).status_code == 200
    assert client.get(f"/sports/{sid}/uniforms").status_code == 401
    assert client.get("/sports/9999/uniforms", headers=coach).status_code == 404
    assert client.get("/uniforms/9999", headers=coach).status_code == 404


def test_get_sports_returns_uniforms_items_photos_and_pack_main_photo(client):
    sid = sport_id(client)
    new_pack(client, sid, "Pack A", (("Shirt", "T-Shirt"),), sort_order=1)
    new_game(client, sid, "Game B", sort_order=2)
    coach = who(client, "coach1")
    sport = next(s for s in client.get("/sports", headers=coach).json() if s["id"] == sid)
    assert [u["uniform_name"] for u in sport["uniforms"]] == ["Pack A", "Game B"]
    pack, game = sport["uniforms"]
    assert pack["uniform_pack_main_photo_url"] and game["uniform_pack_main_photo_url"] is None
    assert pack["items"][0]["front_photo_url"] and game["items"][0]["home_front_photo_url"]
    assert pack["items"][0]["uniform_product_type_name"] == "T-Shirt"
    one = client.get(f"/sports/{sid}", headers=coach).json()
    assert [u["uniform_name"] for u in one["uniforms"]] == ["Pack A", "Game B"]
    other = next(s for s in client.get("/sports", headers=coach).json() if s["id"] != sid)
    assert other["uniforms"] == []


def test_edit_uniform_type_change_main_photo_and_inactive_hidden(client):
    h = who(client, "admin")
    sid, soccer = sport_id(client), sport_id(client, "Soccer")
    pack, game = type_id(client, "Pack"), type_id(client, "Game Uniform")
    other_type = client.post("/uniform-types", headers=h, json={"name": "Practice"}).json()["id"]
    a = new_game(client, sid, "A")
    b = new_game(client, sid, "B")
    res = client.patch(f"/uniforms/{a['id']}", headers=h, data={"uniform_name": "A2", "uniform_type_id": other_type})
    assert res.json()["uniform_name"] == "A2" and res.json()["uniform_type_name"] == "Practice"
    # pack <-> not pack is blocked while there are products
    assert client.patch(f"/uniforms/{a['id']}", headers=h, data={"uniform_type_id": pack}).status_code == 409
    assert client.patch(f"/uniforms/{a['id']}", headers=h).status_code == 422
    assert client.patch(f"/uniforms/{a['id']}", headers=h, data={"uniform_name": "B"}).status_code == 409
    assert client.patch(f"/uniforms/{a['id']}", headers=h, data={"uniform_type_id": "9999"}).status_code == 404
    assert client.patch(f"/uniforms/{a['id']}", headers=h, data={"sport_id": "9999"}).status_code == 404
    assert client.patch(f"/uniforms/{a['id']}", headers=h, data={"sport_id": str(soccer)}).json()["sport_id"] == soccer
    # the main photo is for a pack only
    assert client.patch(f"/uniforms/{a['id']}", headers=h, files=[png("uniform_pack_main_photo")]).status_code == 422

    # empty not-pack uniform -> pack (main photo is optional); pack -> not pack drops the main photo
    assert client.delete(f"/uniform-items/{b['items'][0]['id']}", headers=h).status_code == 200
    res = client.patch(f"/uniforms/{b['id']}", headers=h, data={"uniform_type_id": pack})
    assert res.status_code == 200 and res.json()["is_pack"] is True and res.json()["uniform_pack_main_photo_url"] is None
    before = count_files("products")
    res = client.patch(f"/uniforms/{b['id']}", headers=h, files=[png("uniform_pack_main_photo")])  # add
    assert res.json()["uniform_pack_main_photo_url"] and count_files("products") == before + 1
    res = client.patch(f"/uniforms/{b['id']}", headers=h, files=[jpg("uniform_pack_main_photo")])  # replace
    assert res.json()["uniform_pack_main_photo_url"].endswith(".jpg") and count_files("products") == before + 1
    res = client.patch(f"/uniforms/{b['id']}", headers=h, data={"remove_pack_main_photo": "true"})  # remove
    assert res.json()["uniform_pack_main_photo_url"] is None and count_files("products") == before
    client.patch(f"/uniforms/{b['id']}", headers=h, files=[png("uniform_pack_main_photo")])
    res = client.patch(f"/uniforms/{b['id']}", headers=h, data={"uniform_type_id": game})
    assert res.json()["is_pack"] is False and res.json()["uniform_pack_main_photo_url"] is None
    assert count_files("products") == before

    client.patch(f"/uniforms/{b['id']}", headers=h, data={"is_active": "false"})
    coach = who(client, "coach1")
    assert client.get(f"/sports/{sid}/uniforms", headers=coach).json() == []
    assert client.get(f"/uniforms/{b['id']}", headers=coach).status_code == 404
    assert len(client.get(f"/sports/{sid}/uniforms?include_inactive=true", headers=h).json()) == 1
    # an inactive type cannot be chosen for a new uniform
    client.patch(f"/uniform-types/{game}", headers=h, json={"is_active": False})
    data, files = game_request(client)
    assert post_uniform(client, sid, "Z", "Game Uniform", data, files).status_code == 422
    assert client.patch("/uniforms/9999", headers=h, data={"uniform_name": "X"}).status_code == 404


def test_deleting_item_uniform_and_sport_removes_their_files(client):
    h = who(client, "admin")
    sid = client.post("/sports", headers=h, data={"name": "Cricket"}, files={"photo": ("c.png", PNG, "image/png")}).json()["id"]
    before = (count_files("sports"), count_files("products"))
    pack = new_pack(client, sid, "Kit", (("Shirt", "T-Shirt"), ("Pant", "Pant")))  # 1 main + 2 x 2 photos = 5 files
    game = new_game(client, sid, "Game")                                            # 4 files
    assert count_files("products") == before[1] + 9
    assert client.delete(f"/uniform-items/{pack['items'][0]['id']}", headers=h).status_code == 200
    assert count_files("products") == before[1] + 7
    assert client.delete(f"/uniforms/{game['id']}", headers=h).status_code == 200
    assert count_files("products") == before[1] + 3                                 # main photo + 1 product left
    assert client.delete(f"/uniforms/{game['id']}", headers=h).status_code == 404
    assert client.delete(f"/uniforms/{pack['id']}", headers=h).status_code == 200   # main photo goes with the uniform
    assert count_files("products") == before[1]
    pack = new_pack(client, sid, "Kit 2")
    assert count_files("products") == before[1] + 5
    assert client.delete(f"/sports/{sid}", headers=h).status_code == 200
    assert count_files("products") == before[1] and count_files("sports") == before[0] - 1


def test_empty_photo_boxes_from_swagger_are_ignored_and_pack_takes_many_items(client):
    h = who(client, "admin")
    sid = sport_id(client)
    empty = {"home_front": "", "home_back": "", "away_front": "", "away_back": ""}  # what Swagger sends for unused boxes
    data, files = pack_request(client)
    res = post_uniform(client, sid, "Kit", "Pack", {**data, **empty}, files)
    assert res.status_code == 201, res.text
    uid = res.json()["id"]
    for name, kind in (("Pant", "Pant"), ("Bag", "Bag"), ("Socks", "Socks")):  # a pack takes many items
        add = client.post(f"/uniforms/{uid}/items", headers=h, files=[png("front"), png("back")],
                          data={"uniform_product_name": name, "uniform_product_type_id": ptype_id(client, kind), **empty})
        assert add.status_code == 201, add.text
    assert len(client.get(f"/uniforms/{uid}", headers=h).json()["items"]) == 4
    # not pack with empty front / back / main photo boxes
    data, files = game_request(client)
    res = post_uniform(client, sid, "Game", "Game Uniform", {**data, "front": "", "back": "", "uniform_pack_main_photo": ""}, files)
    assert res.status_code == 201, res.text


def test_not_pack_ignores_swagger_default_values_for_product_fields(client):
    sid = sport_id(client)
    # Swagger fills the product lists with "" and 0 when "Add item" was clicked
    res = post_uniform(client, sid, "Swagger Jersey", "Game Uniform",
                       {"uniform_product_name": "", "uniform_product_type_id": 0}, [png("home_front"), png("away_front")])
    assert res.status_code == 201, res.text
    item = res.json()["items"][0]
    assert item["uniform_product_name"] == "Swagger Jersey" and item["uniform_product_type_id"] is None
    # a pack still needs a real product type
    data, files = pack_request(client)
    data["uniform_product_type_id"] = 0
    assert post_uniform(client, sid, "Swagger Pack", "Pack", data, files).status_code == 422
