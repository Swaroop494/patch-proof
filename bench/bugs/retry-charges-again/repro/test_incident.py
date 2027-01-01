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


async def test_a_lost_answer_does_not_charge_twice(shop):
    bought = await order(shop, 1)
    await shop.provider.post("/control", json={"mode": "lost", "times": 1, "hang_s": 0.5})
    assert (await pay(shop, 1, bought["id"])).json()["status"] == "paid"
    assert await shop.db.fetchval("SELECT count(*) FROM provider_charges WHERE reference = $1", f"order-{bought['id']}") == 1
