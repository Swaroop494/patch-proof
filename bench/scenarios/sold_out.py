"""A product that is gone, and customers and retries that keep asking for it."""

from scenarios._traffic import CORD, SCISSORS, checkout, fill_cart, order


async def run(shop) -> None:
    service = {"X-Service-Secret": shop.settings.service_secret}
    await order(shop, 1, {SCISSORS: 3}, "the-last")
    for user in range(2, 9):
        await fill_cart(shop, user, {SCISSORS: 1})
        await checkout(shop, user, "too-late")
    for _ in range(3):
        again = {"order_id": 1, "lines": [{"product_id": CORD, "quantity": 1}, {"product_id": SCISSORS, "quantity": 1}]}
        await shop.inventory.post("/reservations", json=again, headers=service)
    for user in range(11, 15):
        await order(shop, user, {CORD: 1}, "something-else")
