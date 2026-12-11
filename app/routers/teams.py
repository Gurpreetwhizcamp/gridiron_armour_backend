import json
from typing import Literal

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import CustomizerAsset, Grade, Player, Sport, Team, UniformCustomizer, User
from app.roles import SEE_ALL_TEAMS
from app.security import require_permission
from app.team_code import new_team_code
from app.storage import (ASSETS, DESIGNS, delete_upload, read_image, write_upload)
from app.team_schemas import (MAX_CUSTOMIZATION_BYTES, AssetOut, DesignCreate, DesignOut,
                              DesignUpdate, PlayerCreate, PlayerOut, PlayerUpdate,
                              TeamCreate, TeamOut, TeamUpdate, VerifyIn)

router = APIRouter(prefix="/teams", tags=["Teams"])

# Fields that may be empty in a PATCH body only by leaving them out
REQUIRED = {"team_name", "first_name", "last_name", "jersey_number",
            "jersey_size", "pant_size", "sock_size", "design_name", "layers_version"}
MAX_ASSETS_PER_TEAM = 100


# ---------- helpers ----------

def team_options():
    return (selectinload(Team.players), selectinload(Team.uniform_customizers), selectinload(Team.assets))


def team_files(team: Team) -> list[tuple[str, str | None]]:
    """Every uploaded file of a team, so they can be removed when the team is deleted."""
    files = [(ASSETS, a.file_name) for a in team.assets]
    for d in team.uniform_customizers:
        files += [(DESIGNS, d.preview_front), (DESIGNS, d.preview_back)]
    return files


def like_text(text: str) -> str:
    """So a % or _ typed by the user is searched as a normal letter."""
    return text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_team(db: Session, user: User, team_id: int) -> Team:
    """A coach gets 404 for a team that is not theirs. Superadmin and organizer see all."""
    team = db.scalar(select(Team).where(Team.id == team_id).options(*team_options()))
    if not team or (user.role not in SEE_ALL_TEAMS and team.creator_id != user.id):
        raise HTTPException(404, "Team not found.")
    return team


def apply_changes(row, data) -> bool:
    """Returns True when some value really changed."""
    changed = False
    for name, value in data.model_dump(exclude_unset=True).items():
        if value is None and name in REQUIRED:
            raise HTTPException(422, f"{name.replace('_', ' ').capitalize()} cannot be empty.")
        if getattr(row, name) != value:
            changed = True
            setattr(row, name, value)
    return changed


def reset_verification(player: Player) -> None:
    """The details changed, so the player has to confirm them again."""
    player.is_verified = False
    player.verified_at = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def commit(db: Session, message: str = "This change conflicts with existing data.") -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, message)


def check_jersey_free(db: Session, team_id: int, number: int, ignore_player_id: int | None = None):
    query = select(Player.id).where(Player.team_id == team_id, Player.jersey_number == number)
    if ignore_player_id:
        query = query.where(Player.id != ignore_player_id)
    if db.scalar(query.limit(1)):
        raise HTTPException(409, f"Jersey number {number} is already used in this team.")


def check_grade(db: Session, grade_id: int | None) -> None:
    if grade_id is not None:
        grade = db.get(Grade, grade_id)
        if not grade or not grade.is_active:
            raise HTTPException(422, "Please select a valid grade.")


def check_team_free(db: Session, creator_id: int, team_name: str, grade_id: int | None,
                    ignore_team_id: int | None = None) -> None:
    """One coach cannot have the same team name twice in the same grade (any letter case)."""
    if grade_id is None:
        return
    query = select(Team.id).where(Team.creator_id == creator_id, Team.grade_id == grade_id,
                                  func.lower(Team.team_name) == team_name.strip().lower())
    if ignore_team_id:
        query = query.where(Team.id != ignore_team_id)
    if db.scalar(query.limit(1)):
        grade = db.get(Grade, grade_id)
        raise HTTPException(409, f'The team "{team_name.strip()}" already exists in the grade "{grade.name}".')


def jersey_taken(number: int) -> str:
    return f"Jersey number {number} is already used in this team."


# ---------- teams ----------

@router.post("", response_model=TeamOut, status_code=201)
def create_team(data: TeamCreate, db: Session = Depends(get_db),
                user: User = Depends(require_permission("team.manage"))):
    check_grade(db, data.grade_id)
    check_team_free(db, user.id, data.team_name, data.grade_id)
    for _ in range(5):  # a clash on the unique code is very unlikely; just try another code
        team = Team(**data.model_dump(), creator_id=user.id, team_code=new_team_code())
        db.add(team)
        try:
            db.commit()
            return get_team(db, user, team.id)
        except IntegrityError:
            db.rollback()
            check_team_free(db, user.id, data.team_name, data.grade_id)  # same name sent twice at once
    raise HTTPException(500, "Could not create a team code. Please try again.")


