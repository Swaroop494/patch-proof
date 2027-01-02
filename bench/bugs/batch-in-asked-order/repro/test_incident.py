CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def test_a_product_that_is_not_sold_is_not_found(shop):
    assert (await add(shop, 1, CORD)).status_code == 200
    assert (await add(shop, 1, 9999)).status_code == 404
