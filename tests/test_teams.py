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


def make_team(client, name="coach1", **extra):
    res = client.post("/teams", json={"team_name": "Tigers", "state": "TX", **extra}, headers=who(client, name))
    assert res.status_code == 201, res.text
    return res.json()


PLAYER = {"first_name": "Sam", "last_name": "Lee", "jersey_number": 7,
          "jersey_size": "L", "pant_size": "32", "sock_size": "M"}


def add_player(client, team_id, name="coach1", **change):
    return client.post(f"/teams/{team_id}/players", json={**PLAYER, **change}, headers=who(client, name))


# ---------- teams ----------

def test_creator_comes_from_token_not_body(client):
    me = client.get("/auth/me", headers=who(client, "coach1")).json()["id"]
    res = client.post("/teams", json={"team_name": "Tigers", "creator_id": 9999}, headers=who(client, "coach1"))
    assert res.status_code == 201
    assert res.json()["creator_id"] == me
    assert res.json()["player_count"] == 0 and res.json()["players"] == [] and res.json()["uniforms"] == []


def test_team_requires_login_and_permission(client):
    assert client.post("/teams", json={"team_name": "X"}).status_code == 401


def test_only_coach_creates_a_team_and_its_customizer(client):
    assert client.post("/teams", json={"team_name": "X"}, headers=who(client, "roster")).status_code == 403
    assert client.post("/teams", json={"team_name": "X"}, headers=who(client, "plain")).status_code == 403
    team = make_team(client, "coach1")
    url = f"/teams/{team['id']}/designs"
    for name in ("roster", "plain"):  # no customizer permission
        assert client.post(url, json={"design_name": "X"}, headers=who(client, name)).status_code == 403
    assert client.post(url, json={"design_name": "X"}, headers=who(client, "coach2")).status_code == 404  # not his team
    assert client.post(url, json={"design_name": "Home"}, headers=who(client, "coach1")).status_code == 201


# ---------- grades ----------

def grade_id(client, name="Varsity"):
    grades = client.get("/grades", headers=who(client, "coach1")).json()
    return next(g["id"] for g in grades if g["name"] == name)


def test_grade_dropdown_has_ten_grades_and_needs_login(client):
    grades = client.get("/grades", headers=who(client, "coach1")).json()
    assert len(grades) == 10 and grades[0]["name"] == "Varsity"
    assert client.get("/grades").status_code == 401


def test_same_team_name_in_same_grade_is_blocked(client):
    varsity, jv = grade_id(client), grade_id(client, "Junior Varsity")
    team = make_team(client, grade_id=varsity)
    assert team["grade_id"] == varsity and team["grade_name"] == "Varsity"
    res = client.post("/teams", json={"team_name": " tigers ", "grade_id": varsity}, headers=who(client, "coach1"))
    assert res.status_code == 409
    assert res.json()["message"] == 'The team "tigers" already exists in the grade "Varsity".'
    assert make_team(client, grade_id=jv)["grade_name"] == "Junior Varsity"          # other grade: fine
    assert make_team(client, "coach2", grade_id=varsity)["grade_name"] == "Varsity"  # other coach: fine


def test_invalid_grade_is_rejected(client):
    res = client.post("/teams", json={"team_name": "X", "grade_id": 9999}, headers=who(client, "coach1"))
    assert res.status_code == 422 and res.json()["message"] == "Please select a valid grade."


def test_update_cannot_create_a_duplicate_in_a_grade(client):
    varsity, jv = grade_id(client), grade_id(client, "Junior Varsity")
    h = who(client, "coach1")
    make_team(client, grade_id=varsity)
    other = client.post("/teams", json={"team_name": "Tigers", "grade_id": jv}, headers=h).json()
    res = client.patch(f"/teams/{other['id']}", json={"grade_id": varsity}, headers=h)
    assert res.status_code == 409 and "already exists" in res.json()["message"]
    assert client.patch(f"/teams/{other['id']}", json={"team_name": "Tigers 2", "grade_id": varsity},
                        headers=h).json()["grade_name"] == "Varsity"


