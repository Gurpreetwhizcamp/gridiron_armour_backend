import math

from fastapi import Query
from sqlalchemy import func, or_, select


class PageParams:
    def __init__(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=1, le=100),
        search: str | None = Query(None, max_length=100),
        sort_by: str | None = None,
        sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    ):
        self.page = page
        self.page_size = page_size
        self.search = search
        self.sort_by = sort_by
        self.sort_order = sort_order


def paginate(db, stmt, params: PageParams, *, id_col, sort_map: dict | None = None,
             search_cols: list | None = None, serializer=None) -> dict:
    """Apply search, stable sorting and pagination to a `select(...)` statement."""
    if params.search and search_cols:
        like = f"%{params.search.strip()}%"
        stmt = stmt.where(or_(*[c.ilike(like) for c in search_cols]))

    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0

    sort_map = sort_map or {"id": id_col}
    col = sort_map.get(params.sort_by or "", None)
    if col is None:
        col = sort_map.get("created_at", id_col)
    primary = col.asc() if params.sort_order == "asc" else col.desc()
    stmt = stmt.order_by(primary, id_col.desc())  # id tiebreaker => stable paging

    rows = db.scalars(stmt.offset((params.page - 1) * params.page_size).limit(params.page_size)).unique().all()
    items = [serializer(r) if serializer else r for r in rows]
    return {
        "items": items,
        "page": params.page,
        "page_size": params.page_size,
        "total_records": total,
        "total_pages": math.ceil(total / params.page_size) if total else 0,
    }
