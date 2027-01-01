"""Support staff refunding the same orders at the same time."""

from scenarios._traffic import CORD, WOOL, order, pay, refund, together


async def run(shop) -> None:
    for user in (1, 2, 3):
        bought = await order(shop, user, {CORD: 2, WOOL: 2}, "refund-me")
        total = (await pay(shop, user, bought)).json()["total_cents"]
        await together(*(refund(shop, bought, total * 2 // 5, f"ticket-{n}") for n in range(5)))
        await refund(shop, bought, total * 2 // 5, "ticket-0")
