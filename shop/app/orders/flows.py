"""The steps of an order that involve other services, and how each of them is undone."""

import logging

from app.common.db import Database
from app.common.errors import Conflict, NotFound, ShopError
from app.common.http import ServiceClient
from app.orders import carts, repo
from app.orders.pricing import price

log = logging.getLogger("shop.orders")
SETTLED = ("paid", "shipped", "delivered")


async def checkout(
    db: Database,
    catalog: ServiceClient,
    inventory: ServiceClient,
    user_id: int,
    key: str,
    coupon_code: str | None,
    tax_basis_points: int,
) -> tuple[dict, bool]:
    """Turn the cart into an order that holds its stock. Also says whether the order is new."""
    if existing := await repo.by_key(db, user_id, key):
        return existing, False
    cart = await carts.load(db, catalog, user_id)
    if cart.unavailable:
        raise Conflict("some products in the cart are no longer sold")
    if not cart.lines:
        raise ShopError(422, "the cart is empty")
    coupon = None
    if coupon_code is not None:
        coupon = await repo.coupon(db, coupon_code)
        if coupon is None:
            raise NotFound("coupon")

    order_id = await repo.create(db, user_id, key, cart.lines, coupon, price(cart.lines, coupon, tax_basis_points))
    if order_id is None:
        return await repo.by_key(db, user_id, key), False
    try:
        await inventory.post(
            "/reservations",
            {
                "order_id": order_id,
                "lines": [{"product_id": line.product_id, "quantity": line.quantity} for line in cart.lines],
            },
        )
    except ShopError:
        await repo.close(db, order_id, "failed")
        raise
    await carts.remove(db, user_id, [line.product_id for line in cart.lines])
    log.info("order_created", extra={"order_id": order_id})
    return await repo.by_id(db, order_id), True


async def pay(
    db: Database, inventory: ServiceClient, payments: ServiceClient, order: dict, card_token: str
) -> dict:
    """Charge the order and take its goods out of the stock. Safe to repeat after any failure."""
    order_id = order["id"]
    if order["status"] in SETTLED:
        return order
    if order["status"] != "pending":
        raise Conflict(f"the order is {order['status']}")
    if order["total_cents"] > 0:
        await payments.post(
            "/payments",
            {"order_id": order_id, "amount_cents": order["total_cents"], "card_token": card_token},
        )
    try:
        await inventory.post(f"/reservations/{order_id}/commit")
    except ShopError as error:
        if error.status != 409:
            raise
        # The reservation is gone: it expired, or the order was cancelled while the card was charged.
        await payments.post(f"/payments/{order_id}/undo")
        await repo.close(db, order_id, "failed")
        raise Conflict("the reserved products were released, the payment was returned") from error
    if not await repo.move(db, order_id, "paid"):
        order = await repo.by_id(db, order_id)
        if order["status"] in SETTLED:
            return order
        await payments.post(f"/payments/{order_id}/undo")
        await inventory.post(f"/reservations/{order_id}/release")
        raise Conflict("the order was cancelled, the payment was returned")
    log.info("order_paid", extra={"order_id": order_id, "amount_cents": order["total_cents"]})
    return await repo.by_id(db, order_id)


async def cancel(db: Database, inventory: ServiceClient, payments: ServiceClient, order_id: int) -> dict:
    """Undo everything the order did. If a step fails the order stays in `cancelling` and can be cancelled again."""
    if not await repo.move(db, order_id, "cancelling"):
        order = await repo.by_id(db, order_id)
        if order["status"] == "cancelled":
            return order
        raise Conflict(f"the order is {order['status']}")
    await payments.post(f"/payments/{order_id}/undo")
    await inventory.post(f"/reservations/{order_id}/release")
    await repo.close(db, order_id, "cancelled")
    log.info("order_cancelled", extra={"order_id": order_id})
    return await repo.by_id(db, order_id)
