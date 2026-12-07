import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.deps import coach_user
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate
from app.core.security import utcnow
from app.models import (Order, OrderAddress, OrderItem, Payment, Refund, StripeEvent, User)
from app.schemas import CheckoutIn
from app.services import order_service as os_
from app.services import stripe_service
from app.services.pricing import compute_cart

log = logging.getLogger("orders")
router = APIRouter(tags=["Checkout, orders & Stripe"])


def order_out(o: Order, detail: bool = True) -> dict:
    base = {"id": o.id, "order_number": o.order_number, "status": o.status, "payment_status": o.payment_status,
            "currency": o.currency, "subtotal": o.subtotal, "discount_total": o.discount_total,
            "shipping_total": o.shipping_total, "tax_total": o.tax_total, "total": o.total,
            "coupon_code": o.coupon_code, "created_at": o.created_at, "needs_review": o.needs_review}
    if not detail:
        return base
    base.update(
        customer={"first_name": o.customer_first_name, "last_name": o.customer_last_name,
                  "email": o.customer_email, "phone": o.customer_phone},
        shipping_address=next(({c: getattr(a, c) for c in ("line1", "line2", "city", "state", "country", "postal_code")}
                               for a in o.addresses if a.type == "shipping"), None),
        items=[{"id": i.id, "item_type": i.item_type, "name": i.name, "sku": i.sku, "quantity": i.quantity,
                "unit_price": i.unit_price, "line_total": i.line_total, "snapshot": i.snapshot} for i in o.items],
        payments=[{"id": p.id, "status": p.status, "amount": p.amount, "currency": p.currency,
                   "stripe_payment_intent_id": p.stripe_payment_intent_id, "failure_message": p.failure_message,
                   "refunds": [{"id": r.id, "amount": r.amount, "status": r.status, "reason": r.reason}
                               for r in p.refunds]} for p in o.payments])
    return base


def _owned_order(db, order_id: int, user: User) -> Order:
    o = db.get(Order, order_id)
    if not o or o.user_id != user.id:
        raise AppError(404, "Order not found", "not_found")
    return o


@router.post("/checkout", status_code=201)
def checkout(body: CheckoutIn, bg: BackgroundTasks, user: User = Depends(coach_user), db=Depends(get_db)):
    cart = compute_cart(db, user.id)
    if not cart["lines"]:
        raise AppError(400, "Your cart is empty", "empty_cart")
    if cart["errors"]:
        raise AppError(400, "Some cart items are unavailable", "cart_invalid", cart["errors"])
    if cart["coupon_error"]:
        raise AppError(400, cart["coupon_error"], "invalid_coupon")

    order = Order(
        order_number=os_.new_order_number(), user_id=user.id, currency=cart["currency"],
        subtotal=cart["subtotal"], discount_total=cart["discount_total"], shipping_total=cart["shipping_total"],
        tax_total=cart["tax_total"], total=cart["total"], coupon_id=cart["coupon_id"],
        coupon_code=cart["coupon_code"], customer_first_name=body.customer.first_name,
        customer_last_name=body.customer.last_name, customer_email=body.customer.email.lower(),
        customer_phone=body.customer.phone)
    db.add(order)
    db.flush()
    for l in cart["lines"]:  # immutable snapshots
        db.add(OrderItem(order_id=order.id, item_type=l["item_type"], product_variant_id=l.get("product_variant_id"),
                         team_id=l.get("team_id"), player_id=l.get("player_id"),
                         uniform_design_id=l.get("uniform_design_id"), name=l["name"], sku=l.get("sku"),
                         quantity=l["quantity"], unit_price=l["unit_price"], line_total=l["line_total"],
                         snapshot=l.get("snapshot")))
    db.add(OrderAddress(order_id=order.id, type="shipping", **body.shipping.model_dump()))
    payment = Payment(order_id=order.id, amount=order.total, currency=order.currency, status="pending")
    db.add(payment)
    db.flush()

    if order.total <= 0:  # fully discounted: nothing to charge
        db.commit()
        os_.finalize_paid_order(db, order.id)
        db.commit()
        bg.add_task(os_.after_payment_success, order.id)
        return {"order": order_out(db.get(Order, order.id)), "payment": None}

    try:
        intent = stripe_service.create_payment_intent(order, user)
    except AppError:
        db.rollback()
        raise
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Stripe PaymentIntent creation failed")
        raise AppError(502, "Could not start the payment, please try again", "payment_error")
    payment.stripe_payment_intent_id = intent.id
    db.commit()
    return {"order": order_out(order),
            "payment": {"client_secret": intent.client_secret, "payment_intent_id": intent.id,
                        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY}}


