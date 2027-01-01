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


async def lose_an_answer(shop):
    await shop.provider.post("/control", json={"mode": "lost", "times": 1, "hang_s": 0.5})


async def test_charges_and_refunds_happen_once(shop):
    bought = await order(shop, 1, WOOL)
    await lose_an_answer(shop)
    await pay(shop, 1, bought["id"])
    await lose_an_answer(shop)
    assert (await refund(shop, bought["id"], 300, "r")).status_code == 201
    row = await shop.db.fetchrow("SELECT count(*) AS n, sum(refunded_cents) AS back FROM provider_charges")
    assert (row["n"], row["back"]) == (1, 300)


async def test_cancelling_returns_the_money_once(shop):
    bought = await order(shop, 1, WOOL)
    await pay(shop, 1, bought["id"])
    await lose_an_answer(shop)
    await shop.orders.post(f"/orders/{bought['id']}/cancel", headers=shop.auth(1))
    assert await shop.db.fetchval("SELECT sum(refunded_cents) FROM provider_charges") == bought["total_cents"]


async def test_short_outages_are_still_survived(shop):
    bought = await order(shop, 1)
    await shop.provider.post("/control", json={"mode": "error", "times": 2})
    assert (await pay(shop, 1, bought["id"])).status_code == 200
