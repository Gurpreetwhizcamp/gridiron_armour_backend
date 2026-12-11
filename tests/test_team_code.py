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
USERS = {"admin": "superadmin", "coach1": "coach", "coach2": "coach",
         "player1": "roster", "player2": "roster", "plain": "user"}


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


def team_with_players(client, coach="coach1"):
    h = who(client, coach)
    team = client.post("/teams", json={"team_name": "Tigers"}, headers=h).json()
    players = []
    for number, first in ((7, "Sam"), (3, "Al")):
        players.append(client.post(f"/teams/{team['id']}/players", headers=h, json={
            "first_name": first, "last_name": "Lee", "jersey_number": number,
            "jersey_size": "L", "pant_size": "32", "sock_size": "M"}).json())
    return team, players


def test_team_code_is_created_and_listed(client):
    team, _ = team_with_players(client)
    assert len(team["team_code"]) == 8 and team["team_code"].isalnum() and team["team_code"].isupper()
    other = client.post("/teams", json={"team_name": "Lions"}, headers=who(client, "coach2")).json()
    assert other["team_code"] != team["team_code"]
    listed = client.get("/teams", headers=who(client, "coach1")).json()[0]
    assert listed["team_code"] == team["team_code"] and listed["verified_count"] == 0
    assert all(p["is_verified"] is False for p in listed["players"])


def test_team_code_cannot_be_set_by_client(client):
    res = client.post("/teams", json={"team_name": "T", "team_code": "AAAAAAAA"}, headers=who(client, "coach1"))
    assert res.json()["team_code"] != "AAAAAAAA"
    team_id = res.json()["id"]
    res = client.patch(f"/teams/{team_id}", json={"team_code": "BBBBBBBB"}, headers=who(client, "coach1"))
    assert res.json()["team_code"] != "BBBBBBBB"


def test_player_sees_team_with_code_in_any_case(client):
    team, _ = team_with_players(client)
    res = client.get(f"/roster/join/{team['team_code'].lower()}", headers=who(client, "player1"))
    assert res.status_code == 200
    assert res.json()["team_name"] == "Tigers" and res.json()["player_count"] == 2
    assert client.get("/roster/join/WRONGCOD", headers=who(client, "player1")).status_code == 404


def test_only_roster_role_can_use_code(client):
    team, _ = team_with_players(client)
    url = f"/roster/join/{team['team_code']}"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=who(client, "plain")).status_code == 403
    assert client.get(url, headers=who(client, "coach2")).status_code == 403


def test_claim_edit_verify_flow_and_coach_sees_it(client):
    team, players = team_with_players(client)
    code, mine = team["team_code"], players[0]
    p1 = who(client, "player1")
    res = client.post(f"/roster/join/{code}/claim", json={"player_id": mine["id"]}, headers=p1)
    assert res.status_code == 200 and res.json()["is_claimed"] and res.json()["claimed_by_name"] == "player1"
    assert [p["id"] for p in client.get("/roster/my-players", headers=p1).json()] == [mine["id"]]
    assert client.get("/roster/my-teams", headers=p1).json()[0]["id"] == team["id"]

    res = client.post(f"/roster/my-players/{mine['id']}/verify", headers=p1)
    assert res.json()["is_verified"] is True and res.json()["verified_at"]
    listed = client.get("/teams", headers=who(client, "coach1")).json()[0]
    assert listed["verified_count"] == 1 and listed["player_count"] == 2

    # editing sets it back to 0 until the player confirms again
    res = client.patch(f"/roster/my-players/{mine['id']}", json={"jersey_size": "XL"}, headers=p1)
    assert res.json()["jersey_size"] == "XL" and res.json()["is_verified"] is False
    assert client.get("/teams", headers=who(client, "coach1")).json()[0]["verified_count"] == 0
    assert client.post(f"/roster/my-players/{mine['id']}/verify", headers=p1).json()["is_verified"] is True
    # same values again do not reset
    client.patch(f"/roster/my-players/{mine['id']}", json={"jersey_size": "XL"}, headers=p1)
    assert client.get("/roster/my-players", headers=p1).json()[0]["is_verified"] is True


def test_player_edit_keeps_jersey_rule(client):
    team, players = team_with_players(client)
    p1 = who(client, "player1")
    client.post(f"/roster/join/{team['team_code']}/claim", json={"player_id": players[0]["id"]}, headers=p1)
    res = client.patch(f"/roster/my-players/{players[0]['id']}", json={"jersey_number": 3}, headers=p1)
    assert res.status_code == 409
    assert client.patch(f"/roster/my-players/{players[0]['id']}", json={"jersey_number": 11},
                        headers=p1).json()["jersey_number"] == 11


def test_claim_rules(client):
    team, players = team_with_players(client)
    code = team["team_code"]
    p1, p2 = who(client, "player1"), who(client, "player2")
    claim = lambda h, pid: client.post(f"/roster/join/{code}/claim", json={"player_id": pid}, headers=h)
    assert claim(p1, players[0]["id"]).status_code == 200
    assert claim(p1, players[0]["id"]).status_code == 200          # again: fine
    assert claim(p2, players[0]["id"]).status_code == 409          # taken
    assert claim(p1, players[1]["id"]).status_code == 409          # one player per team
    assert claim(p2, 99999).status_code == 404


def test_player_cannot_touch_someone_elses_record(client):
    team, players = team_with_players(client)
    p1, p2 = who(client, "player1"), who(client, "player2")
    client.post(f"/roster/join/{team['team_code']}/claim", json={"player_id": players[0]["id"]}, headers=p1)
    assert client.patch(f"/roster/my-players/{players[0]['id']}", json={"pant_size": "40"}, headers=p2).status_code == 404
    assert client.post(f"/roster/my-players/{players[0]['id']}/verify", headers=p2).status_code == 404
    assert client.patch(f"/roster/my-players/{players[1]['id']}", json={"pant_size": "40"}, headers=p1).status_code == 404


