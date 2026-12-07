from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.core.security import utcnow
from app.models import Notification, User, UserDevice
from app.schemas import DeviceDeleteIn, DeviceIn

router = APIRouter(tags=["Devices & notifications"])


@router.post("/devices", status_code=201)
def register_device(body: DeviceIn, user: User = Depends(get_current_user), db=Depends(get_db)):
    """Create or move a token to the current user (a shared phone may switch accounts)."""
    d = db.scalar(select(UserDevice).where(UserDevice.fcm_token == body.fcm_token))
    if d:
        d.user_id, d.platform, d.is_active, d.last_seen_at = user.id, body.platform, True, utcnow()
    else:
        d = UserDevice(user_id=user.id, platform=body.platform, fcm_token=body.fcm_token, last_seen_at=utcnow())
        db.add(d)
    db.commit()
    return {"id": d.id, "platform": d.platform, "is_active": d.is_active}


@router.delete("/devices", status_code=204)
def remove_device(body: DeviceDeleteIn, user: User = Depends(get_current_user), db=Depends(get_db)):
    d = db.scalar(select(UserDevice).where(UserDevice.fcm_token == body.fcm_token, UserDevice.user_id == user.id))
    if d:
        db.delete(d)
        db.commit()


def _n(n: Notification) -> dict:
    return {"id": n.id, "type": n.type, "title": n.title, "body": n.body, "data": n.data,
            "is_read": n.is_read, "created_at": n.created_at}


@router.get("/notifications")
def my_notifications(unread_only: bool = False, params: PageParams = Depends(),
                     user: User = Depends(get_current_user), db=Depends(get_db)):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    out = paginate(db, stmt, params, id_col=Notification.id, sort_map={"created_at": Notification.created_at},
                   search_cols=[Notification.title, Notification.body], serializer=_n)
    out["unread_count"] = db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == user.id, Notification.is_read.is_(False))) or 0
    return out


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: int, user: User = Depends(get_current_user), db=Depends(get_db)):
    n = db.get(Notification, notification_id)
    if not n or n.user_id != user.id:
        raise AppError(404, "Notification not found", "not_found")
    n.is_read, n.read_at = True, utcnow()
    db.commit()
    return _n(n)


@router.post("/notifications/read-all")
def mark_all_read(user: User = Depends(get_current_user), db=Depends(get_db)):
    db.execute(update(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False))
               .values(is_read=True, read_at=utcnow()))
    db.commit()
    return {"message": "All notifications marked as read"}
