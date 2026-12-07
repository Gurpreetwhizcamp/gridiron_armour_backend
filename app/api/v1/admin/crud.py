"""Generic admin CRUD factory (list with pagination/search/sort, create, read, update, delete)."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate


def build_crud_router(*, prefix, tag, model, create_schema, update_schema, out_schema, permission,
                      search_cols, sort_map=None, extra_filters=(), before_save=None):
    r = APIRouter(prefix=prefix, tags=[tag], dependencies=[Depends(require_permission(permission))])

    def ser(o):
        return out_schema.model_validate(o).model_dump(mode="json")

    def get_or_404(db, oid):
        o = db.get(model, oid)
        if not o:
            raise AppError(404, f"{tag} not found", "not_found")
        return o

    def commit(db):
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise AppError(409, "Duplicate value or the record is still referenced elsewhere", "conflict")

    @r.get("")
    def list_items(params: PageParams = Depends(), is_active: bool | None = None, db=Depends(get_db)):
        stmt = select(model)
        if is_active is not None and hasattr(model, "is_active"):
            stmt = stmt.where(model.is_active.is_(is_active))
        return paginate(db, stmt, params, id_col=model.id,
                        sort_map=sort_map or {"created_at": model.created_at}, search_cols=search_cols,
                        serializer=ser)

    @r.post("", status_code=201)
    def create_item(body: create_schema, db=Depends(get_db)):
        data = body.model_dump()
        if before_save:
            data = before_save(db, data, None)
        obj = model(**data)
        db.add(obj)
        commit(db)
        return ser(obj)

    @r.get("/{item_id}")
    def get_item(item_id: int, db=Depends(get_db)):
        return ser(get_or_404(db, item_id))

    @r.put("/{item_id}")
    def update_item(item_id: int, body: update_schema, db=Depends(get_db)):
        obj = get_or_404(db, item_id)
        data = body.model_dump(exclude_unset=True)
        if before_save:
            data = before_save(db, data, obj)
        for k, v in data.items():
            setattr(obj, k, v)
        commit(db)
        return ser(obj)

    @r.delete("/{item_id}", status_code=204)
    def delete_item(item_id: int, db=Depends(get_db)):
        obj = get_or_404(db, item_id)
        db.delete(obj)
        commit(db)  # 409 if referenced; disable it instead (is_active=false)

    return r
