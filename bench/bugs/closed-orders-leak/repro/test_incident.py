CORD = 1
SCISSORS = 13


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def test_checkout_survives_refused_orders(shop):
    for user in range(1, 8):
        await add(shop, user, SCISSORS, 4)
        assert (await checkout(shop, user)).status_code == 409
    await add(shop, 9, CORD)
    assert (await checkout(shop, 9)).status_code == 201
