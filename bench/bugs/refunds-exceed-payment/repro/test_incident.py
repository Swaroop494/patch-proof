import asyncio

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


async def refund(shop, order_id, cents, key):
    headers = {**shop.auth(9, admin=True), "Idempotency-Key": key}
    return await shop.payments.post("/refunds", json={"order_id": order_id, "amount_cents": cents}, headers=headers)


async def test_overlapping_refunds_stay_within_the_payment(shop):
    bought = await order(shop, 1, WOOL)
    await pay(shop, 1, bought["id"])
    async with shop.hold_writes("refunds"):
        calls = [asyncio.create_task(refund(shop, bought["id"], 800, f"r{n}")) for n in range(3)]
    statuses = sorted([(await call).status_code for call in calls])
    assert statuses == [201, 422, 422]