@router.get("", response_model=list[TeamOut])
def list_teams(search: str | None = Query(None, max_length=100), state: str | None = None,
               creator_id: int | None = None, skip: int = Query(0, ge=0),
               limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db),
               user: User = Depends(require_permission("team.view"))):
    """Teams with player_count, all players and all uniforms."""
    query = select(Team).options(*team_options())
    if user.role not in SEE_ALL_TEAMS:
        query = query.where(Team.creator_id == user.id)
    if creator_id is not None:
        query = query.where(Team.creator_id == creator_id)
    if state:
        query = query.where(Team.state == state)
    if search:
        query = query.where(Team.team_name.like(f"%{search}%"))
    return db.scalars(query.order_by(Team.id.desc()).offset(skip).limit(limit)).all()


@router.get("/by-name/{team_name}", response_model=list[TeamOut])
def teams_by_name(team_name: str, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("team.view"))):
    """Enter a team name: teams with that name (partial match, any letter case) and all their
    details: players, and the saved uniform designs. A coach gets only his own teams."""
    query = select(Team).options(*team_options()).where(Team.team_name.like(f"%{like_text(team_name)}%", escape="\\"))
    if user.role not in SEE_ALL_TEAMS:
        query = query.where(Team.creator_id == user.id)
    return db.scalars(query.order_by(Team.team_name, Team.id)).all()


def team_by_code(db: Session, user: User, team_code: str) -> Team:
    team = db.scalar(select(Team).where(Team.team_code == team_code.strip().upper()).options(*team_options()))
    if not team or (user.role not in SEE_ALL_TEAMS and team.creator_id != user.id):
        raise HTTPException(404, "Team code not found.")
    return team


@router.get("/by-code/{team_code}", response_model=TeamOut)
def team_by_code_details(team_code: str, db: Session = Depends(get_db),
                         user: User = Depends(require_permission("team.view"))):
    return team_by_code(db, user, team_code)


@router.get("/by-code/{team_code}/players", response_model=list[PlayerOut])
def players_by_code(team_code: str, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("roster.view"))):
    """Enter a team code: the player list of that team."""
    return team_by_code(db, user, team_code).players


@router.get("/{team_id}", response_model=TeamOut)
def team_details(team_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("team.view"))):
    return get_team(db, user, team_id)


@router.patch("/{team_id}", response_model=TeamOut)
def update_team(team_id: int, data: TeamUpdate, db: Session = Depends(get_db),
                user: User = Depends(require_permission("team.manage"))):
    team = get_team(db, user, team_id)
    check_grade(db, data.grade_id)
    grade_id = data.grade_id if "grade_id" in data.model_fields_set else team.grade_id
    check_team_free(db, team.creator_id, data.team_name or team.team_name, grade_id, ignore_team_id=team.id)
    apply_changes(team, data)
    commit(db, "This team name already exists in this grade.")
    db.refresh(team)
    return team


@router.post("/{team_id}/regenerate-code", response_model=TeamOut)
def regenerate_code(team_id: int, db: Session = Depends(get_db),
                    user: User = Depends(require_permission("team.manage"))):
    """Use when the code was shared with the wrong people. Linked players stay linked."""
    team = get_team(db, user, team_id)
    for _ in range(5):
        team.team_code = new_team_code()
        try:
            db.commit()
            db.refresh(team)
            return team
        except IntegrityError:
            db.rollback()
            team = get_team(db, user, team_id)
    raise HTTPException(500, "Could not create a team code. Please try again.")


@router.delete("/{team_id}")
def delete_team(team_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission("team.manage"))):
    team = get_team(db, user, team_id)
    files = team_files(team)
    db.delete(team)
    db.commit()
    for folder, name in files:
        delete_upload(folder, name)
    return {"success": True, "message": "Team deleted successfully."}


# ---------- players (roster entries) ----------

def get_player(db: Session, team: Team, player_id: int) -> Player:
    player = db.get(Player, player_id)
    if not player or player.team_id != team.id:
        raise HTTPException(404, "Player not found.")
    return player


@router.post("/{team_id}/players", response_model=PlayerOut, status_code=201)
def add_player(team_id: int, data: PlayerCreate, db: Session = Depends(get_db),
               user: User = Depends(require_permission("roster.manage"))):
    team = get_team(db, user, team_id)
    check_jersey_free(db, team.id, data.jersey_number)
    player = Player(**data.model_dump(), team_id=team.id)
    db.add(player)
    commit(db, jersey_taken(data.jersey_number))  # also catches two requests at the same time
    return player