def test_grade_summary_and_teams_of_a_grade_with_player_counts(client):
    varsity, jv = grade_id(client), grade_id(client, "Junior Varsity")
    tigers = client.post("/teams", json={"team_name": "Tigers", "grade_id": varsity}, headers=who(client, "coach1")).json()
    lions = client.post("/teams", json={"team_name": "Lions", "grade_id": varsity}, headers=who(client, "coach1")).json()
    bears = client.post("/teams", json={"team_name": "Bears", "grade_id": jv}, headers=who(client, "coach1")).json()
    client.post("/teams", json={"team_name": "Eagles", "grade_id": varsity}, headers=who(client, "coach2"))
    assert add_player(client, tigers["id"]).status_code == 201
    assert add_player(client, tigers["id"], jersey_number=8).status_code == 201
    assert add_player(client, lions["id"]).status_code == 201

    res = client.get("/grades/mine", headers=who(client, "coach1"))
    assert res.json() == [{"grade_id": varsity, "grade_name": "Varsity", "team_count": 2, "player_count": 3},
                          {"grade_id": jv, "grade_name": "Junior Varsity", "team_count": 1, "player_count": 0}]

    body = client.get(f"/grades/{varsity}/teams", headers=who(client, "coach1")).json()
    assert body["grade_name"] == "Varsity" and body["team_count"] == 2 and body["player_count"] == 3
    assert [(t["team_name"], t["player_count"]) for t in body["teams"]] == [("Lions", 1), ("Tigers", 2)]

    other = client.get(f"/grades/{varsity}/teams", headers=who(client, "coach2")).json()
    assert [t["team_name"] for t in other["teams"]] == ["Eagles"] and other["player_count"] == 0
    assert client.get("/grades/9999/teams", headers=who(client, "coach1")).status_code == 404
    assert client.get("/grades/mine", headers=who(client, "plain")).status_code == 403


def test_team_name_is_required(client):
    res = client.post("/teams", json={"state": "TX"}, headers=who(client, "coach1"))
    assert res.status_code == 422
    assert res.json()["message"] == "Team name is required."


def test_coach_sees_only_own_teams(client):
    mine = make_team(client, "coach1")
    other = make_team(client, "coach2", team_name="Lions")
    listed = client.get("/teams", headers=who(client, "coach1")).json()
    assert [t["id"] for t in listed] == [mine["id"]]
    assert client.get(f"/teams/{other['id']}", headers=who(client, "coach1")).status_code == 404
    assert client.patch(f"/teams/{other['id']}", json={"team_name": "Hack"},
                        headers=who(client, "coach1")).status_code == 404
    assert client.delete(f"/teams/{other['id']}", headers=who(client, "coach1")).status_code == 404
    assert client.get(f"/teams/{other['id']}", headers=who(client, "coach2")).status_code == 200


def test_superadmin_and_organizer_see_all_teams(client):
    make_team(client, "coach1")
    make_team(client, "coach2", team_name="Lions")
    for name in ("admin", "organizer"):
        assert len(client.get("/teams", headers=who(client, name)).json()) == 2


def test_team_list_has_count_players_and_uniforms(client):
    team = make_team(client)
    add_player(client, team["id"], jersey_number=7)
    add_player(client, team["id"], jersey_number=3, first_name="Al")
    client.post(f"/teams/{team['id']}/designs", json={"design_name": "Home", "jersey_color": "#112233"},
                headers=who(client, "coach1"))
    client.post(f"/teams/{team['id']}/designs", json={"design_name": "Away"}, headers=who(client, "coach1"))
    item = client.get("/teams", headers=who(client, "coach1")).json()[0]
    assert item["player_count"] == 2
    assert [p["jersey_number"] for p in item["players"]] == [3, 7]
    assert [d["design_name"] for d in item["uniforms"]] == ["Home", "Away"]


def test_update_and_delete_team(client):
    team = make_team(client)
    res = client.patch(f"/teams/{team['id']}", json={"school": "Central", "state": None},
                       headers=who(client, "coach1"))
    assert res.status_code == 200 and res.json()["school"] == "Central" and res.json()["state"] is None
    assert res.json()["team_name"] == "Tigers"
    assert client.patch(f"/teams/{team['id']}", json={"team_name": None},
                        headers=who(client, "coach1")).status_code == 422
    assert client.delete(f"/teams/{team['id']}", headers=who(client, "coach1")).status_code == 200
    assert client.get(f"/teams/{team['id']}", headers=who(client, "coach1")).status_code == 404


def test_search_and_state_filter(client):
    make_team(client, team_name="Tigers", state="TX")
    make_team(client, team_name="Lions", state="OH")
    h = who(client, "coach1")
    assert len(client.get("/teams?search=Lio", headers=h).json()) == 1
    assert len(client.get("/teams?state=TX", headers=h).json()) == 1


# ---------- players ----------

