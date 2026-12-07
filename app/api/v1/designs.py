from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import coach_user, get_current_user
from app.api.v1.coach import owned_team
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.core.security import utcnow
from app.models import ROLE_SUPERADMIN, UniformDesign, User
from app.schemas import DesignOut
from app.services import storage

router = APIRouter(prefix="/designs", tags=["Uniform designs"])


def _out(d: UniformDesign) -> dict:
    return {**DesignOut.model_validate(d).model_dump(mode="json"),
            "png_url": f"/api/v1/designs/{d.id}/png", "json_url": f"/api/v1/designs/{d.id}/json"}


def _owned(db, design_id: int, user: User, allow_admin: bool = False) -> UniformDesign:
    d = db.get(UniformDesign, design_id)
    if not d or d.deleted_at or not (d.coach_id == user.id or (allow_admin and user.role_id == ROLE_SUPERADMIN)):
        raise AppError(404, "Design not found", "not_found")
    return d


@router.post("", status_code=201)
def create_design(team_id: int = Form(...), design_name: str = Form(..., min_length=1, max_length=150),
                  png: UploadFile = File(...), json_file: UploadFile = File(...),
                  user: User = Depends(coach_user), db=Depends(get_db)):
    owned_team(db, team_id, user)
    png_path = storage.save_png(png, f"uniforms/{user.id}")
    try:
        json_path, parsed = storage.save_json(json_file, f"uniforms/{user.id}")
    except AppError:
        storage.delete_file(png_path)
        raise
    d = UniformDesign(coach_id=user.id, team_id=team_id, design_name=design_name.strip(),
                      png_file_path=png_path, json_file_path=json_path, customization_data=parsed)
    db.add(d)
    db.commit()
    return _out(d)


@router.get("")
def list_designs(team_id: int | None = None, params: PageParams = Depends(),
                 user: User = Depends(coach_user), db=Depends(get_db)):
    stmt = select(UniformDesign).where(UniformDesign.coach_id == user.id, UniformDesign.deleted_at.is_(None))
    if team_id:
        owned_team(db, team_id, user)
        stmt = stmt.where(UniformDesign.team_id == team_id)
    return paginate(db, stmt, params, id_col=UniformDesign.id,
                    sort_map={"created_at": UniformDesign.created_at, "design_name": UniformDesign.design_name},
                    search_cols=[UniformDesign.design_name], serializer=_out)


@router.get("/{design_id}")
def get_design(design_id: int, user: User = Depends(get_current_user), db=Depends(get_db)):
    return _out(_owned(db, design_id, user, allow_admin=True))


@router.put("/{design_id}")
def update_design(design_id: int, design_name: str | None = Form(None, max_length=150),
                  png: UploadFile | None = File(None), json_file: UploadFile | None = File(None),
                  user: User = Depends(coach_user), db=Depends(get_db)):
    """New files get new names; old files are kept because placed orders snapshot their paths."""
    d = _owned(db, design_id, user)
    if design_name:
        d.design_name = design_name.strip()
    if png:
        d.png_file_path = storage.save_png(png, f"uniforms/{user.id}")
    if json_file:
        d.json_file_path, d.customization_data = storage.save_json(json_file, f"uniforms/{user.id}")
    db.commit()
    return _out(d)


@router.delete("/{design_id}", status_code=204)
def delete_design(design_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    d = _owned(db, design_id, user)
    d.deleted_at = utcnow()  # soft delete: orders reference designs
    d.status = "deleted"
    db.commit()


def _file(db, design_id: int, user: User, kind: str):
    d = _owned(db, design_id, user, allow_admin=True)
    rel = d.png_file_path if kind == "png" else d.json_file_path
    path = storage.resolve(rel)
    if not path.is_file():
        raise AppError(404, "File missing", "not_found")
    return FileResponse(path, media_type="image/png" if kind == "png" else "application/json",
                        headers={"Cache-Control": "private, max-age=300"})


@router.get("/{design_id}/png")
def design_png(design_id: int, user: User = Depends(get_current_user), db=Depends(get_db)):
    return _file(db, design_id, user, "png")  # private: owner or superadmin only


@router.get("/{design_id}/json")
def design_json(design_id: int, user: User = Depends(get_current_user), db=Depends(get_db)):
    return _file(db, design_id, user, "json")
