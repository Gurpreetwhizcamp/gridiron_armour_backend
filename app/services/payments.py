from app.core.config import settings
def create_payment(order_id: int, amount: float):
    if settings.payment_mode == "mock":
        return {"provider": "mock", "reference": f"MOCK-{order_id}", "status": "Paid"}
    raise RuntimeError("Stripe mode is configured but provider-specific checkout is not enabled in this demo build.")
