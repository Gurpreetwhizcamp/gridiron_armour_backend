import uuid
from datetime import date, datetime, time

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import require_permission
from app.api.v1.admin.crud import build_crud_router
from app.api.v1.orders import order_out
from app.core.database import get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.models import (ROLE_COACH, ROLE_PLAYER, ROLE_SUPERADMIN, ApplicationSetting, Coupon, Notification,
                        NotificationLog, Order, Payment, Permission, Player, Product, Refund, Role, Team, User)
from app.schemas import (CoachStatusIn, CouponIn, CouponOut, CouponUpdate, OrderStatusIn, PermissionIn,
                         PlayerOut, RefundIn, RoleIn, RolePermissionsIn, RoleUpdate, SendNotificationIn,
                         SettingsIn, TeamOut, UserOut)
from app.services import order_service as os_
from app.services import stripe_service
from app.services.notification_service import notify_users
from app.services.settings_service import DEFAULT_SETTINGS, all_settings, money

# ======================= dashboard =======================
dashboard = APIRouter(prefix="/admin/dashboard", tags=["Admin: Dashboard"],
                      dependencies=[Depends(require_permission("dashboard.view"))])


@dashboard.get("")
def admin_dashboard(db=Depends(get_db)):
    def count(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    paid = Order.payment_status == "paid"
    revenue = db.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(paid)) or 0
    by_payment = dict(db.execute(select(Payment.status, func.count()).group_by(Payment.status)).all())
    by_order = dict(db.execute(select(Order.status, func.count()).group_by(Order.status)).all())
    recent = db.scalars(select(Order).order_by(Order.created_at.desc()).limit(10)).all()
    return {
        "counts": {"coaches": count(User, User.role_id == ROLE_COACH),
                   "players": count(Player, Player.deleted_at.is_(None)),
                   "teams": count(Team, Team.deleted_at.is_(None)),
                   "products": count(Product, Product.deleted_at.is_(None)), "orders": count(Order)},
        "revenue": {"total_paid": revenue, "currency": all_settings(db)["currency"]},
        "payment_status_summary": by_payment, "order_status_summary": by_order,
        "orders_needing_review": count(Order, Order.needs_review.is_(True)),
        "recent_orders": [order_out(o, detail=False) for o in recent],
    }


# ======================= roles & permissions =======================
roles = APIRouter(prefix="/admin/roles", tags=["Admin: Roles & permissions"],
                  dependencies=[Depends(require_permission("roles.manage"))])
PROTECTED_ROLES = {ROLE_SUPERADMIN, ROLE_COACH, ROLE_PLAYER}


def _role_out(r: Role) -> dict:
    return {"id": r.id, "name": r.name, "description": r.description,
            "permissions": [{"id": p.id, "code": p.code} for p in r.permissions]}


@roles.get("")
def list_roles(db=Depends(get_db)):
    return {"items": [_role_out(r) for r in db.scalars(select(Role).order_by(Role.id))]}


@roles.post("", status_code=201)
def create_role(body: RoleIn, db=Depends(get_db)):
    next_id = (db.scalar(select(func.max(Role.id))) or 0) + 1
    r = Role(id=next_id, name=body.name.strip(), description=body.description)
    db.add(r)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "Role name already exists", "conflict")
    return _role_out(r)


@roles.put("/{role_id}")
def update_role(role_id: int, body: RoleUpdate, db=Depends(get_db)):
    r = db.get(Role, role_id)
    if not r:
        raise AppError(404, "Role not found", "not_found")
    if role_id in PROTECTED_ROLES and body.name and body.name != r.name:
        raise AppError(400, "Built-in roles cannot be renamed", "protected")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(r, k, v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "Role name already exists", "conflict")
    return _role_out(r)


@roles.delete("/{role_id}", status_code=204)
def delete_role(role_id: int, db=Depends(get_db)):
    r = db.get(Role, role_id)
    if not r:
        raise AppError(404, "Role not found", "not_found")
    if role_id in PROTECTED_ROLES:
        raise AppError(400, "Built-in roles cannot be deleted", "protected")
    if db.scalar(select(func.count()).select_from(User).where(User.role_id == role_id)):
        raise AppError(409, "Role is assigned to users", "conflict")
    db.delete(r)
    db.commit()


@roles.get("/permissions/all")
def list_permissions(db=Depends(get_db)):
    return {"items": [{"id": p.id, "code": p.code, "description": p.description}
                      for p in db.scalars(select(Permission).order_by(Permission.code))]}


