"""Player side: enter the team code, see what the coach added, edit it, confirm it."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Player, Team, User
from app.routers.teams import (apply_changes, check_jersey_free, commit, jersey_taken,
                               reset_verification, team_options, utc_now)
from app.security import require_permission
from app.team_schemas import ClaimIn, PlayerOut, PlayerUpdate, TeamOut

router = APIRouter(prefix="/roster", tags=["Player (team code)"])


def team_by_code(db: Session, code: str) -> Team:
    team = db.scalar(select(Team).where(Team.team_code == code.strip().upper()).options(*team_options()))
    if not team:
        raise HTTPException(404, "Team code not found. Please check the code and try again.")
    return team


def my_player(db: Session, user: User, player_id: int) -> Player:
    player = db.get(Player, player_id)
    if not player or player.user_id != user.id:
        raise HTTPException(404, "Player not found.")
    return player


@router.get("/join/{team_code}", response_model=TeamOut)
def see_team(team_code: str, db: Session = Depends(get_db),
             _: User = Depends(require_permission("team.join"))):
    """Everything the coach added: team, all players and uniforms."""
    return team_by_code(db, team_code)


@router.get("/join/{team_code}/players", response_model=list[PlayerOut])
def team_players(team_code: str, db: Session = Depends(get_db),
                 _: User = Depends(require_permission("team.join"))):
    """Enter the team code: the player list of that team."""
    return team_by_code(db, team_code).players


@router.post("/join/{team_code}/claim", response_model=PlayerOut)
def claim_player(team_code: str, data: ClaimIn, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("team.join"))):
    """The player picks his own row from the roster. After this he can edit and verify it."""
    team = team_by_code(db, team_code)
    player = db.get(Player, data.player_id)
    if not player or player.team_id != team.id:
        raise HTTPException(404, "Player not found in this team.")
    if player.user_id == user.id:
        return player
    if player.user_id is not None:
        raise HTTPException(409, "This player is already linked to another account.")
    if db.scalar(select(Player.id).where(Player.team_id == team.id, Player.user_id == user.id).limit(1)):
        raise HTTPException(409, "You are already linked to a player in this team.")
    player.user_id = user.id
    commit(db, "You are already linked to a player in this team.")
    db.refresh(player)
    return player


@router.get("/my-players", response_model=list[PlayerOut])
def my_players(db: Session = Depends(get_db), user: User = Depends(require_permission("team.join"))):
    return db.scalars(select(Player).where(Player.user_id == user.id).order_by(Player.id)).all()


@router.get("/my-teams", response_model=list[TeamOut])
def my_teams(db: Session = Depends(get_db), user: User = Depends(require_permission("team.join"))):
    ids = select(Player.team_id).where(Player.user_id == user.id)
    return db.scalars(select(Team).where(Team.id.in_(ids)).options(*team_options()).order_by(Team.id)).all()


@router.patch("/my-players/{player_id}", response_model=PlayerOut)
def edit_my_player(player_id: int, data: PlayerUpdate, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("team.join"))):
    """Changing anything sets is_verified back to 0: the player confirms again."""
    player = my_player(db, user, player_id)
    if data.jersey_number is not None:
        check_jersey_free(db, player.team_id, data.jersey_number, ignore_player_id=player.id)
    if apply_changes(player, data):
        reset_verification(player)
    commit(db, jersey_taken(data.jersey_number or player.jersey_number))
    db.refresh(player)
    return player


@router.post("/my-players/{player_id}/verify", response_model=PlayerOut)
def verify_my_player(player_id: int, db: Session = Depends(get_db),
                     user: User = Depends(require_permission("team.join"))):
    """The player says: everything is fine. Sets is_verified to 1."""
    player = my_player(db, user, player_id)
    if not player.is_verified:
        player.is_verified = True
        player.verified_at = utc_now()
        db.commit()
        db.refresh(player)
    return player
