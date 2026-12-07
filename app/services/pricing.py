"""Authoritative cart pricing. The client never sends prices; everything is computed here."""
from decimal import Decimal

from sqlalchemy import func, select

from app.core.errors import AppError
from app.core.security import utcnow
from app.models import (Cart, Coupon, CouponUsage, Player, Product, ProductVariant, Team, UniformDesign)
from app.services.settings_service import get_setting, money
from app.services.storage import media_url


def get_or_create_cart(db, user_id: int) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.flush()
    return cart


def validate_coupon(db, code: str, user_id: int, subtotal: Decimal):
    c = db.scalar(select(Coupon).where(func.lower(Coupon.code) == code.strip().lower()))
    now = utcnow()
    if not c or not c.is_active:
        raise AppError(400, "Invalid coupon code", "invalid_coupon")
    if (c.starts_at and now < c.starts_at) or (c.expires_at and now > c.expires_at):
        raise AppError(400, "Coupon is not valid at this time", "coupon_expired")
    if c.min_order_amount and subtotal < c.min_order_amount:
        raise AppError(400, f"Minimum order amount is {c.min_order_amount}", "coupon_min_order")
    if c.usage_limit is not None and c.used_count >= c.usage_limit:
        raise AppError(400, "Coupon usage limit reached", "coupon_exhausted")
    if c.per_user_limit:
        used = db.scalar(select(func.count()).select_from(CouponUsage)
                         .where(CouponUsage.coupon_id == c.id, CouponUsage.user_id == user_id)) or 0
        if used >= c.per_user_limit:
            raise AppError(400, "You have already used this coupon", "coupon_user_limit")
    if c.discount_type == "percent":
        discount = subtotal * c.value / Decimal(100)
        if c.max_discount_amount:
            discount = min(discount, c.max_discount_amount)
    else:
        discount = c.value
    return c, money(min(discount, subtotal))


def _product_line(db, item) -> dict:
    v = db.get(ProductVariant, item.product_variant_id)
    line = {"id": item.id, "item_type": "product", "quantity": item.quantity,
            "product_variant_id": item.product_variant_id, "error": None}
    p = db.get(Product, v.product_id) if v else None
    if not v or v.deleted_at or not v.is_active or not p or p.deleted_at or not p.is_visible:
        line.update(name="Unavailable product", sku=None, unit_price=Decimal("0.00"),
                    line_total=Decimal("0.00"), error="Product is no longer available")
        return line
    unit = money(v.price_override if v.price_override is not None else p.price)
    parts = [x for x in (v.color.name if v.color else None, v.size.label if v.size else None) if x]
    line.update(
        name=p.name, sku=v.sku, product_id=p.id,
        color=v.color.name if v.color else None, size=v.size.label if v.size else None,
        image=media_url(p.main_image_path), unit_price=unit, line_total=money(unit * item.quantity),
        snapshot={"product_id": p.id, "product_name": p.name, "variant_label": " / ".join(parts),
                  "color": v.color.name if v.color else None, "size": v.size.label if v.size else None},
    )
    if item.quantity > v.stock:
        line["error"] = f"Only {max(v.stock, 0)} in stock"
    return line


def _uniform_line(db, item, user_id: int, base: Decimal, fee: Decimal) -> dict:
    line = {"id": item.id, "item_type": "uniform", "quantity": item.quantity, "team_id": item.team_id,
            "player_id": item.player_id, "uniform_design_id": item.uniform_design_id,
            "size_data": item.size_data, "error": None}
    team = db.get(Team, item.team_id)
    player = db.get(Player, item.player_id)
    design = db.get(UniformDesign, item.uniform_design_id)
    ok = (team and not team.deleted_at and team.coach_id == user_id
          and player and not player.deleted_at and player.team_id == team.id
          and design and not design.deleted_at and design.team_id == team.id and design.coach_id == user_id)
    if not ok:
        line.update(name="Unavailable uniform", unit_price=Decimal("0.00"), line_total=Decimal("0.00"),
                    error="Team, player or design is no longer available")
        return line
    sizes = {"jersey_size": player.jersey_size, "pant_size": player.pant_size, "sock_size": player.sock_size}
    sizes.update({k: v for k, v in (item.size_data or {}).items() if k in sizes and v})
    unit = money(base + fee)
    line.update(
        name=f"{design.design_name} - {player.first_name} {player.last_name}", sku=None,
        unit_price=unit, line_total=money(unit * item.quantity), sizes=sizes,
        snapshot={
            "team": {"id": team.id, "name": team.team_name},
            "player": {"id": player.id, "first_name": player.first_name, "last_name": player.last_name,
                       "jersey_number": player.jersey_number},
            "sizes": sizes,
            "design": {"id": design.id, "name": design.design_name,
                       "png_file_path": design.png_file_path, "json_file_path": design.json_file_path,
                       "customization_data": design.customization_data},
        },
    )
    return line


def compute_cart(db, user_id: int) -> dict:
    cart = get_or_create_cart(db, user_id)
    base = money(get_setting(db, "uniform_base_price"))
    fee = money(get_setting(db, "uniform_customization_fee"))
    lines = [_product_line(db, i) if i.item_type == "product" else _uniform_line(db, i, user_id, base, fee)
             for i in cart.items]
    subtotal = money(sum((l["line_total"] for l in lines), Decimal("0")))

    discount, coupon, coupon_error = Decimal("0.00"), None, None
    if cart.coupon_code and subtotal > 0:
        try:
            coupon, discount = validate_coupon(db, cart.coupon_code, user_id, subtotal)
        except AppError as e:
            coupon_error = e.message
    shipping = money(get_setting(db, "shipping_flat_rate")) if subtotal > 0 else Decimal("0.00")
    taxable = subtotal - discount
    tax = money(taxable * Decimal(get_setting(db, "tax_percent")) / Decimal(100))
    total = money(taxable + shipping + tax)
    return {
        "lines": lines, "errors": [l["error"] for l in lines if l["error"]],
        "currency": get_setting(db, "currency").lower(), "subtotal": subtotal,
        "discount_total": discount, "shipping_total": shipping, "tax_total": tax, "total": total,
        "coupon_code": cart.coupon_code if coupon else None, "coupon_id": coupon.id if coupon else None,
        "coupon_error": coupon_error,
    }
