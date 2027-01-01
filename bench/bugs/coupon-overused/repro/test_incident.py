import asyncio

CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def test_a_coupon_stays_within_its_limit(shop):
    for user in range(1, 7):
        await add(shop, user, CORD)
    async with shop.hold_writes("coupons"):
        calls = [asyncio.create_task(checkout(shop, user, coupon="LAUNCH20")) for user in range(1, 7)]
    statuses = [(await call).status_code for call in calls]
    assert statuses.count(201) <= 3
    assert await shop.db.fetchval("SELECT uses FROM coupons WHERE code = 'LAUNCH20'") <= 3
