import json

from app.payments.signatures import sign


async def charge(shop, order_id=1, cents=1000, card="tok_visa"):
    body = {"order_id": order_id, "amount_cents": cents, "card_token": card}
    return await shop.payments.post("/payments", json=body, headers={"X-Service-Secret": shop.settings.service_secret})


async def refund(shop, cents, key="r1", order_id=1):
    headers = {**shop.auth(9, admin=True), "Idempotency-Key": key}
    return await shop.payments.post("/refunds", json={"order_id": order_id, "amount_cents": cents}, headers=headers)


async def payment(shop, order_id=1):
    return (await shop.payments.get(f"/payments/{order_id}", headers=shop.auth(9, admin=True))).json()


async def test_a_charge_is_captured_once(shop):
    for _ in range(2):
        assert (await charge(shop)).json()["status"] == "captured"
    assert len((await shop.provider.get("/control")).json()["requests"]) == 1


async def test_another_amount_for_the_same_order_is_refused(shop):
    await charge(shop)
    assert (await charge(shop, cents=999)).status_code == 409


async def test_a_declined_card(shop):
    assert (await charge(shop, card="tok_declined")).status_code == 402
    assert (await charge(shop)).json()["status"] == "captured"


async def test_a_moment_of_provider_trouble_is_survived(shop):
    await shop.provider.post("/control", json={"mode": "error", "times": 2})
    assert (await charge(shop)).json()["status"] == "captured"


async def test_a_provider_outage_is_reported(shop):
    await shop.provider.post("/control", json={"mode": "error"})
    assert (await charge(shop)).status_code == 503


async def test_refunds_stay_within_the_payment(shop):
    await charge(shop)
    assert (await refund(shop, 600)).json() == {"order_id": 1, "refunded_cents": 600}
    assert (await refund(shop, 600, "r2")).status_code == 422
    assert (await refund(shop, 400, "r3")).status_code == 201
    assert (await payment(shop))["refunded_cents"] == 1000


async def test_repeating_a_refund_changes_nothing(shop):
    await charge(shop)
    for _ in range(2):
        assert (await refund(shop, 300)).status_code == 201
    assert (await refund(shop, 200)).status_code == 409
    assert (await payment(shop))["refunded_cents"] == 300


async def test_a_dispute_is_booked(shop):
    await charge(shop)
    await shop.provider.post("/webhooks/deliver", json={})
    await shop.provider.post("/disputes", json={"reference": "order-1", "amount_cents": 250})
    await shop.provider.post("/webhooks/deliver", json={})
    assert (await payment(shop))["refunded_cents"] == 250


async def test_webhooks_are_signed(shop):
    await charge(shop)
    body = json.dumps({"id": "e1", "type": "charge.disputed", "charge_key": "payment-1", "amount_cents": 100}).encode()
    for signature, status in (("", 401), (sign(body, "wrong"), 401), (sign(body, shop.settings.webhook_secret), 200)):
        assert (await shop.payments.post("/webhooks/provider", content=body, headers={"X-Signature": signature})).status_code == status
