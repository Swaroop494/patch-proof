from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.common.auth import AdminUser, CurrentUser
from app.common.errors import Conflict, NotFound
from app.common.models import Id, Text
from app.common.service import Cache, Catalog, Db, Inventory, Payments
from app.orders import account, carts, flows, repo
from app.orders.models import CartItem, Checkout, NewQuantity, Pay

router = APIRouter()


async def visible_order(order_id: Id, user: CurrentUser, db: Db) -> dict:
    """The order, if it belongs to the caller. To anyone else it does not exist."""
    order = await repo.by_id(db, order_id)
    if order is None or (order["user_id"] != user.id and not user.admin):
        raise NotFound("order")
    return order


Order = Annotated[dict, Depends(visible_order)]


@router.get("/cart")
async def get_cart(user: CurrentUser, db: Db, catalog: Catalog) -> dict:
    return (await carts.load(db, catalog, user.id)).shown()


@router.post("/cart/items")
async def add_to_cart(body: CartItem, user: CurrentUser, db: Db, catalog: Catalog) -> dict:
    await carts.add(db, catalog, user.id, body.product_id, body.quantity)
    return (await carts.load(db, catalog, user.id)).shown()


@router.put("/cart/items/{product_id}")
async def change_cart(product_id: Id, body: NewQuantity, user: CurrentUser, db: Db, catalog: Catalog) -> dict:
    await carts.set_quantity(db, user.id, product_id, body.quantity)
    return (await carts.load(db, catalog, user.id)).shown()


@router.delete("/cart/items/{product_id}", status_code=204)
async def remove_from_cart(product_id: Id, user: CurrentUser, db: Db) -> None:
    await carts.remove(db, user.id, [product_id])


@router.post("/checkout", status_code=201)
async def checkout(
    body: Checkout,
    idempotency_key: Annotated[Text, Header()],
    user: CurrentUser,
    request: Request,
    response: Response,
    db: Db,
    catalog: Catalog,
    inventory: Inventory,
) -> dict:
    tax = request.app.state.settings.tax_basis_points
    order, new = await flows.checkout(db, catalog, inventory, user.id, idempotency_key, body.coupon, tax)
    if not new:
        response.status_code = 200
    return _shown(order)


@router.get("/orders")
async def list_orders(
    user: CurrentUser, db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20, before: Id | None = None
) -> dict:
    orders, next_before = await repo.history(db, user.id, limit, before)
    return {"items": [_shown(order) for order in orders], "next_before": next_before}


@router.get("/orders/{order_id}")
async def get_order(order: Order) -> dict:
    return _shown(order)


@router.get("/orders/{order_id}/invoice")
async def invoice(order: Order) -> dict:
    if order["status"] not in flows.SETTLED:
        raise Conflict("only paid orders have an invoice")
    amounts = ("subtotal_cents", "discount_cents", "tax_cents", "total_cents")
    return {
        "number": f"INV-{order['id']:06}",
        "customer_id": order["user_id"],
        "lines": [line | {"amount_cents": line["unit_price_cents"] * line["quantity"]} for line in order["lines"]],
        **{name: order[name] for name in amounts},
    }


@router.post("/orders/{order_id}/pay")
async def pay(body: Pay, order: Order, db: Db, cache: Cache, inventory: Inventory, payments: Payments) -> dict:
    paid = await flows.pay(db, inventory, payments, order, body.card_token)
    await account.changed(cache, paid["user_id"])
    return _shown(paid)


@router.post("/orders/{order_id}/cancel")
async def cancel(order: Order, db: Db, cache: Cache, inventory: Inventory, payments: Payments) -> dict:
    cancelled = await flows.cancel(db, inventory, payments, order["id"])
    await account.changed(cache, cancelled["user_id"])
    return _shown(cancelled)


@router.post("/orders/{order_id}/ship")
async def ship(order_id: Id, admin: AdminUser, db: Db) -> dict:
    return await _advance(db, order_id, "shipped")


@router.post("/orders/{order_id}/deliver")
async def deliver(order_id: Id, admin: AdminUser, db: Db) -> dict:
    return await _advance(db, order_id, "delivered")


@router.get("/account/summary")
async def account_summary(user: CurrentUser, db: Db, cache: Cache) -> dict:
    return await account.summary(db, cache, user.id)


async def _advance(db: Db, order_id: int, status: str) -> dict:
    moved = await repo.move(db, order_id, status)
    order = await repo.by_id(db, order_id)
    if order is None:
        raise NotFound("order")
    if not moved:
        raise Conflict(f"the order is {order['status']}")
    return _shown(order)


def _shown(order: dict) -> dict:
    return {key: value for key, value in order.items() if key != "idempotency_key"}
