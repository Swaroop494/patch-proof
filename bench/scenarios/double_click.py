"""Impatient customers: the same checkout and the same payment several times at once."""

from scenarios._traffic import CORD, TWINE, checkout, expect, fill_cart, pay, together


async def run(shop) -> None:
    before = (await shop.inventory.get(f"/stock/{TWINE}")).json()["stock"]
    for user in (1, 2, 3):
        await fill_cart(shop, user, {CORD: 1, TWINE: 2})
        answers = await together(*(checkout(shop, user, "twice") for _ in range(3)))
        bought = {a.json()["id"] for a in answers if a.status_code in (200, 201)}
        expect(shop, len(bought) == 1, "A repeated checkout makes one order", "orders", "POST /checkout", f"{len(bought)} orders")
        for order_id in bought:
            await together(*(pay(shop, user, order_id) for _ in range(3)))
            await pay(shop, user, order_id)
    after = (await shop.inventory.get(f"/stock/{TWINE}")).json()["stock"]
    expect(shop, before - after == 6, "Stock falls by exactly what was sold", "inventory",
           "POST /reservations/{order_id}/commit", f"6 units of product {TWINE} were sold, the stock fell by {before - after}")  # fmt: skip
