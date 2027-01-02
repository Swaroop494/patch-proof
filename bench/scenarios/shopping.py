"""Customers filling carts, buying with and without coupons, changing their minds."""

from scenarios._traffic import CORD, TWINE, WOOL, cancel, checkout, expect, fill_cart, order, pay, together


async def _in_cart(shop, user: int, product: int) -> int:
    lines = (await shop.orders.get("/cart", headers=shop.auth(user))).json()["lines"]
    return next((line["quantity"] for line in lines if line["product_id"] == product), 0)


async def run(shop) -> None:
    def add(user: int, quantity: int):
        return shop.orders.post("/cart/items", json={"product_id": CORD, "quantity": quantity}, headers=shop.auth(user))

    await together(*(add(1, 2) for _ in range(6)))
    quantity = await _in_cart(shop, 1, CORD)
    expect(shop, quantity == 12, "Nothing added to a cart is lost", "orders", "POST /cart/items",
           f"6 additions of 2 left {quantity} in the cart")  # fmt: skip
    await together(*(add(2, 20) for _ in range(4)))
    await shop.orders.delete(f"/cart/items/{CORD}", headers=shop.auth(2))

    for gone in (24, 9999):  # withdrawn, and never sold
        await fill_cart(shop, 8, {gone: 1})

    for user, coupon in ((1, None), (3, "WELCOME10"), (4, "FIVEOFF"), (5, "STUDIO50")):
        await fill_cart(shop, user, {TWINE: 1, WOOL: 2})
        await shop.orders.put(f"/cart/items/{WOOL}", json={"quantity": 3}, headers=shop.auth(user))
        bought = (await checkout(shop, user, "first", coupon)).json()["id"]
        await pay(shop, user, bought)
        await shop.orders.get(f"/orders/{bought}/invoice", headers=shop.auth(user))
    await shop.orders.post("/orders/1/ship", headers=shop.auth(999, admin=True))
    await shop.orders.post("/orders/1/deliver", headers=shop.auth(999, admin=True))

    spent = (await shop.orders.get("/account/summary", headers=shop.auth(3))).json()
    await cancel(shop, 3, 2)
    left = (await shop.orders.get("/account/summary", headers=shop.auth(3))).json()
    expect(shop, (spent["orders"], left["orders"]) == (1, 0), "The account summary follows the orders", "orders",
           "GET /account/summary", f"{spent['orders']} orders before the cancellation, {left['orders']} after")  # fmt: skip
    await cancel(shop, 6, await order(shop, 6, {TWINE: 2}, "second", "WELCOME10"))
    await pay(shop, 7, await order(shop, 7, {TWINE: 1}, "third"), "tok_declined")
