import asyncio

CORD = 1
SCISSORS = 13


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def test_refused_orders_do_not_use_up_connections(shop):
    for user in range(1, 9):
        await add(shop, user, SCISSORS, 4)
        assert (await checkout(shop, user)).status_code == 409
    assert (await add(shop, 9, CORD)).status_code == 200


async def test_orders_cancelled_twice_at_once_do_not_use_up_connections(shop):
    for n in range(8):
        await add(shop, 1, CORD)
        bought = await checkout(shop, 1, f"k{n}")
        assert bought.status_code == 201
        order = bought.json()["id"]
        answers = await asyncio.gather(*(shop.orders.post(f"/orders/{order}/cancel", headers=shop.auth(1)) for _ in range(3)))
        assert [a.status_code for a in answers] == [200] * 3
    assert (await add(shop, 2, CORD)).status_code == 200


async def test_a_refused_order_gives_its_coupon_back(shop):
    await add(shop, 1, SCISSORS, 4)
    assert (await checkout(shop, 1, coupon="LAUNCH20")).status_code == 409
    assert await shop.db.fetchval("SELECT uses FROM coupons WHERE code = 'LAUNCH20'") == 0
