"""News from the provider: late, twice, and in the wrong order."""

from scenarios._traffic import CORD, WOOL, order, pay, provider


async def run(shop) -> None:
    async def deliver(**how) -> None:
        await shop.provider.post("/webhooks/deliver", json=how)

    # The answer to this charge is lost for good, so its dispute arrives before the shop knows of the charge.
    unsure = await order(shop, 1, {CORD: 1}, "unsure")
    await provider(shop, "lost")
    await pay(shop, 1, unsure)
    await provider(shop, "ok")
    await shop.provider.post("/disputes", json={"reference": f"order-{unsure}", "amount_cents": 200})
    await deliver(newest_first=True)
    await deliver()

    sure = await order(shop, 2, {WOOL: 2}, "sure")
    await pay(shop, 2, sure)
    await deliver(repeat=2)
    await shop.provider.post("/disputes", json={"reference": f"order-{sure}", "amount_cents": 300})
    await deliver(repeat=3)
