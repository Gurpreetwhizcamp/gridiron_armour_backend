"""GIU integration (READ-ONLY).

!! ADJUST THIS FILE once GIU details are known (requirements doc section 3 / question #9) !!

* authenticate(): must call GIU's REAL authentication (an API/SSO endpoint). We never read or guess
  GIU password hashes. Configure GIU_AUTH_URL; the default contract below is a placeholder:
      POST {GIU_AUTH_URL}  {"username": "...", "password": "..."}
      200 -> {"id": "...", "email": "...", "name": "..."}      401/403 -> invalid credentials
* fetch_*(): read teams/players through the separate read-only GIU DB connection. Map the table and
  column names in GIU_SCHEMA to the real GIU schema. Identifiers come from this constant only
  (never from user input) and are validated against a strict pattern.
"""
import re
from dataclasses import dataclass

import requests
from sqlalchemy import text

from app.core.config import settings
from app.core.database import get_giu_engine
from app.core.errors import AppError

GIU_SCHEMA = {
    "teams": {
        "table": "teams", "id": "id", "coach_id": "coach_id",
        "map": {  # local field -> GIU column (None = not available in GIU)
            "team_name": "name", "state": "state", "conference": "conference",
            "district": "district", "school": "school", "grade": "grade",
        },
    },
    "players": {
        "table": "players", "id": "id", "team_id": "team_id",
        "map": {
            "first_name": "first_name", "last_name": "last_name", "jersey_number": "jersey_number",
            "pant_size": "pant_size", "jersey_size": "jersey_size", "sock_size": "sock_size",
        },
    },
}
_IDENT = re.compile(r"^[A-Za-z0-9_]+$")


def _ident(name: str) -> str:
    if not _IDENT.match(name):
        raise ValueError(f"Unsafe SQL identifier in GIU_SCHEMA: {name}")
    return f"`{name}`"


@dataclass
class GiuIdentity:
    giu_user_id: str
    email: str | None
    name: str | None


def authenticate(identifier: str, password: str) -> GiuIdentity:
    if not settings.GIU_AUTH_URL:
        raise AppError(501, "GIU authentication is not configured yet", "giu_auth_not_configured")
    try:
        resp = requests.post(settings.GIU_AUTH_URL, json={"username": identifier, "password": password},
                             timeout=settings.GIU_AUTH_TIMEOUT)
    except requests.RequestException:
        raise AppError(502, "Could not reach the GIU authentication service", "giu_unreachable")
    if resp.status_code in (400, 401, 403):
        raise AppError(401, "Invalid GIU credentials", "giu_invalid_credentials")
    if not resp.ok:
        raise AppError(502, "GIU authentication failed", "giu_error")
    data = resp.json()
    if not data.get("id"):
        raise AppError(502, "Unexpected GIU response", "giu_error")
    return GiuIdentity(str(data["id"]), data.get("email"), data.get("name"))


def _select_cols(cfg: dict) -> str:
    cols = [f"{_ident(cfg['id'])} AS giu_id"]
    cols += [f"{_ident(src)} AS {local}" for local, src in cfg["map"].items() if src]
    return ", ".join(cols)


def fetch_teams(giu_user_id: str, only_ids: list[str] | None = None) -> list[dict]:
    cfg = GIU_SCHEMA["teams"]
    sql = f"SELECT {_select_cols(cfg)} FROM {_ident(cfg['table'])} WHERE {_ident(cfg['coach_id'])} = :cid"
    params: dict = {"cid": giu_user_id}
    if only_ids:
        names = []
        for i, tid in enumerate(only_ids):
            params[f"t{i}"] = tid
            names.append(f":t{i}")
        sql += f" AND {_ident(cfg['id'])} IN ({', '.join(names)})"
    with get_giu_engine().connect() as conn:  # read-only: SELECT only
        return [dict(r._mapping) for r in conn.execute(text(sql), params)]


def fetch_players(giu_team_id: str) -> list[dict]:
    cfg = GIU_SCHEMA["players"]
    sql = f"SELECT {_select_cols(cfg)} FROM {_ident(cfg['table'])} WHERE {_ident(cfg['team_id'])} = :tid"
    with get_giu_engine().connect() as conn:
        return [dict(r._mapping) for r in conn.execute(text(sql), {"tid": giu_team_id})]
