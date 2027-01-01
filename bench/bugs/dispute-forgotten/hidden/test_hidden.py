CORD = 1
WOOL = 5


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def order(shop, user, product=CORD, quantity=1, key="k", coupon=None):
    await add(shop, user, product, quantity)
    return (await checkout(shop, user, key, coupon)).json()


async def pay(shop, user, order_id):
    return await shop.orders.post(f"/orders/{order_id}/pay", json={"card_token": "tok_visa"}, headers=shop.auth(user))


async def booked(shop):
    return await shop.db.fetchval("SELECT refunded_cents FROM payments")


async def test_an_early_dispute_is_refused_then_booked(shop):
    bought = await order(shop, 1)
    await shop.provider.post("/control", json={"mode": "lost", "hang_s": 0.5})
    await pay(shop, 1, bought["id"])
    await shop.provider.post("/control", json={"mode": "ok"})
    await shop.provider.post("/disputes", json={"reference": f"order-{bought['id']}", "amount_cents": 200})
    await shop.provider.post("/webhooks/deliver", json={"newest_first": True})
    await shop.provider.post("/webhooks/deliver", json={"repeat": 2})
    assert await booked(shop) == 200


async def test_every_dispute_counts_once_however_often_it_is_sent(shop):
    bought = await order(shop, 1, WOOL)
    await pay(shop, 1, bought["id"])
    await shop.provider.post("/webhooks/deliver", json={})
    for cents in (100, 150):
        await shop.provider.post("/disputes", json={"reference": f"order-{bought['id']}", "amount_cents": cents})
    await shop.provider.post("/webhooks/deliver", json={"repeat": 3})
    assert await booked(shop) == 250
