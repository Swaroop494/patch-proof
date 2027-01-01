import asyncio

CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def order(shop, user, product=CORD, quantity=1, key="k", coupon=None):
    await add(shop, user, product, quantity)
    return (await checkout(shop, user, key, coupon)).json()


async def test_exactly_the_allowed_number_of_orders_get_the_discount(shop):
    for user in range(1, 5):
        await add(shop, user, CORD)
    async with shop.hold_writes("coupons"):
        calls = [asyncio.create_task(checkout(shop, user, coupon="LAUNCH20")) for user in range(1, 5)]
    assert sorted([(await call).status_code for call in calls]) == [201, 201, 201, 409]
    assert await shop.db.fetchval("SELECT count(*) FROM orders WHERE coupon_code = 'LAUNCH20'") == 3


async def test_a_cancelled_order_gives_its_coupon_back(shop):
    orders = [await order(shop, user, coupon="LAUNCH20") for user in (1, 2, 3)]
    await shop.orders.post(f"/orders/{orders[0]['id']}/cancel", headers=shop.auth(1))
    await add(shop, 4, CORD)
    assert (await checkout(shop, 4, coupon="LAUNCH20")).status_code == 201
    await add(shop, 5, CORD)
    assert (await checkout(shop, 5, coupon="LAUNCH20")).status_code == 409
