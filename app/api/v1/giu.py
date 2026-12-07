from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import coach_user
from app.core.database import get_db
from app.core.errors import AppError
from app.models import GiuAccountLink, GiuImportLog, Player, Team, User
from app.schemas import GiuImportIn, GiuLoginIn
from app.services import giu_service

router = APIRouter(prefix="/giu", tags=["GIU connection & import"])


def _link(db, user: User) -> GiuAccountLink:
    link = db.scalar(select(GiuAccountLink).where(GiuAccountLink.user_id == user.id))
    if not link:
        raise AppError(400, "Connect your GIU account first", "giu_not_linked")
    return link


@router.post("/connect")
def connect(body: GiuLoginIn, user: User = Depends(coach_user), db=Depends(get_db)):
    """Validate credentials through GIU's real auth, then link the identity to this user."""
    ident = giu_service.authenticate(body.identifier, body.password)
    existing = db.scalar(select(GiuAccountLink).where(GiuAccountLink.giu_user_id == ident.giu_user_id))
    if existing and existing.user_id != user.id:
        raise AppError(409, "This GIU account is already linked to another user", "giu_already_linked")
    link = db.scalar(select(GiuAccountLink).where(GiuAccountLink.user_id == user.id))
    if link and link.giu_user_id != ident.giu_user_id:
        raise AppError(409, "A different GIU account is already linked; disconnect it first", "giu_already_linked")
    if not link:
        db.add(GiuAccountLink(user_id=user.id, giu_user_id=ident.giu_user_id, giu_email=ident.email))
        db.commit()
    return {"connected": True, "giu_email": ident.email}


@router.get("/status")
def status(user: User = Depends(coach_user), db=Depends(get_db)):
    link = db.scalar(select(GiuAccountLink).where(GiuAccountLink.user_id == user.id))
    return {"connected": bool(link), "giu_email": link.giu_email if link else None,
            "linked_at": link.linked_at if link else None}


@router.delete("/disconnect", status_code=204)
def disconnect(user: User = Depends(coach_user), db=Depends(get_db)):
    link = db.scalar(select(GiuAccountLink).where(GiuAccountLink.user_id == user.id))
    if link:  # imported teams stay; only the link is removed
        db.delete(link)
        db.commit()


@router.get("/teams")
def available_teams(user: User = Depends(coach_user), db=Depends(get_db)):
    """GIU teams of this coach, flagged with whether they were already imported."""
    link = _link(db, user)
    teams = giu_service.fetch_teams(link.giu_user_id)
    imported = {t.giu_team_id: t.id for t in db.scalars(select(Team).where(
        Team.coach_id == user.id, Team.giu_team_id.is_not(None), Team.deleted_at.is_(None)))}
    return {"items": [{**t, "giu_id": str(t["giu_id"]), "already_imported": str(t["giu_id"]) in imported,
                       "local_team_id": imported.get(str(t["giu_id"]))} for t in teams]}


@router.post("/import")
def import_teams(body: GiuImportIn, user: User = Depends(coach_user), db=Depends(get_db)):
    link = _link(db, user)
    wanted = [str(i) for i in body.giu_team_ids]
    # fetch filters by the linked coach, so a coach can never import someone else's team
    found = {str(t["giu_id"]): t for t in giu_service.fetch_teams(link.giu_user_id, wanted)}
    results = []
    for gid in wanted:
        gteam = found.get(gid)
        if not gteam:
            db.add(GiuImportLog(coach_id=user.id, giu_team_id=gid, import_status="failed",
                                error_message="Team not found for this GIU account"))
            db.commit()
            results.append({"giu_team_id": gid, "status": "failed", "error": "Team not found"})
            continue
        existing = db.scalar(select(Team).where(Team.coach_id == user.id, Team.giu_team_id == gid,
                                                Team.deleted_at.is_(None)))
        if existing:
            db.add(GiuImportLog(coach_id=user.id, giu_team_id=gid, local_team_id=existing.id,
                                import_status="skipped", error_message="Already imported"))
            db.commit()
            results.append({"giu_team_id": gid, "status": "skipped", "local_team_id": existing.id})
            continue
        try:
            with db.begin_nested():  # all-or-nothing per team
                fields = {k: gteam.get(k) for k in ("team_name", "state", "conference", "district", "school", "grade")}
                if fields.get("grade") is not None:
                    fields["grade"] = str(fields["grade"])
                team = Team(coach_id=user.id, source="giu", giu_team_id=gid, **fields)
                db.add(team)
                db.flush()
                count = 0
                for gp in giu_service.fetch_players(gid):
                    db.add(Player(team_id=team.id, giu_player_id=str(gp["giu_id"]),
                                  **{k: (None if gp.get(k) is None else str(gp[k])) for k in (
                                      "first_name", "last_name", "jersey_number", "pant_size",
                                      "jersey_size", "sock_size")}))
                    count += 1
            db.add(GiuImportLog(coach_id=user.id, giu_team_id=gid, local_team_id=team.id, import_status="success"))
            db.commit()
            results.append({"giu_team_id": gid, "status": "success", "local_team_id": team.id, "players": count})
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            db.add(GiuImportLog(coach_id=user.id, giu_team_id=gid, import_status="failed",
                                error_message=str(exc)[:1000]))
            db.commit()
            results.append({"giu_team_id": gid, "status": "failed", "error": "Import failed"})
    return {"results": results}


@router.get("/import-logs")
def import_logs(user: User = Depends(coach_user), db=Depends(get_db)):
    rows = db.scalars(select(GiuImportLog).where(GiuImportLog.coach_id == user.id)
                      .order_by(GiuImportLog.id.desc()).limit(100)).all()
    return {"items": [{"id": r.id, "giu_team_id": r.giu_team_id, "local_team_id": r.local_team_id,
                       "status": r.import_status, "error": r.error_message, "imported_at": r.imported_at}
                      for r in rows]}
