"""Order lifecycle: payment finalisation (idempotent), stock, cancellation, side-effect events."""
import secrets

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.errors import AppError
from app.core.security import utcnow
from app.models import (Cart, CouponUsage, Coupon, Order, Payment, ProductVariant)
from app.services.email_service import send_email
from app.services.notification_service import admin_user_ids, notify_users

# Who may do what is enforced by the admin permission "orders.manage"; this is the allowed flow.
STATUS_FLOW = {
    "pending_payment": {"cancelled"},
    "confirmed": {"processing", "cancelled"},
    "processing": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
    "refunded": set(),
}
STATUS_LABELS = {
    "pending_payment": "pending payment", "confirmed": "confirmed", "processing": "processing",
    "shipped": "shipped", "delivered": "delivered", "cancelled": "cancelled", "refunded": "refunded",
}


def new_order_number() -> str:
    return f"ORD-{utcnow():%Y%m%d}-{secrets.token_hex(3).upper()}"


def change_status(order: Order, new_status: str) -> None:
    if new_status not in STATUS_FLOW:
        raise AppError(400, "Unknown status", "invalid_status")
    if new_status not in STATUS_FLOW[order.status]:
        raise AppError(409, f"Cannot move order from '{order.status}' to '{new_status}'", "invalid_transition")
    order.status = new_status
    if new_status == "cancelled":
        order.cancelled_at = utcnow()


def restock_order(db, order: Order) -> None:
    if not order.stock_deducted:
        return
    for item in order.items:
        if item.item_type == "product" and item.product_variant_id:
            v = db.scalar(select(ProductVariant).where(ProductVariant.id == item.product_variant_id).with_for_update())
            if v:
                v.stock += item.quantity
    order.stock_deducted = False


def finalize_paid_order(db, order_id: int, payment_intent_id: str | None = None) -> Order | None:
    """Mark paid + confirm + deduct stock. Safe to call repeatedly (webhook retries). Caller commits."""
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not order or order.payment_status == "paid":
        return None

    payment = next((p for p in order.payments if payment_intent_id is None
                    or p.stripe_payment_intent_id == payment_intent_id), None)
    if payment:
        payment.status = "succeeded"
        payment.failure_message = None
    order.payment_status = "paid"

    if order.status == "cancelled":
        order.needs_review = True  # paid after cancellation -> admin should refund
        return order
    order.status = "confirmed"

    # Inventory: all-or-nothing under row locks
    variants = {}
    for item in order.items:
        if item.item_type == "product" and item.product_variant_id:
            v = variants.get(item.product_variant_id) or db.scalar(
                select(ProductVariant).where(ProductVariant.id == item.product_variant_id).with_for_update())
            variants[item.product_variant_id] = v
    need: dict[int, int] = {}
    for item in order.items:
        if item.item_type == "product" and item.product_variant_id:
            need[item.product_variant_id] = need.get(item.product_variant_id, 0) + item.quantity
    if all(variants[vid] and variants[vid].stock >= q for vid, q in need.items()):
        for vid, q in need.items():
            variants[vid].stock -= q
        order.stock_deducted = True
    else:
        order.needs_review = True  # paid but stock ran out: admin decides (backorder/refund)

    if order.coupon_id:
        db.add(CouponUsage(coupon_id=order.coupon_id, user_id=order.user_id, order_id=order.id))
        c = db.get(Coupon, order.coupon_id)
        if c:
            c.used_count += 1

    cart = db.scalar(select(Cart).where(Cart.user_id == order.user_id))
    if cart:
        cart.items.clear()
        cart.coupon_code = None
    return order


def mark_payment_failed(db, payment_intent_id: str, message: str | None) -> None:
    payment = db.scalar(select(Payment).where(Payment.stripe_payment_intent_id == payment_intent_id))
    if payment and payment.status == "pending":
        payment.status = "failed"
        payment.failure_message = (message or "Payment failed")[:500]
        order = db.get(Order, payment.order_id)
        if order and order.payment_status == "pending":
            order.payment_status = "failed"  # order stays pending_payment so the coach can retry


# ---------- background side effects (own sessions; never block/raise into the request) ----------
def after_payment_success(order_id: int) -> None:
    with SessionLocal() as db:
        order = db.get(Order, order_id)
        if not order:
            return
        ref = order.payments[-1].stripe_payment_intent_id if order.payments else "-"
        send_email(order.customer_email, "order_confirmation", {"order": order})
        send_email(order.customer_email, "payment_confirmation", {"order": order, "payment_reference": ref})
        notify_users([order.user_id], "Payment successful",
                     f"Order {order.order_number} is confirmed.", "payment_success", {"order_id": order.id})
        notify_users(admin_user_ids(db), "New order",
                     f"Order {order.order_number} was placed and paid.", "new_order", {"order_id": order.id})


def after_status_change(order_id: int) -> None:
    with SessionLocal() as db:
        order = db.get(Order, order_id)
        if not order:
            return
        label = STATUS_LABELS.get(order.status, order.status)
        send_email(order.customer_email, "order_status", {"order": order, "status_label": label})
        notify_users([order.user_id], "Order update",
                     f"Order {order.order_number} is now {label}.", "order_status", {"order_id": order.id})