@roles.post("/permissions", status_code=201)
def create_permission(body: PermissionIn, db=Depends(get_db)):
    p = Permission(code=body.code.strip(), description=body.description)
    db.add(p)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "Permission already exists", "conflict")
    return {"id": p.id, "code": p.code, "description": p.description}


@roles.put("/{role_id}/permissions")
def set_role_permissions(role_id: int, body: RolePermissionsIn, db=Depends(get_db)):
    r = db.get(Role, role_id)
    if not r:
        raise AppError(404, "Role not found", "not_found")
    if role_id == ROLE_SUPERADMIN:
        raise AppError(400, "Superadmin always has every permission", "protected")
    perms = db.scalars(select(Permission).where(Permission.id.in_(body.permission_ids))).all()
    if len(perms) != len(set(body.permission_ids)):
        raise AppError(400, "Unknown permission id", "invalid_permission")
    r.permissions = list(perms)
    db.commit()
    return _role_out(r)


# ======================= coaches =======================
coaches = APIRouter(prefix="/admin/coaches", tags=["Admin: Coaches"],
                    dependencies=[Depends(require_permission("coaches.manage"))])


@coaches.get("")
def list_coaches(params: PageParams = Depends(), is_active: bool | None = None, db=Depends(get_db)):
    stmt = select(User).where(User.role_id == ROLE_COACH)
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    return paginate(db, stmt, params, id_col=User.id,
                    sort_map={"created_at": User.created_at, "full_name": User.full_name, "email": User.email},
                    search_cols=[User.full_name, User.email, User.phone],
                    serializer=lambda u: UserOut.model_validate(u).model_dump(mode="json"))


def _coach(db, cid: int) -> User:
    u = db.get(User, cid)
    if not u or u.role_id != ROLE_COACH:
        raise AppError(404, "Coach not found", "not_found")
    return u


@coaches.get("/{coach_id}")
def coach_detail(coach_id: int, db=Depends(get_db)):
    u = _coach(db, coach_id)
    return {**UserOut.model_validate(u).model_dump(mode="json"),
            "team_count": db.scalar(select(func.count()).select_from(Team).where(
                Team.coach_id == u.id, Team.deleted_at.is_(None))) or 0,
            "order_count": db.scalar(select(func.count()).select_from(Order).where(Order.user_id == u.id)) or 0}


@coaches.patch("/{coach_id}/status")
def coach_status(coach_id: int, body: CoachStatusIn, db=Depends(get_db)):
    u = _coach(db, coach_id)
    u.is_active = body.is_active
    db.commit()
    return UserOut.model_validate(u)


@coaches.get("/{coach_id}/teams")
def coach_teams(coach_id: int, params: PageParams = Depends(), db=Depends(get_db)):
    _coach(db, coach_id)
    stmt = select(Team).where(Team.coach_id == coach_id, Team.deleted_at.is_(None))
    return paginate(db, stmt, params, id_col=Team.id,
                    sort_map={"created_at": Team.created_at, "team_name": Team.team_name},
                    search_cols=[Team.team_name, Team.school],
                    serializer=lambda t: TeamOut.model_validate(t).model_dump(mode="json"))


@coaches.get("/{coach_id}/teams/{team_id}/players")
def coach_team_players(coach_id: int, team_id: int, params: PageParams = Depends(), db=Depends(get_db)):
    t = db.get(Team, team_id)
    if not t or t.coach_id != coach_id or t.deleted_at:
        raise AppError(404, "Team not found", "not_found")
    stmt = select(Player).where(Player.team_id == team_id, Player.deleted_at.is_(None))
    return paginate(db, stmt, params, id_col=Player.id,
                    sort_map={"created_at": Player.created_at, "last_name": Player.last_name},
                    search_cols=[Player.first_name, Player.last_name],
                    serializer=lambda p: PlayerOut.model_validate(p).model_dump(mode="json"))


# ======================= orders =======================
orders = APIRouter(prefix="/admin/orders", tags=["Admin: Orders"],
                   dependencies=[Depends(require_permission("orders.manage"))])


def _day(d: date, end: bool) -> datetime:
    return datetime.combine(d, time.max if end else time.min)


