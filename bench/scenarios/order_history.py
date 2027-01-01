"""Regular customers looking through their orders while new ones are paid."""

from scenarios._traffic import CORD, TWINE, WOOL, expect, order, pay


async def run(shop) -> None:
    orders = [await order(shop, 1, {CORD: 1, TWINE: 1, WOOL: 1}, f"order-{n}") for n in range(14)]
    for order_id in orders[:4]:
        page = (await shop.orders.get("/orders", headers=shop.auth(1))).json()["items"]
        await pay(shop, 1, order_id)
        now = (await shop.orders.get("/orders", headers=shop.auth(1))).json()["items"]
        status = next((o["status"] for o in now if o["id"] == order_id), "missing")
        expect(shop, len(page) == 14 and status == "paid", "The order list shows every order as it is now", "orders", "GET /orders",
               f"order {order_id} was just paid and is shown as {status}; {len(page)} of 14 orders listed")  # fmt: skip
    await shop.orders.get("/orders", params={"limit": 5, "before": orders[7]}, headers=shop.auth(1))
