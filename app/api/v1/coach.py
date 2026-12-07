from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import coach_user
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.core.security import utcnow
from app.models import Order, Player, Team, User
from app.schemas import PlayerIn, PlayerOut, PlayerUpdate, TeamIn, TeamOut, TeamUpdate

router = APIRouter(prefix="/coach", tags=["Coach: dashboard, teams, players"])


def owned_team(db, team_id: int, user: User) -> Team:
    """Every coach API goes through here: a coach can only ever touch their own teams."""
    t = db.get(Team, team_id)
    if not t or t.deleted_at or t.coach_id != user.id:
        raise AppError(404, "Team not found", "not_found")
    return t


def owned_player(db, player_id: int, user: User) -> Player:
    p = db.get(Player, player_id)
    if not p or p.deleted_at or not db.scalar(
            select(Team.id).where(Team.id == p.team_id, Team.coach_id == user.id, Team.deleted_at.is_(None))):
        raise AppError(404, "Player not found", "not_found")
    return p


def order_brief(o: Order) -> dict:
    return {"id": o.id, "order_number": o.order_number, "status": o.status, "payment_status": o.payment_status,
            "total": o.total, "currency": o.currency, "created_at": o.created_at}


@router.get("/dashboard")
def dashboard(user: User = Depends(coach_user), db=Depends(get_db)):
    team_ids = select(Team.id).where(Team.coach_id == user.id, Team.deleted_at.is_(None))
    teams = db.scalars(select(Team).where(Team.coach_id == user.id, Team.deleted_at.is_(None))
                       .order_by(Team.created_at.desc()).limit(50)).all()
    counts = dict(db.execute(select(Player.team_id, func.count()).where(
        Player.team_id.in_(team_ids), Player.deleted_at.is_(None)).group_by(Player.team_id)).all())
    recent = db.scalars(select(Order).where(Order.user_id == user.id)
                        .order_by(Order.created_at.desc()).limit(5)).all()
    return {
        "team_count": db.scalar(select(func.count()).select_from(team_ids.subquery())) or 0,
        "player_count": db.scalar(select(func.count()).select_from(Player).where(
            Player.team_id.in_(team_ids), Player.deleted_at.is_(None))) or 0,
        "order_count": db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user.id)) or 0,
        "recent_orders": [order_brief(o) for o in recent],
        "teams": [{**TeamOut.model_validate(t).model_dump(mode="json"), "player_count": counts.get(t.id, 0)}
                  for t in teams],
    }


# ---------------- teams ----------------
@router.get("/teams")
def list_teams(params: PageParams = Depends(), source: str | None = None,
               user: User = Depends(coach_user), db=Depends(get_db)):
    stmt = select(Team).where(Team.coach_id == user.id, Team.deleted_at.is_(None))
    if source:
        stmt = stmt.where(Team.source == source)
    return paginate(db, stmt, params, id_col=Team.id,
                    sort_map={"created_at": Team.created_at, "team_name": Team.team_name},
                    search_cols=[Team.team_name, Team.school, Team.state, Team.district],
                    serializer=lambda t: TeamOut.model_validate(t).model_dump(mode="json"))


@router.post("/teams", response_model=TeamOut, status_code=201)
def create_team(body: TeamIn, user: User = Depends(coach_user), db=Depends(get_db)):
    team = Team(**body.model_dump(), coach_id=user.id, source="local")  # coach comes from the token
    db.add(team)
    db.commit()
    return team


@router.get("/teams/{team_id}")
def team_detail(team_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    t = owned_team(db, team_id, user)
    players = db.scalars(select(Player).where(Player.team_id == t.id, Player.deleted_at.is_(None))
                         .order_by(Player.last_name, Player.first_name)).all()
    return {**TeamOut.model_validate(t).model_dump(mode="json"),
            "players": [PlayerOut.model_validate(p).model_dump(mode="json") for p in players]}


@router.put("/teams/{team_id}", response_model=TeamOut)
def update_team(team_id: int, body: TeamUpdate, user: User = Depends(coach_user), db=Depends(get_db)):
    t = owned_team(db, team_id, user)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(t, k, v)
    db.commit()
    return t


@router.delete("/teams/{team_id}", status_code=204)
def delete_team(team_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    """Soft delete: historical orders keep their own snapshots."""
    t = owned_team(db, team_id, user)
    now = utcnow()
    t.deleted_at = now
    for p in db.scalars(select(Player).where(Player.team_id == t.id, Player.deleted_at.is_(None))):
        p.deleted_at = now
    db.commit()


# ---------------- players ----------------
@router.get("/teams/{team_id}/players")
def list_players(team_id: int, params: PageParams = Depends(), user: User = Depends(coach_user),
                 db=Depends(get_db)):
    owned_team(db, team_id, user)
    stmt = select(Player).where(Player.team_id == team_id, Player.deleted_at.is_(None))
    return paginate(db, stmt, params, id_col=Player.id,
                    sort_map={"created_at": Player.created_at, "last_name": Player.last_name,
                              "first_name": Player.first_name, "jersey_number": Player.jersey_number},
                    search_cols=[Player.first_name, Player.last_name, Player.jersey_number],
                    serializer=lambda p: PlayerOut.model_validate(p).model_dump(mode="json"))


@router.post("/teams/{team_id}/players", response_model=PlayerOut, status_code=201)
def add_player(team_id: int, body: PlayerIn, user: User = Depends(coach_user), db=Depends(get_db)):
    owned_team(db, team_id, user)
    p = Player(**body.model_dump(), team_id=team_id)
    db.add(p)
    db.commit()
    return p


@router.get("/players/{player_id}", response_model=PlayerOut)
def get_player(player_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    return owned_player(db, player_id, user)


@router.put("/players/{player_id}", response_model=PlayerOut)
def update_player(player_id: int, body: PlayerUpdate, user: User = Depends(coach_user), db=Depends(get_db)):
    p = owned_player(db, player_id, user)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    db.commit()
    return p


@router.delete("/players/{player_id}", status_code=204)
def delete_player(player_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    p = owned_player(db, player_id, user)
    p.deleted_at = utcnow()
    db.commit()
