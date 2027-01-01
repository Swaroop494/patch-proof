CORD = 1
SCISSORS = 13


def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(client, shop, order_id, product=CORD, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await client.post("/reservations", json=body, headers=internal(shop))


async def stock(shop, product):
    return (await shop.inventory.get(f"/stock/{product}")).json()


async def test_repeated_reservations_do_not_use_up_connections(shop):
    assert (await reserve(shop.inventory, shop, 1)).status_code == 201
    for _ in range(8):
        assert (await reserve(shop.inventory, shop, 1)).status_code == 409
    assert (await reserve(shop.inventory, shop, 2)).status_code == 201


async def test_sold_out_products_do_not_use_up_connections(shop):
    for n in range(1, 9):
        assert (await reserve(shop.inventory, shop, n, SCISSORS, 99)).status_code == 409
    assert (await stock(shop, SCISSORS))["available"] == 3
