import stripe

from app.core.config import settings
from app.core.errors import AppError

ZERO_DECIMAL = {"bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "ugx", "vnd", "vuv", "xaf", "xof", "xpf"}


def _init():
    if not settings.STRIPE_SECRET_KEY:
        raise AppError(503, "Payments are not configured", "stripe_not_configured")
    stripe.api_key = settings.STRIPE_SECRET_KEY


def to_minor_units(amount, currency: str) -> int:
    return int(amount) if currency.lower() in ZERO_DECIMAL else int(round(float(amount) * 100))


def create_payment_intent(order, user) -> stripe.PaymentIntent:
    _init()
    return stripe.PaymentIntent.create(
        amount=to_minor_units(order.total, order.currency),
        currency=order.currency.lower(),
        automatic_payment_methods={"enabled": True},
        receipt_email=order.customer_email,
        metadata={"order_id": str(order.id), "order_number": order.order_number, "user_id": str(user.id)},
        idempotency_key=f"order-{order.id}-intent",
    )


def retrieve_payment_intent(pi_id: str):
    _init()
    return stripe.PaymentIntent.retrieve(pi_id)


def cancel_payment_intent(pi_id: str) -> None:
    _init()
    try:
        stripe.PaymentIntent.cancel(pi_id)
    except stripe.StripeError:
        pass


def create_refund(pi_id: str, amount, currency: str, reason: str | None):
    _init()
    kwargs = {"payment_intent": pi_id}
    if amount is not None:
        kwargs["amount"] = to_minor_units(amount, currency)
    if reason:
        kwargs["metadata"] = {"reason": reason[:200]}
    return stripe.Refund.create(**kwargs)


def construct_event(payload: bytes, signature: str | None):
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise AppError(503, "Webhook secret not configured", "stripe_not_configured")
    try:
        return stripe.Webhook.construct_event(payload, signature or "", settings.STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        raise AppError(400, "Invalid webhook signature", "invalid_signature")
