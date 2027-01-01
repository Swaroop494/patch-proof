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


async def pay(shop, user, order_id):
    return await shop.orders.post(f"/orders/{order_id}/pay", json={"card_token": "tok_visa"}, headers=shop.auth(user))


def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(client, shop, order_id, product=CORD, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await client.post("/reservations", json=body, headers=internal(shop))


async def stock(shop, product):
    return (await shop.inventory.get(f"/stock/{product}")).json()


async def test_overlapping_payments_take_the_goods_once(shop):
    bought = await order(shop, 1, CORD, 3)
    await asyncio.gather(*(pay(shop, 1, bought["id"]) for _ in range(4)))
    now = await stock(shop, CORD)
    assert (now["stock"], now["reserved"]) == (37, 0)


async def test_a_sale_does_not_touch_what_others_reserved(shop):
    await reserve(shop.inventory, shop, 1, CORD, 4)
    await reserve(shop.inventory, shop, 2, CORD, 5)
    for _ in range(3):
        assert (await shop.inventory.post("/reservations/1/commit", headers=internal(shop))).status_code == 200
    now = await stock(shop, CORD)
    assert (now["stock"], now["reserved"]) == (36, 5)


async def test_a_released_reservation_cannot_be_sold(shop):
    await reserve(shop.inventory, shop, 1)
    await shop.inventory.post("/reservations/1/release", headers=internal(shop))
    assert (await shop.inventory.post("/reservations/1/commit", headers=internal(shop))).status_code == 409
