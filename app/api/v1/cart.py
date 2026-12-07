from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.api.deps import coach_user
from app.api.v1.coach import owned_player, owned_team
from app.core.database import get_db
from app.core.errors import AppError
from app.models import CartItem, Product, ProductVariant, UniformDesign, User
from app.schemas import CartProductIn, CartQtyIn, CartUniformIn, CouponApplyIn
from app.services.pricing import compute_cart, get_or_create_cart, validate_coupon

router = APIRouter(prefix="/cart", tags=["Cart (coach)"])


def _view(db, user):
    return compute_cart(db, user.id)


@router.get("")
def get_cart(user: User = Depends(coach_user), db=Depends(get_db)):
    return _view(db, user)


@router.post("/items/product", status_code=201)
def add_product(body: CartProductIn, user: User = Depends(coach_user), db=Depends(get_db)):
    v = db.get(ProductVariant, body.product_variant_id)
    p = db.get(Product, v.product_id) if v else None
    if not v or v.deleted_at or not v.is_active or not p or p.deleted_at or not p.is_visible:
        raise AppError(404, "Product variant not found", "not_found")
    cart = get_or_create_cart(db, user.id)
    line = next((i for i in cart.items if i.item_type == "product" and i.product_variant_id == v.id), None)
    new_qty = body.quantity + (line.quantity if line else 0)
    if new_qty > v.stock:
        raise AppError(400, f"Only {max(v.stock, 0)} in stock", "insufficient_stock")
    if line:
        line.quantity = new_qty
    else:
        db.add(CartItem(cart_id=cart.id, item_type="product", product_variant_id=v.id, quantity=body.quantity))
    db.commit()
    return _view(db, user)


@router.post("/items/uniform", status_code=201)
def add_uniform(body: CartUniformIn, user: User = Depends(coach_user), db=Depends(get_db)):
    """One cart line PER PLAYER. Re-adding the same player+design updates that player's line."""
    team = owned_team(db, body.team_id, user)
    player = owned_player(db, body.player_id, user)
    if player.team_id != team.id:
        raise AppError(400, "Player does not belong to this team", "invalid_player")
    design = db.get(UniformDesign, body.uniform_design_id)
    if not design or design.deleted_at or design.coach_id != user.id or design.team_id != team.id:
        raise AppError(404, "Design not found for this team", "not_found")
    sizes = body.sizes.model_dump(exclude_none=True) if body.sizes else None
    cart = get_or_create_cart(db, user.id)
    line = next((i for i in cart.items if i.item_type == "uniform" and i.player_id == player.id
                 and i.uniform_design_id == design.id), None)
    if line:
        line.quantity, line.size_data = body.quantity, sizes
    else:
        db.add(CartItem(cart_id=cart.id, item_type="uniform", team_id=team.id, player_id=player.id,
                        uniform_design_id=design.id, quantity=body.quantity, size_data=sizes))
    db.commit()
    return _view(db, user)


def _item(db, item_id: int, user: User) -> CartItem:
    cart = get_or_create_cart(db, user.id)
    item = next((i for i in cart.items if i.id == item_id), None)
    if not item:
        raise AppError(404, "Cart item not found", "not_found")
    return item


@router.patch("/items/{item_id}")
def set_quantity(item_id: int, body: CartQtyIn, user: User = Depends(coach_user), db=Depends(get_db)):
    item = _item(db, item_id, user)
    if item.item_type == "product":
        v = db.get(ProductVariant, item.product_variant_id)
        if not v or body.quantity > v.stock:
            raise AppError(400, f"Only {max(v.stock, 0) if v else 0} in stock", "insufficient_stock")
    item.quantity = body.quantity
    db.commit()
    return _view(db, user)


@router.delete("/items/{item_id}")
def remove_item(item_id: int, user: User = Depends(coach_user), db=Depends(get_db)):
    item = _item(db, item_id, user)
    cart = get_or_create_cart(db, user.id)
    cart.items.remove(item)
    db.commit()
    return _view(db, user)


@router.delete("")
def clear_cart(user: User = Depends(coach_user), db=Depends(get_db)):
    cart = get_or_create_cart(db, user.id)
    cart.items.clear()
    cart.coupon_code = None
    db.commit()
    return _view(db, user)


@router.post("/coupon")
def apply_coupon(body: CouponApplyIn, user: User = Depends(coach_user), db=Depends(get_db)):
    current = compute_cart(db, user.id)
    validate_coupon(db, body.code, user.id, current["subtotal"])  # raises a clear error if invalid
    get_or_create_cart(db, user.id).coupon_code = body.code.strip()
    db.commit()
    return _view(db, user)


@router.delete("/coupon")
def remove_coupon(user: User = Depends(coach_user), db=Depends(get_db)):
    get_or_create_cart(db, user.id).coupon_code = None
    db.commit()
    return _view(db, user)