@router.post("/orders/{order_id}/pay")
def retry_payment(order_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    """Re-open payment for an unpaid order (e.g. card declined)."""
    o = _owned_order(db, order_id, user)
    if o.status != "pending_payment" or o.payment_status == "paid":
        raise AppError(409, "This order is not awaiting payment", "invalid_state")
    pay = o.payments[-1] if o.payments else None
    if not pay or not pay.stripe_payment_intent_id:
        raise AppError(409, "No payment to retry", "invalid_state")
    pi = stripe_service.retrieve_payment_intent(pay.stripe_payment_intent_id)
    if pi.status == "canceled":
        raise AppError(409, "Payment expired; please place the order again", "payment_expired")
    return {"client_secret": pi.client_secret, "payment_intent_id": pi.id,
            "publishable_key": settings.STRIPE_PUBLISHABLE_KEY}


@router.get("/orders")
def my_orders(params: PageParams = Depends(), status: str | None = None,
              user: User = Depends(coach_user), db=Depends(get_db)):
    stmt = select(Order).where(Order.user_id == user.id)
    if status:
        stmt = stmt.where(Order.status == status)
    return paginate(db, stmt, params, id_col=Order.id,
                    sort_map={"created_at": Order.created_at, "total": Order.total},
                    search_cols=[Order.order_number], serializer=lambda o: order_out(o, detail=False))


@router.get("/orders/{order_id}")
def order_detail(order_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    return order_out(_owned_order(db, order_id, user))


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    """Coaches may only cancel unpaid orders. Paid orders go through support/admin (refund policy TBD)."""
    o = _owned_order(db, order_id, user)
    if o.status != "pending_payment" or o.payment_status == "paid":
        raise AppError(409, "Only unpaid orders can be cancelled here", "invalid_state")
    for p in o.payments:
        if p.stripe_payment_intent_id and p.status == "pending":
            stripe_service.cancel_payment_intent(p.stripe_payment_intent_id)
            p.status = "failed"
            p.failure_message = "Cancelled by customer"
    os_.change_status(o, "cancelled")
    db.commit()
    return order_out(o)


# ---------------- Stripe webhook ----------------
def _process_event(payload: bytes, signature: str | None, bg: BackgroundTasks) -> dict:
    event = stripe_service.construct_event(payload, signature)  # verifies the signature
    with SessionLocal() as db:
        rec = db.scalar(select(StripeEvent).where(StripeEvent.event_id == event["id"]))
        if rec and rec.processed_at:
            return {"received": True, "duplicate": True}
        if not rec:
            rec = StripeEvent(event_id=event["id"], event_type=event["type"])
            db.add(rec)
            try:
                db.commit()
            except Exception:  # noqa: BLE001  (concurrent delivery of the same event)
                db.rollback()
                return {"received": True, "duplicate": True}

        obj = event["data"]["object"]
        after_success: int | None = None
        if event["type"] == "payment_intent.succeeded":
            pay = db.scalar(select(Payment).where(Payment.stripe_payment_intent_id == obj["id"]))
            if pay:
                order = db.get(Order, pay.order_id)
                if int(obj.get("amount_received", obj["amount"])) != stripe_service.to_minor_units(
                        pay.amount, pay.currency):
                    log.error("Amount mismatch for order %s", order.id if order else "?")
                    if order:
                        order.needs_review = True
                else:
                    done = os_.finalize_paid_order(db, pay.order_id, obj["id"])
                    if done and done.status != "cancelled":
                        after_success = done.id
        elif event["type"] == "payment_intent.payment_failed":
            err = (obj.get("last_payment_error") or {}).get("message")
            os_.mark_payment_failed(db, obj["id"], err)
        elif event["type"] == "payment_intent.canceled":
            os_.mark_payment_failed(db, obj["id"], "Payment cancelled")
        elif event["type"] == "charge.refunded":
            pay = db.scalar(select(Payment).where(Payment.stripe_payment_intent_id == obj.get("payment_intent")))
            if pay:
                refunded = obj.get("amount_refunded", 0)
                full = refunded >= obj.get("amount", 0)
                pay.status = "refunded" if full else "partially_refunded"
                order = db.get(Order, pay.order_id)
                if order:
                    order.payment_status = pay.status
        rec.processed_at = utcnow()
        db.commit()
        if after_success:
            bg.add_task(os_.after_payment_success, after_success)
    return {"received": True}


@router.post("/webhooks/stripe", include_in_schema=True)
async def stripe_webhook(request: Request, bg: BackgroundTasks):
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    return await run_in_threadpool(_process_event, payload, sig, bg)
