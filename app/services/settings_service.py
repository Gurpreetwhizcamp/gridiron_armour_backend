from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

from app.models import ApplicationSetting

DEFAULT_SETTINGS = {
    "store_name": "GRIDIRON ARMOUR",
    "support_email": "support@example.com",
    "currency": "usd",
    "timezone": "UTC",
    # Pricing placeholders: the requirements doc says uniform pricing is still undefined.
    "uniform_base_price": "0.00",
    "uniform_customization_fee": "0.00",
    "shipping_flat_rate": "0.00",
    "tax_percent": "0",
}


def money(v) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def get_setting(db, key: str) -> str:
    row = db.scalar(select(ApplicationSetting).where(ApplicationSetting.key == key))
    return row.value if row and row.value is not None else DEFAULT_SETTINGS[key]


def all_settings(db) -> dict:
    rows = {r.key: r.value for r in db.scalars(select(ApplicationSetting))}
    return {k: rows.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
