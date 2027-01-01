"""The payment provider is slow, loses answers and is down for moments. Customers should not notice."""

from scenarios._traffic import CORD, WOOL, cancel, order, pay, provider, refund


async def run(shop) -> None:
    for user, mode in ((1, "lost"), (2, "error"), (3, "lost")):
        bought = await order(shop, user, {CORD: 1, WOOL: 1}, "flaky")
        await provider(shop, mode, 1)
        await pay(shop, user, bought)
    await provider(shop, "lost", 1)
    await refund(shop, 1, 300, "broken-item")
    await provider(shop, "lost", 1)
    await cancel(shop, 2, 2)
    await provider(shop, "ok")