def test_add_player_and_duplicate_jersey(client):
    team = make_team(client)
    assert add_player(client, team["id"]).status_code == 201
    res = add_player(client, team["id"], first_name="Other")
    assert res.status_code == 409
    assert res.json()["message"] == "Jersey number 7 is already used in this team."


def test_same_jersey_allowed_in_other_team(client):
    first, second = make_team(client), make_team(client, team_name="Lions")
    assert add_player(client, first["id"]).status_code == 201
    assert add_player(client, second["id"]).status_code == 201


def test_jersey_zero_is_allowed_and_range_checked(client):
    team = make_team(client)
    assert add_player(client, team["id"], jersey_number=0).status_code == 201
    res = add_player(client, team["id"], jersey_number=100)
    assert res.status_code == 422
    assert res.json()["message"] == "Jersey number must be between 0 and 99."


def test_update_player_jersey_rules(client):
    team = make_team(client)
    a = add_player(client, team["id"], jersey_number=1).json()
    add_player(client, team["id"], jersey_number=2)
    h = who(client, "coach1")
    url = f"/teams/{team['id']}/players/{a['id']}"
    assert client.patch(url, json={"jersey_number": 2}, headers=h).status_code == 409
    assert client.patch(url, json={"jersey_number": 1, "pant_size": "34"}, headers=h).json()["pant_size"] == "34"
    assert client.patch(url, json={"jersey_number": 5}, headers=h).json()["jersey_number"] == 5
    assert client.patch(url, json={"first_name": None}, headers=h).status_code == 422


def test_player_in_another_coachs_team_is_blocked(client):
    team = make_team(client, "coach1")
    player = add_player(client, team["id"]).json()
    h2 = who(client, "coach2")
    assert add_player(client, team["id"], "coach2", jersey_number=9).status_code == 404
    assert client.get(f"/teams/{team['id']}/players", headers=h2).status_code == 404
    assert client.delete(f"/teams/{team['id']}/players/{player['id']}", headers=h2).status_code == 404


def test_player_id_from_other_team_is_404(client):
    first, second = make_team(client), make_team(client, team_name="Lions")
    player = add_player(client, first["id"]).json()
    h = who(client, "coach1")
    assert client.get(f"/teams/{second['id']}/players/{player['id']}", headers=h).status_code == 404


def test_delete_player_frees_the_number(client):
    team = make_team(client)
    player = add_player(client, team["id"]).json()
    h = who(client, "coach1")
    assert client.delete(f"/teams/{team['id']}/players/{player['id']}", headers=h).status_code == 200
    assert add_player(client, team["id"]).status_code == 201


# ---------- designs ----------

def test_design_crud_with_json_customization(client):
    team = make_team(client)
    h = who(client, "coach1")
    me = client.get("/auth/me", headers=h).json()["id"]
    custom = {"logo": {"file": "tiger.png", "x": 10}, "font": "Block", "stripes": [{"color": "#fff", "width": 2}]}
    res = client.post(f"/teams/{team['id']}/designs", headers=h, json={
        "design_name": "Home", "jersey_color": "#112233", "pant_color": "#ffffff",
        "sock_color": "#112233", "number_color": "#ffcc00", "customization": custom})
    assert res.status_code == 201
    design = res.json()
    assert design["creator_id"] == me and design["customization"] == custom

    url = f"/teams/{team['id']}/designs/{design['id']}"
    res = client.patch(url, json={"design_name": "Home 2", "customization": {"font": "Script"}}, headers=h)
    assert res.json()["design_name"] == "Home 2" and res.json()["customization"] == {"font": "Script"}
    assert res.json()["jersey_color"] == "#112233"
    assert client.patch(url, json={"customization": None}, headers=h).json()["customization"] == {}
    assert len(client.get(f"/teams/{team['id']}/designs", headers=h).json()) == 1
    assert client.delete(url, headers=h).status_code == 200
    assert client.get(url, headers=h).status_code == 404


def test_design_default_customization_and_name_required(client):
    team = make_team(client)
    h = who(client, "coach1")
    assert client.post(f"/teams/{team['id']}/designs", json={"design_name": "Away"},
                       headers=h).json()["customization"] == {}
    assert client.post(f"/teams/{team['id']}/designs", json={}, headers=h).status_code == 422


def test_design_is_blocked_for_other_coach_and_allowed_for_organizer(client):
    team = make_team(client, "coach1")
    assert client.post(f"/teams/{team['id']}/designs", json={"design_name": "X"},
                       headers=who(client, "coach2")).status_code == 404
    res = client.post(f"/teams/{team['id']}/designs", json={"design_name": "X"}, headers=who(client, "admin"))
    assert res.status_code == 201