@router.get("/{team_id}/players", response_model=list[PlayerOut])
def list_players(team_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("roster.view"))):
    return get_team(db, user, team_id).players


@router.get("/{team_id}/players/{player_id}", response_model=PlayerOut)
def player_details(team_id: int, player_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("roster.view"))):
    return get_player(db, get_team(db, user, team_id), player_id)


@router.patch("/{team_id}/players/{player_id}", response_model=PlayerOut)
def update_player(team_id: int, player_id: int, data: PlayerUpdate, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("roster.manage"))):
    player = get_player(db, get_team(db, user, team_id), player_id)
    if data.jersey_number is not None:
        check_jersey_free(db, player.team_id, data.jersey_number, ignore_player_id=player.id)
    if apply_changes(player, data):
        reset_verification(player)
    commit(db, jersey_taken(data.jersey_number or player.jersey_number))
    db.refresh(player)
    return player


@router.post("/{team_id}/players/{player_id}/unlink", response_model=PlayerOut)
def unlink_player(team_id: int, player_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("roster.manage"))):
    """Removes the login link (for example someone claimed the wrong player)."""
    player = get_player(db, get_team(db, user, team_id), player_id)
    player.user_id = None
    reset_verification(player)
    db.commit()
    db.refresh(player)
    return player


@router.delete("/{team_id}/players/{player_id}")
def delete_player(team_id: int, player_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("roster.manage"))):
    db.delete(get_player(db, get_team(db, user, team_id), player_id))
    db.commit()
    return {"success": True, "message": "Player removed successfully."}


# ---------- uniform designs ----------

def check_sport(db: Session, sport_id: int | None) -> None:
    if sport_id is not None:
        sport = db.get(Sport, sport_id)
        if not sport or not sport.is_active:
            raise HTTPException(422, "Please select a valid sport.")


def get_design(db: Session, team: Team, design_id: int) -> UniformCustomizer:
    design = db.get(UniformCustomizer, design_id)
    if not design or design.team_id != team.id:
        raise HTTPException(404, "Uniform design not found.")
    return design


@router.post("/{team_id}/designs", response_model=DesignOut, status_code=201)
def add_design(team_id: int, data: DesignCreate, db: Session = Depends(get_db),
               user: User = Depends(require_permission("design.manage"))):
    team = get_team(db, user, team_id)
    check_sport(db, data.sport_id)
    values = data.model_dump()
    values["customization"] = values["customization"] if values["customization"] is not None else {}
    if values["layers_version"] is None:
        del values["layers_version"]
    design = UniformCustomizer(**values, team_id=team.id, creator_id=user.id)
    db.add(design)
    db.commit()
    return design


@router.get("/{team_id}/designs", response_model=list[DesignOut])
def list_designs(team_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("design.view"))):
    return get_team(db, user, team_id).uniform_customizers


@router.get("/{team_id}/designs/{design_id}", response_model=DesignOut)
def design_details(team_id: int, design_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("design.view"))):
    return get_design(db, get_team(db, user, team_id), design_id)


@router.patch("/{team_id}/designs/{design_id}", response_model=DesignOut)
def update_design(team_id: int, design_id: int, data: DesignUpdate, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("design.manage"))):
    design = get_design(db, get_team(db, user, team_id), design_id)
    check_sport(db, data.sport_id)
    apply_changes(design, data)
    if design.customization is None:
        design.customization = {}  # customization: null clears it
    db.commit()
    db.refresh(design)
    return design


@router.delete("/{team_id}/designs/{design_id}")
def delete_design(team_id: int, design_id: int, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("design.manage"))):
    design = get_design(db, get_team(db, user, team_id), design_id)
    files = [design.preview_front, design.preview_back]
    db.delete(design)
    db.commit()
    for name in files:
        delete_upload(DESIGNS, name)
    return {"success": True, "message": "Uniform design deleted successfully."}


def read_layers(file: UploadFile):
    """The customizer's JSON file. Any JSON object or list is accepted and stored as it is."""
    data = file.file.read(MAX_CUSTOMIZATION_BYTES + 1)
    if len(data) > MAX_CUSTOMIZATION_BYTES:
        raise HTTPException(413, f"Layers file must be smaller than {MAX_CUSTOMIZATION_BYTES // 1000} KB.")
    try:
        layers = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(400, "The layers file is not valid JSON.")
    if not isinstance(layers, (dict, list)):
        raise HTTPException(400, "The layers file must contain a JSON object or list.")
    return layers


