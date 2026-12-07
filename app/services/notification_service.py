"""In-app notification history + FCM push (iOS & Android) with delivery logging."""
import logging
import uuid
from datetime import datetime

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import utcnow
from app.models import ROLE_SUPERADMIN, Notification, NotificationLog, User, UserDevice

log = logging.getLogger("fcm")
_fcm_ready: bool | None = None


def _init_fcm() -> bool:
    global _fcm_ready
    if _fcm_ready is None:
        if not settings.FCM_CREDENTIALS_FILE:
            _fcm_ready = False
        else:
            import firebase_admin
            from firebase_admin import credentials
            firebase_admin.initialize_app(credentials.Certificate(settings.FCM_CREDENTIALS_FILE))
            _fcm_ready = True
    return _fcm_ready


def _send_push(token: str, title: str, body: str, data: dict | None):
    """Returns (status, error, token_is_invalid)."""
    try:
        if not _init_fcm():
            return "skipped", "FCM not configured", False
        from firebase_admin import exceptions as fb_exc
        from firebase_admin import messaging
        msg = messaging.Message(
            token=token,
            notification=messaging.Notification(title=title, body=body),
            data={k: str(v) for k, v in (data or {}).items()},
        )
        messaging.send(msg)
        return "sent", None, False
    except Exception as exc:  # noqa: BLE001
        invalid = False
        try:
            from firebase_admin import exceptions as fb_exc
            from firebase_admin import messaging
            invalid = isinstance(exc, (messaging.UnregisteredError, messaging.SenderIdMismatchError,
                                       fb_exc.InvalidArgumentError, fb_exc.NotFoundError))
        except Exception:  # noqa: BLE001
            pass
        return "failed", str(exc)[:500], invalid


def notify_users(user_ids: list[int], title: str, body: str, type_: str = "general",
                 data: dict | None = None, batch_id: str | None = None) -> str:
    """Store a notification per user and push it to every active device. Run in a background task."""
    batch_id = batch_id or uuid.uuid4().hex
    try:
        with SessionLocal() as db:
            for uid in user_ids:
                n = Notification(batch_id=batch_id, user_id=uid, type=type_, title=title, body=body, data=data)
                db.add(n)
                db.flush()
                devices = db.scalars(select(UserDevice).where(UserDevice.user_id == uid,
                                                              UserDevice.is_active.is_(True))).all()
                if not devices:
                    db.add(NotificationLog(notification_id=n.id, status="skipped", error="No active devices"))
                for d in devices:
                    status, err, invalid = _send_push(d.fcm_token, title, body, {"type": type_, **(data or {})})
                    db.add(NotificationLog(notification_id=n.id, device_id=d.id, status=status, error=err))
                    if invalid:
                        d.is_active = False  # expired/invalid token
                db.commit()
    except Exception:  # noqa: BLE001
        log.exception("notify_users failed")
    return batch_id


def admin_user_ids(db) -> list[int]:
    return list(db.scalars(select(User.id).where(User.role_id == ROLE_SUPERADMIN, User.is_active.is_(True))))