def test_deleting_team_removes_players_and_designs(client):
    team = make_team(client)
    add_player(client, team["id"])
    client.post(f"/teams/{team['id']}/designs", json={"design_name": "Home"}, headers=who(client, "coach1"))
    assert client.delete(f"/teams/{team['id']}", headers=who(client, "coach1")).status_code == 200
    from app.database import get_db as dep
    with next(app.dependency_overrides[dep]()) as db:
        from sqlalchemy import func, select
        from app.models import Player, UniformCustomizer
        assert db.scalar(select(func.count()).select_from(Player)) == 0
        assert db.scalar(select(func.count()).select_from(UniformCustomizer)) == 0


def test_cannot_delete_user_who_owns_teams(client):
    make_team(client, "coach1")
    coach_id = client.get("/auth/me", headers=who(client, "coach1")).json()["id"]
    res = client.delete(f"/users/{coach_id}", headers=who(client, "admin"))
    assert res.status_code == 409


# ---------- customizer: sports, artwork, logos ----------

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
JPG = b"\xff\xd8\xff" + b"0" * 100


def sport_id(client, name="Basketball"):
    sports = client.get("/sports", headers=who(client, "coach1")).json()
    return next(s["id"] for s in sports if s["name"] == name)


def new_design(client, team_id, **extra):
    res = client.post(f"/teams/{team_id}/designs", json={"design_name": "Home", **extra},
                      headers=who(client, "coach1"))
    assert res.status_code == 201, res.text
    return res.json()


def test_default_sports_are_seeded_and_any_login_can_read(client):
    names = [s["name"] for s in client.get("/sports", headers=who(client, "plain")).json()]
    assert names[0] == "American Football" and len(names) == 7
    assert client.get("/sports").status_code == 401


def test_sports_are_managed_only_with_catalog_permission(client):
    assert client.post("/sports", data={"name": "Cricket"}, headers=who(client, "coach1")).status_code == 403
    res = client.post("/sports", data={"name": "Ice Hockey"}, headers=who(client, "admin"))
    assert res.status_code == 201 and res.json()["slug"] == "ice-hockey"
    assert client.post("/sports", data={"name": "Ice Hockey"}, headers=who(client, "admin")).status_code == 409
    sid = res.json()["id"]
    client.patch(f"/sports/{sid}", data={"is_active": "false"}, headers=who(client, "admin"))
    assert "Ice Hockey" not in [s["name"] for s in client.get("/sports", headers=who(client, "coach1")).json()]
    assert "Ice Hockey" in [s["name"] for s in
                            client.get("/sports?include_inactive=true", headers=who(client, "admin")).json()]
    assert client.delete(f"/sports/{sid}", headers=who(client, "admin")).status_code == 200


def test_design_sport_and_layers_version(client):
    team = make_team(client)
    design = new_design(client, team["id"], sport_id=sport_id(client), layers_version=3)
    assert design["sport_name"] == "Basketball" and design["layers_version"] == 3
    assert new_design(client, team["id"])["layers_version"] == 1
    res = client.post(f"/teams/{team['id']}/designs", json={"design_name": "X", "sport_id": 9999},
                      headers=who(client, "coach1"))
    assert res.status_code == 422 and res.json()["message"] == "Please select a valid sport."


def test_cannot_delete_sport_used_by_a_design(client):
    team = make_team(client)
    sid = sport_id(client)
    new_design(client, team["id"], sport_id=sid)
    assert client.delete(f"/sports/{sid}", headers=who(client, "admin")).status_code == 409


def test_layers_can_be_a_list_and_are_stored_as_sent(client):
    team = make_team(client)
    layers = [{"id": "base", "z": 0}, {"id": "logo", "z": 5, "asset": 12}]
    assert new_design(client, team["id"], customization=layers)["customization"] == layers