@router.put("/{team_id}/designs/{design_id}/artwork", response_model=DesignOut)
def upload_artwork(
    team_id: int, design_id: int,
    preview_front: UploadFile | None = File(None),
    preview_back: UploadFile | None = File(None),
    layers: UploadFile | None = File(None),
    layers_version: int | None = Form(None, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("design.manage")),
):
    """What the customizer produces: front PNG, back PNG and the layers JSON file (form-data).
    Send any of them; the ones not sent stay as they are."""
    design = get_design(db, get_team(db, user, team_id), design_id)
    if not (preview_front or preview_back or layers):
        raise HTTPException(422, "Please send at least one file.")

    # check everything first, so a rejected request leaves nothing behind
    front = read_image(preview_front, {"png"}, "PNG") if preview_front else None
    back = read_image(preview_back, {"png"}, "PNG") if preview_back else None
    parsed = read_layers(layers) if layers else None

    old = []
    if front:
        old.append(design.preview_front)
        design.preview_front = write_upload(DESIGNS, *front)
    if back:
        old.append(design.preview_back)
        design.preview_back = write_upload(DESIGNS, *back)
    if parsed is not None:
        design.customization = parsed
    if layers_version:
        design.layers_version = layers_version
    db.commit()
    for name in old:
        delete_upload(DESIGNS, name)
    db.refresh(design)
    return design


# ---------- logos and sponsor images ----------

@router.post("/{team_id}/assets", response_model=AssetOut, status_code=201)
def upload_asset(team_id: int, kind: Literal["logo", "sponsor"] = Form(...),
                 file: UploadFile = File(...), db: Session = Depends(get_db),
                 user: User = Depends(require_permission("design.manage"))):
    """Upload a logo or sponsor image (PNG, JPG or WEBP). Use the returned id or file_url in the layers."""
    team = get_team(db, user, team_id)
    if db.scalar(select(func.count()).select_from(CustomizerAsset).where(CustomizerAsset.team_id == team.id)) >= MAX_ASSETS_PER_TEAM:
        raise HTTPException(409, f"A team can have at most {MAX_ASSETS_PER_TEAM} images.")
    data, extension = read_image(file, {"png", "jpg", "webp"}, "PNG, JPG or WEBP")
    asset = CustomizerAsset(team_id=team.id, uploaded_by=user.id, kind=kind,
                        original_name=(file.filename or f"{kind}.{extension}")[:150],
                        file_name=write_upload(ASSETS, data, extension), size_bytes=len(data))
    db.add(asset)
    db.commit()
    return asset


@router.get("/{team_id}/assets", response_model=list[AssetOut])
def list_assets(team_id: int, kind: Literal["logo", "sponsor"] | None = None,
                db: Session = Depends(get_db),
                user: User = Depends(require_permission("design.view"))):
    assets = get_team(db, user, team_id).assets
    return [a for a in assets if kind is None or a.kind == kind]


@router.delete("/{team_id}/assets/{asset_id}")
def delete_asset(team_id: int, asset_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("design.manage"))):
    team = get_team(db, user, team_id)
    asset = db.get(CustomizerAsset, asset_id)
    if not asset or asset.team_id != team.id:
        raise HTTPException(404, "Image not found.")
    name = asset.file_name
    db.delete(asset)
    db.commit()
    delete_upload(ASSETS, name)
    return {"success": True, "message": "Image deleted successfully."}


# ---------- one player by id (roster_id) ----------

players_router = APIRouter(prefix="/players", tags=["Players"])


def player_for(db: Session, user: User, player_id: int) -> Player:
    """The player, but only if the user may see the team of this player."""
    player = db.get(Player, player_id)
    if not player:
        raise HTTPException(404, "Player not found.")
    get_team(db, user, player.team_id)  # 404 when the team is not his
    return player


@players_router.get("/{player_id}", response_model=PlayerOut)
def player_by_id(player_id: int, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("roster.view"))):
    """All details of one player: name, jersey number, jersey / pant / sock size, is_verified."""
    return player_for(db, user, player_id)


@players_router.patch("/{player_id}", response_model=PlayerOut)
def update_player_by_id(player_id: int, data: PlayerUpdate, db: Session = Depends(get_db),
                        user: User = Depends(require_permission("roster.manage"))):
    player = player_for(db, user, player_id)
    if data.jersey_number is not None:
        check_jersey_free(db, player.team_id, data.jersey_number, ignore_player_id=player.id)
    if apply_changes(player, data):
        reset_verification(player)
    commit(db, jersey_taken(data.jersey_number or player.jersey_number))
    db.refresh(player)
    return player


@players_router.patch("/{player_id}/verify", response_model=PlayerOut)
def set_verified(player_id: int, data: VerifyIn, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("roster.manage"))):
    """Pass the player id and is_verified true (or false). It is saved in the players table."""
    player = player_for(db, user, player_id)
    player.is_verified = data.is_verified
    player.verified_at = utc_now() if data.is_verified else None
    db.commit()
    db.refresh(player)
    return player
