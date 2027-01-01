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


async def test_owner_and_admin_read_it_and_nobody_else(shop):
    bought = await order(shop, 1)
    await pay(shop, 1, bought["id"])
    path = f"/orders/{bought['id']}/invoice"
    who = {"owner": shop.auth(1), "admin": shop.auth(9, admin=True), "other": shop.auth(2), "nobody": {}}
    statuses = {name: (await shop.orders.get(path, headers=headers)).status_code for name, headers in who.items()}
    assert statuses["owner"] == statuses["admin"] == 200
    assert statuses["other"] in (403, 404) and statuses["nobody"] == 401


async def test_an_unpaid_order_of_someone_else_is_not_revealed(shop):
    bought = await order(shop, 1)
    assert (await shop.orders.get(f"/orders/{bought['id']}/invoice", headers=shop.auth(2))).status_code in (403, 404)
    assert (await shop.orders.get(f"/orders/{bought['id']}/invoice", headers=shop.auth(1))).status_code == 409