def test_upload_artwork_png_and_json(client):
    team = make_team(client)
    design = new_design(client, team["id"])
    h = who(client, "coach1")
    url = f"/teams/{team['id']}/designs/{design['id']}/artwork"
    res = client.put(url, headers=h, files={
        "preview_front": ("front.png", PNG, "image/png"),
        "preview_back": ("back.png", PNG, "image/png"),
        "layers": ("layers.json", b'{"layers": [{"id": 1}]}', "application/json")},
        data={"layers_version": "2"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["customization"] == {"layers": [{"id": 1}]} and body["layers_version"] == 2
    assert body["preview_front_url"].endswith(".png") and "/uploads/designs/" in body["preview_back_url"]
    assert client.get(body["preview_front_url"].replace("http://127.0.0.1:8000", "")).status_code == 200

    # sending only the front replaces the front, keeps back and layers
    res = client.put(url, headers=h, files={"preview_front": ("f.png", PNG, "image/png")})
    assert res.json()["preview_front_url"] != body["preview_front_url"]
    assert res.json()["preview_back_url"] == body["preview_back_url"]
    assert res.json()["customization"] == {"layers": [{"id": 1}]}


def test_artwork_validation(client):
    team = make_team(client)
    design = new_design(client, team["id"])
    h = who(client, "coach1")
    url = f"/teams/{team['id']}/designs/{design['id']}/artwork"
    assert client.put(url, headers=h).status_code == 422
    assert client.put(url, headers=h, files={"preview_front": ("a.png", JPG, "image/png")}).status_code == 400
    assert client.put(url, headers=h, files={"layers": ("l.json", b"not json", "application/json")}).status_code == 400
    assert client.put(url, headers=h, files={"layers": ("l.json", b"5", "application/json")}).status_code == 400
    # one bad file means nothing is saved
    res = client.put(url, headers=h, files={"preview_front": ("a.png", PNG, "image/png"),
                                            "layers": ("l.json", b"bad", "application/json")})
    assert res.status_code == 400
    assert client.get(f"/teams/{team['id']}/designs/{design['id']}", headers=h).json()["preview_front_url"] is None


def test_artwork_blocked_for_other_coach(client):
    team = make_team(client, "coach1")
    design = new_design(client, team["id"])
    res = client.put(f"/teams/{team['id']}/designs/{design['id']}/artwork", headers=who(client, "coach2"),
                     files={"preview_front": ("a.png", PNG, "image/png")})
    assert res.status_code == 404


def test_assets_upload_list_delete(client):
    team = make_team(client)
    h = who(client, "coach1")
    res = client.post(f"/teams/{team['id']}/assets", headers=h, data={"kind": "logo"},
                      files={"file": ("tiger.jpg", JPG, "image/jpeg")})
    assert res.status_code == 201, res.text
    asset = res.json()
    assert asset["original_name"] == "tiger.jpg" and asset["file_url"].endswith(".jpg")
    client.post(f"/teams/{team['id']}/assets", headers=h, data={"kind": "sponsor"},
                files={"file": ("s.png", PNG, "image/png")})
    assert len(client.get(f"/teams/{team['id']}/assets", headers=h).json()) == 2
    assert len(client.get(f"/teams/{team['id']}/assets?kind=logo", headers=h).json()) == 1
    assert client.post(f"/teams/{team['id']}/assets", headers=h, data={"kind": "logo"},
                       files={"file": ("x.gif", b"GIF89a....", "image/gif")}).status_code == 400
    assert client.post(f"/teams/{team['id']}/assets", headers=h, data={"kind": "banner"},
                       files={"file": ("x.png", PNG, "image/png")}).status_code == 422
    assert client.get(f"/teams/{team['id']}/assets", headers=who(client, "coach2")).status_code == 404
    assert client.delete(f"/teams/{team['id']}/assets/{asset['id']}", headers=h).status_code == 200
    assert len(client.get(f"/teams/{team['id']}/assets", headers=h).json()) == 1


def test_deleting_design_and_team_removes_files(client):
    from pathlib import Path
    from app.config import settings
    team = make_team(client)
    design = new_design(client, team["id"])
    h = who(client, "coach1")
    client.put(f"/teams/{team['id']}/designs/{design['id']}/artwork", headers=h,
               files={"preview_front": ("a.png", PNG, "image/png")})
    client.post(f"/teams/{team['id']}/assets", headers=h, data={"kind": "logo"},
                files={"file": ("a.png", PNG, "image/png")})
    base = Path(settings.UPLOAD_DIR)
    designs, assets = base / "designs", base / "assets"
    before = (len(list(designs.glob("*"))), len(list(assets.glob("*"))))
    assert before[0] >= 1 and before[1] >= 1
    client.delete(f"/teams/{team['id']}/designs/{design['id']}", headers=h)
    assert len(list(designs.glob("*"))) == before[0] - 1
    client.delete(f"/teams/{team['id']}", headers=h)
    assert len(list(assets.glob("*"))) == before[1] - 1
