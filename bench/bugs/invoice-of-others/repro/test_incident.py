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


async def test_an_invoice_is_private(shop):
    bought = await order(shop, 1)
    await pay(shop, 1, bought["id"])
    path = f"/orders/{bought['id']}/invoice"
    assert (await shop.orders.get(path, headers=shop.auth(1))).status_code == 200
    assert (await shop.orders.get(path, headers=shop.auth(2))).status_code in (403, 404)
