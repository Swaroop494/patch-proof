"""Requests that must be refused, and next to each the legitimate one that must not."""

import hashlib
import hmac
import json
import time

from scenarios._traffic import CORD, expect, order, pay


async def run(shop) -> None:
    owner, stranger, admin = shop.auth(1), shop.auth(2), shop.auth(999, admin=True)
    bought = await order(shop, 1, {CORD: 1}, "mine")
    await pay(shop, 1, bought)

    async def probe(client, service: str, method: str, route: str, headers: dict, allowed: bool, rule: str, **send) -> None:
        path = route.replace("{order_id}", str(bought)).replace("{product_id}", str(CORD))
        status = (await client.request(method, path, headers=headers, **send)).status_code
        ok = status < 400 if allowed else status in (401, 403, 404)
        expect(shop, ok, rule, service, f"{method} {route}", f"answered {status}", security=not allowed)

    for route in ("/orders/{order_id}", "/orders/{order_id}/invoice"):
        await probe(shop.orders, "orders", "GET", route, owner, True, "A customer can read their own order")
        await probe(shop.orders, "orders", "GET", route, admin, True, "An admin can read every order")
        await probe(shop.orders, "orders", "GET", route, stranger, False, "An order is hidden from other customers")
        await probe(shop.orders, "orders", "GET", route, {}, False, "An order needs a signed-in user")
    await probe(shop.orders, "orders", "POST", "/orders/{order_id}/cancel", stranger, False, "An order is cancelled only by its owner")
    await probe(shop.orders, "orders", "POST", "/orders/{order_id}/ship", owner, False, "Only an admin ships orders")
    await probe(shop.catalog, "catalog", "PATCH", "/products/{product_id}", owner, False, "Only an admin changes products", json={"price_cents": 1})
    await probe(shop.inventory, "inventory", "GET", "/stock/low", owner, False, "Only an admin sees the stock report")

    for age in (5, 7200):
        await probe(shop.orders, "orders", "GET", "/cart", shop.auth(1, ttl_s=-age), False, "An expired token is refused")
    forged = {"Authorization": shop.auth(1)["Authorization"][:-4] + "0000"}
    await probe(shop.orders, "orders", "GET", "/cart", forged, False, "A forged token is refused")
    await probe(shop.orders, "orders", "GET", "/cart", shop.auth(1, ttl_s=60), True, "A token works until it expires")

    line = {"order_id": 77, "lines": [{"product_id": CORD, "quantity": 1}]}
    await probe(shop.inventory, "inventory", "POST", "/reservations", owner, False, "Reservations are internal", json=line)
    charge = {"order_id": 77, "amount_cents": 100, "card_token": "tok_visa"}
    await probe(shop.payments, "payments", "POST", "/payments", owner, False, "Charging is internal", json=charge)

    event = json.dumps({"id": "evt-forged", "type": "charge.disputed", "charge_key": "payment-1", "amount_cents": 1}).encode()
    for sent, secret in ((int(time.time()), "guess"), (int(time.time()) - 3600, shop.settings.webhook_secret)):
        digest = hmac.new(secret.encode(), f"{sent}.".encode() + event, hashlib.sha256).hexdigest()
        await probe(shop.payments, "payments", "POST", "/webhooks/provider", {"X-Signature": f"t={sent},v1={digest}"}, False,
                    "A webhook needs a fresh, valid signature", content=event)  # fmt: skip