def test_coach_edit_resets_verification_and_unlink(client):
    team, players = team_with_players(client)
    c1, p1 = who(client, "coach1"), who(client, "player1")
    client.post(f"/roster/join/{team['team_code']}/claim", json={"player_id": players[0]["id"]}, headers=p1)
    client.post(f"/roster/my-players/{players[0]['id']}/verify", headers=p1)
    url = f"/teams/{team['id']}/players/{players[0]['id']}"
    assert client.patch(url, json={"sock_size": "L"}, headers=c1).json()["is_verified"] is False
    client.post(f"/roster/my-players/{players[0]['id']}/verify", headers=p1)
    res = client.post(f"{url}/unlink", headers=c1)
    assert res.json()["is_claimed"] is False and res.json()["is_verified"] is False
    assert client.get("/roster/my-players", headers=p1).json() == []
    assert client.post(f"{url}/unlink", headers=who(client, "coach2")).status_code == 404


def test_regenerate_code(client):
    team, _ = team_with_players(client)
    old = team["team_code"]
    assert client.post(f"/teams/{team['id']}/regenerate-code", headers=who(client, "coach2")).status_code == 404
    new = client.post(f"/teams/{team['id']}/regenerate-code", headers=who(client, "coach1")).json()["team_code"]
    assert new != old
    assert client.get(f"/roster/join/{old}", headers=who(client, "player1")).status_code == 404
    assert client.get(f"/roster/join/{new}", headers=who(client, "player1")).status_code == 200


# ---------- search by name / code, player by id, verify by id ----------

def test_team_by_name_returns_players_and_uniforms(client):
    h = who(client, "coach1")
    team, players = team_with_players(client)
    client.post(f"/teams/{team['id']}/designs", json={"design_name": "Home", "jersey_color": "#112233",
                "customization": {"font": "Block"}}, headers=h)
    client.post("/teams", json={"team_name": "Lions"}, headers=who(client, "coach2"))
    res = client.get("/teams/by-name/tiger", headers=h)
    assert res.status_code == 200 and len(res.json()) == 1
    item = res.json()[0]
    assert item["team_code"] == team["team_code"] and item["player_count"] == 2
    assert item["uniforms"][0]["design_name"] == "Home" and item["uniforms"][0]["customization"] == {"font": "Block"}
    assert client.get("/teams/by-name/Lions", headers=h).json() == []       # not his team
    assert len(client.get("/teams/by-name/Lions", headers=who(client, "admin")).json()) == 1


def test_players_by_team_code(client):
    team, _ = team_with_players(client)
    url = f"/teams/by-code/{team['team_code']}/players"
    assert len(client.get(url, headers=who(client, "coach1")).json()) == 2
    assert client.get(url, headers=who(client, "coach2")).status_code == 404
    assert client.get(f"/teams/by-code/{team['team_code']}", headers=who(client, "coach1")).json()["id"] == team["id"]
    assert client.get("/teams/by-code/NOTACODE/players", headers=who(client, "coach1")).status_code == 404
    res = client.get(f"/roster/join/{team['team_code']}/players", headers=who(client, "player1"))
    assert [p["jersey_number"] for p in res.json()] == [3, 7]


def test_player_by_id_update_and_verify(client):
    team, players = team_with_players(client)
    c1, c2 = who(client, "coach1"), who(client, "coach2")
    pid = players[0]["id"]
    info = client.get(f"/players/{pid}", headers=c1).json()
    assert info["jersey_size"] == "L" and info["pant_size"] == "32" and info["is_verified"] is False
    assert client.get(f"/players/{pid}", headers=c2).status_code == 404
    assert client.get("/players/99999", headers=c1).status_code == 404

    res = client.patch(f"/players/{pid}", json={"jersey_size": "XL", "sock_size": "S"}, headers=c1)
    assert res.json()["jersey_size"] == "XL" and res.json()["sock_size"] == "S"
    assert client.patch(f"/players/{pid}", json={"jersey_number": 3}, headers=c1).status_code == 409
    assert client.patch(f"/players/{pid}", json={"jersey_size": "M"}, headers=c2).status_code == 404

    res = client.patch(f"/players/{pid}/verify", json={"is_verified": True}, headers=c1)
    assert res.json()["is_verified"] is True and res.json()["verified_at"]
    assert client.get("/teams", headers=c1).json()[0]["verified_count"] == 1
    assert client.patch(f"/players/{pid}/verify", json={"is_verified": True}, headers=c2).status_code == 404
    assert client.patch(f"/players/{pid}/verify", json={}, headers=c1).status_code == 422
    assert client.patch(f"/players/{pid}/verify", json={"is_verified": False}, headers=c1).json()["is_verified"] is False


def test_roster_role_cannot_use_coach_player_routes(client):
    team, players = team_with_players(client)
    p1 = who(client, "player1")
    assert client.patch(f"/players/{players[0]['id']}/verify", json={"is_verified": True},
                        headers=p1).status_code == 403
    assert client.patch(f"/players/{players[0]['id']}", json={"pant_size": "40"}, headers=p1).status_code == 403


def test_team_name_search_treats_percent_as_a_letter(client):
    h = who(client, "coach1")
    client.post("/teams", json={"team_name": "Tigers"}, headers=h)
    assert client.get("/teams/by-name/%25", headers=h).json() == []
    assert client.get("/teams/by-name/t_gers", headers=h).json() == []
    assert len(client.get("/teams/by-name/TIGERS", headers=h).json()) == 1
