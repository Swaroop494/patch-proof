TWINE = 2
WOOL = 5


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def test_a_cart_shows_what_is_left_of_it(shop):
    await add(shop, 1, TWINE)
    await add(shop, 1, WOOL, 2)
    await shop.catalog.patch(f"/products/{TWINE}", json={"active": False}, headers=shop.auth(9, admin=True))
    shown = await shop.orders.get("/cart", headers=shop.auth(1))
    assert shown.status_code == 200
    cart = shown.json()
    assert ([line["product_id"] for line in cart["lines"]], cart["unavailable"]) == ([WOOL], [TWINE])
    assert (await checkout(shop, 1)).status_code == 409


async def test_products_that_are_not_sold_are_not_found(shop):
    for product in (24, 9999):
        assert (await add(shop, 1, product)).status_code == 404


async def test_the_batch_leaves_out_what_it_does_not_know(shop):
    found = await shop.catalog.get("/products/batch", params={"ids": "5,9999,2,24"})
    assert {product["id"] for product in found.json()} == {TWINE, WOOL}
