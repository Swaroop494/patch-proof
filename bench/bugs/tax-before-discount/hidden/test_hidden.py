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


async def test_tax_for_every_kind_of_coupon(shop):
    expected = {None: (0, 190), "WELCOME10": (230, 171), "LAUNCH20": (460, 152), "FIVEOFF": (500, 149), "STUDIO50": (2300, 0)}
    for user, (coupon, (discount, tax)) in enumerate(expected.items(), 1):
        bought = await order(shop, user, WOOL, 2, coupon=coupon)
        assert (bought["discount_cents"], bought["tax_cents"]) == (discount, tax), coupon
        assert bought["total_cents"] == 2300 - discount + tax
