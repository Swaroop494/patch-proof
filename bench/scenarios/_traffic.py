"""What the traffic patterns share: everyday steps, and probes that say when an answer is wrong."""

import asyncio
from datetime import UTC, datetime

CORD, TWINE, WOOL, ALPACA, SCISSORS, INDIGO = 1, 2, 5, 8, 13, 22  # seeded products; only the last three are scarce


def expect(shop, ok: bool, rule: str, service: str, route: str, detail: str, security: bool = False) -> None:
    """A synthetic check, as an uptime monitor would make it. A failure is logged and the detector picks it up."""
    if not ok:
        shop.logs.append({
            "ts": datetime.now(UTC).isoformat(), "level": "ERROR", "service": service, "trace_id": None, "route": route,
            "msg": "security_probe_failed" if security else "rule_probe_failed", "expectation": rule, "detail": detail,
        })  # fmt: skip


async def fill_cart(shop, user: int, items: dict[int, int]) -> None:
    for product, quantity in items.items():
        await shop.orders.post("/cart/items", json={"product_id": product, "quantity": quantity}, headers=shop.auth(user))


async def checkout(shop, user: int, key: str, coupon: str | None = None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon} if coupon else {}, headers=headers)


async def order(shop, user: int, items: dict[int, int], key: str, coupon: str | None = None) -> int:
    await fill_cart(shop, user, items)
    return (await checkout(shop, user, key, coupon)).json().get("id", 0)


async def pay(shop, user: int, order_id: int, card: str = "tok_visa"):
    return await shop.orders.post(f"/orders/{order_id}/pay", json={"card_token": card}, headers=shop.auth(user))


async def cancel(shop, user: int, order_id: int):
    return await shop.orders.post(f"/orders/{order_id}/cancel", headers=shop.auth(user))


async def refund(shop, order_id: int, cents: int, key: str):
    headers = {**shop.auth(999, admin=True), "Idempotency-Key": key}
    return await shop.payments.post("/refunds", json={"order_id": order_id, "amount_cents": cents}, headers=headers)


async def provider(shop, mode: str, times: int | None = None) -> None:
    """`lost` does the work and loses the answer: it arrives after the shop stopped waiting."""
    await shop.provider.post("/control", json={"mode": mode, "times": times, "hang_s": 0.5})


async def together(*calls):
    return await asyncio.gather(*calls)
