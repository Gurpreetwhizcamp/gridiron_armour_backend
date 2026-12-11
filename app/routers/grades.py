from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import Grade, Player, Team, User
from app.roles import SEE_ALL_TEAMS
from app.security import get_current_user, require_permission
from app.team_schemas import GradeOut, GradeSummary, GradeTeams, TeamBrief

router = APIRouter(prefix="/grades", tags=["Grades"])


@router.get("", response_model=list[GradeOut])
def list_grades(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """The dropdown for the team form: send the chosen id as grade_id in POST /teams."""
    return db.scalars(select(Grade).where(Grade.is_active).order_by(Grade.sort_order, Grade.id)).all()


@router.get("/mine", response_model=list[GradeSummary])
def my_grades(db: Session = Depends(get_db), user: User = Depends(require_permission("team.view"))):
    """The grades the coach has teams in, with the number of teams and players in each grade.
    Superadmin and organizer get the grades of all teams."""
    query = (select(Grade.id.label("grade_id"), Grade.name.label("grade_name"),
                    func.count(distinct(Team.id)).label("team_count"),
                    func.count(Player.id).label("player_count"))
             .select_from(Team).join(Grade, Grade.id == Team.grade_id)
             .outerjoin(Player, Player.team_id == Team.id)
             .group_by(Grade.id, Grade.name, Grade.sort_order)
             .order_by(Grade.sort_order, Grade.id))
    if user.role not in SEE_ALL_TEAMS:
        query = query.where(Team.creator_id == user.id)
    return [dict(row._mapping) for row in db.execute(query).all()]


@router.get("/{grade_id}/teams", response_model=GradeTeams)
def grade_teams(grade_id: int, db: Session = Depends(get_db),
                user: User = Depends(require_permission("team.view"))):
    """All teams of the coach in this grade, each with player_count, and the totals of the grade."""
    grade = db.get(Grade, grade_id)
    if not grade:
        raise HTTPException(404, "Grade not found.")
    query = select(Team).where(Team.grade_id == grade_id).options(selectinload(Team.players))
    if user.role not in SEE_ALL_TEAMS:
        query = query.where(Team.creator_id == user.id)
    teams = db.scalars(query.order_by(Team.team_name, Team.id)).all()
    return {"grade_id": grade.id, "grade_name": grade.name, "team_count": len(teams),
            "player_count": sum(t.player_count for t in teams),
            "teams": [TeamBrief.model_validate(t) for t in teams]}