@orders.get("")
def list_orders(params: PageParams = Depends(), status: str | None = None, payment_status: str | None = None,
                user_id: int | None = None, date_from: date | None = None, date_to: date | None = None,
                needs_review: bool | None = None, db=Depends(get_db)):
    stmt = select(Order)
    if status:
        stmt = stmt.where(Order.status == status)
    if payment_status:
        stmt = stmt.where(Order.payment_status == payment_status)
    if user_id:
        stmt = stmt.where(Order.user_id == user_id)
    if date_from:
        stmt = stmt.where(Order.created_at >= _day(date_from, False))
    if date_to:
        stmt = stmt.where(Order.created_at <= _day(date_to, True))
    if needs_review is not None:
        stmt = stmt.where(Order.needs_review.is_(needs_review))
    return paginate(db, stmt, params, id_col=Order.id,
                    sort_map={"created_at": Order.created_at, "total": Order.total, "status": Order.status},
                    search_cols=[Order.order_number, Order.customer_email, Order.customer_last_name],
                    serializer=lambda o: order_out(o, detail=False))


def _order(db, oid: int) -> Order:
    o = db.get(Order, oid)
    if not o:
        raise AppError(404, "Order not found", "not_found")
    return o


@orders.get("/{order_id}")
def get_order(order_id: int, db=Depends(get_db)):
    return order_out(_order(db, order_id))


@orders.patch("/{order_id}/status")
def update_order_status(order_id: int, body: OrderStatusIn, bg: BackgroundTasks, db=Depends(get_db)):
    o = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not o:
        raise AppError(404, "Order not found", "not_found")
    if body.status in ("processing", "shipped", "delivered") and o.payment_status != "paid":
        raise AppError(409, "Order is not paid", "invalid_state")
    os_.change_status(o, body.status)
    if body.status == "cancelled":
        os_.restock_order(db, o)  # NOTE: refunds are a separate, explicit action
    db.commit()
    bg.add_task(os_.after_status_change, o.id)
    return order_out(o)


# ======================= payments & refunds =======================
payments = APIRouter(prefix="/admin/payments", tags=["Admin: Payments & refunds"],
                     dependencies=[Depends(require_permission("payments.manage"))])


def _payment_out(p: Payment) -> dict:
    return {"id": p.id, "order_id": p.order_id, "provider": p.provider, "status": p.status, "amount": p.amount,
            "currency": p.currency, "stripe_payment_intent_id": p.stripe_payment_intent_id,
            "failure_message": p.failure_message, "created_at": p.created_at,
            "refunds": [{"id": r.id, "amount": r.amount, "status": r.status, "reason": r.reason,
                         "stripe_refund_id": r.stripe_refund_id, "created_at": r.created_at} for r in p.refunds]}


@payments.get("")
def list_payments(params: PageParams = Depends(), status: str | None = None, date_from: date | None = None,
                  date_to: date | None = None, db=Depends(get_db)):
    stmt = select(Payment)
    if status:
        stmt = stmt.where(Payment.status == status)
    if date_from:
        stmt = stmt.where(Payment.created_at >= _day(date_from, False))
    if date_to:
        stmt = stmt.where(Payment.created_at <= _day(date_to, True))
    return paginate(db, stmt, params, id_col=Payment.id,
                    sort_map={"created_at": Payment.created_at, "amount": Payment.amount},
                    search_cols=[Payment.stripe_payment_intent_id], serializer=_payment_out)


@payments.get("/{payment_id}")
def get_payment(payment_id: int, db=Depends(get_db)):
    p = db.get(Payment, payment_id)
    if not p:
        raise AppError(404, "Payment not found", "not_found")
    return _payment_out(p)


@payments.post("/{payment_id}/refund", status_code=201)
def refund_payment(payment_id: int, body: RefundIn, user: User = Depends(require_permission("payments.manage")),
                   db=Depends(get_db)):
    p = db.scalar(select(Payment).where(Payment.id == payment_id).with_for_update())
    if not p:
        raise AppError(404, "Payment not found", "not_found")
    if p.status not in ("succeeded", "partially_refunded") or not p.stripe_payment_intent_id:
        raise AppError(409, "Only successful payments can be refunded", "invalid_state")
    already = sum((r.amount for r in p.refunds if r.status != "failed"), money(0))
    remaining = p.amount - already
    amount = money(body.amount) if body.amount is not None else remaining
    if amount <= 0 or amount > remaining:
        raise AppError(400, f"Refund must be between 0.01 and {remaining}", "invalid_amount")
    try:
        sr = stripe_service.create_refund(p.stripe_payment_intent_id, amount, p.currency, body.reason)
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AppError(502, f"Stripe refused the refund: {str(exc)[:200]}", "refund_failed")
    db.add(Refund(payment_id=p.id, amount=amount, stripe_refund_id=sr.id, status=sr.status,
                  reason=body.reason, created_by=user.id))
    full = (already + amount) >= p.amount
    p.status = "refunded" if full else "partially_refunded"
    order = db.get(Order, p.order_id)
    order.payment_status = p.status
    if full and order.status == "cancelled":
        order.needs_review = False
    db.commit()
    db.refresh(p)
    return _payment_out(p)


