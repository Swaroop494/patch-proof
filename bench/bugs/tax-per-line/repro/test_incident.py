CORD = 1
WOOL = 5


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def test_tax_is_rounded_once_for_the_whole_order(shop):
    await add(shop, 1, CORD, 4)
    await add(shop, 1, WOOL, 3)
    bought = (await checkout(shop, 1)).json()
    assert (bought["subtotal_cents"], bought["tax_cents"], bought["total_cents"]) == (6050, 499, 6549)
