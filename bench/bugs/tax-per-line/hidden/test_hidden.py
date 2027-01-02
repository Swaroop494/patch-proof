CORD = 1
TWINE = 2
WOOL = 5


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


def tax(cents):
    return int(cents * 825 / 10_000 + 0.5)


async def test_tax_of_orders_with_several_lines(shop):
    await add(shop, 1, CORD, 4)
    await add(shop, 1, WOOL, 3)
    await add(shop, 1, TWINE)
    bought = (await checkout(shop, 1)).json()
    assert (bought["subtotal_cents"], bought["tax_cents"]) == (6530, tax(6530))


async def test_tax_with_every_coupon_and_quantity(shop):
    user = 10
    for product in (CORD, TWINE, WOOL):
        for quantity in range(1, 7):
            for coupon in ("WELCOME10", "FIVEOFF"):
                user += 1
                await add(shop, user, product, quantity)
                bought = (await checkout(shop, user, coupon=coupon)).json()
                if "id" in bought:
                    left = bought["subtotal_cents"] - bought["discount_cents"]
                    assert bought["tax_cents"] == tax(left), (product, quantity, coupon)