# ======================= coupons (generic CRUD) =======================
def _coupon_prep(db, data: dict, obj):
    if "code" in data:
        data["code"] = data["code"].strip().upper()
    kind = data.get("discount_type") or (obj.discount_type if obj else None)
    value = data.get("value") if "value" in data else (obj.value if obj else None)
    if kind == "percent" and value is not None and value > 100:
        raise AppError(400, "Percentage cannot exceed 100", "invalid_value")
    return data


coupons = build_crud_router(prefix="/admin/coupons", tag="Admin: Coupons", model=Coupon, create_schema=CouponIn,
                            update_schema=CouponUpdate, out_schema=CouponOut, permission="coupons.manage",
                            search_cols=[Coupon.code],
                            sort_map={"created_at": Coupon.created_at, "code": Coupon.code},
                            before_save=_coupon_prep)

# ======================= notifications =======================
notifications = APIRouter(prefix="/admin/notifications", tags=["Admin: Notifications"],
                          dependencies=[Depends(require_permission("notifications.manage"))])


@notifications.post("/send", status_code=202)
def send_notification(body: SendNotificationIn, bg: BackgroundTasks, db=Depends(get_db)):
    if body.target == "all":
        ids = list(db.scalars(select(User.id).where(User.role_id == ROLE_COACH, User.is_active.is_(True))))
    else:
        if not body.user_ids or (body.target == "single" and len(body.user_ids) != 1):
            raise AppError(400, "Provide the recipient user_ids", "invalid_recipients")
        ids = list(db.scalars(select(User.id).where(User.id.in_(body.user_ids), User.role_id == ROLE_COACH,
                                                     User.is_active.is_(True))))
    if not ids:
        raise AppError(400, "No matching active coaches", "invalid_recipients")
    batch = uuid.uuid4().hex
    bg.add_task(notify_users, ids, body.title, body.body, "admin_message", None, batch)
    return {"batch_id": batch, "recipients": len(ids)}


@notifications.get("")
def notification_history(params: PageParams = Depends(), batch_id: str | None = None, db=Depends(get_db)):
    stmt = select(Notification).where(Notification.type == "admin_message")
    if batch_id:
        stmt = stmt.where(Notification.batch_id == batch_id)

    def ser(n: Notification) -> dict:
        logs = dict(db.execute(select(NotificationLog.status, func.count()).where(
            NotificationLog.notification_id == n.id).group_by(NotificationLog.status)).all())
        return {"id": n.id, "batch_id": n.batch_id, "user_id": n.user_id, "title": n.title, "body": n.body,
                "is_read": n.is_read, "created_at": n.created_at, "delivery": logs}

    return paginate(db, stmt, params, id_col=Notification.id, sort_map={"created_at": Notification.created_at},
                    search_cols=[Notification.title, Notification.body], serializer=ser)


# ======================= application settings =======================
settings_router = APIRouter(prefix="/admin/settings", tags=["Admin: Application settings"],
                            dependencies=[Depends(require_permission("settings.manage"))])


@settings_router.get("")
def get_settings(db=Depends(get_db)):
    return all_settings(db)


@settings_router.put("")
def update_settings(body: SettingsIn, db=Depends(get_db)):
    """Changing currency/timezone never touches existing orders: each order stores its own currency."""
    for key, val in body.model_dump(exclude_unset=True).items():
        if val is None or key not in DEFAULT_SETTINGS:
            continue
        val = str(val).lower() if key == "currency" else str(val)
        row = db.scalar(select(ApplicationSetting).where(ApplicationSetting.key == key))
        if row:
            row.value = val
        else:
            db.add(ApplicationSetting(key=key, value=val))
    db.commit()
    return all_settings(db)


routers = [dashboard, roles, coaches, orders, payments, coupons, notifications, settings_router]
