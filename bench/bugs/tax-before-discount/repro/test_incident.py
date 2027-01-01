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


async def test_tax_is_paid_on_the_discounted_price(shop):
    bought = await order(shop, 1, WOOL, 2, coupon="WELCOME10")
    assert (bought["subtotal_cents"], bought["discount_cents"]) == (2300, 230)
    assert bought["tax_cents"] == 171
