"""A coupon for the first few customers, shared with many."""

from scenarios._traffic import CORD, checkout, fill_cart, together


async def run(shop) -> None:
    users = range(1, 11)
    for user in users:
        await fill_cart(shop, user, {CORD: 1})
    await together(*(checkout(shop, user, "rush", "LAUNCH20") for user in users))
