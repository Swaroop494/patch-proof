CORD = 1
SCISSORS = 13


def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(client, shop, order_id, product=CORD, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await client.post("/reservations", json=body, headers=internal(shop))


async def test_inventory_survives_refused_reservations(shop):
    for n in range(1, 8):
        assert (await reserve(shop.inventory, shop, n, SCISSORS, 99)).status_code == 409
    assert (await reserve(shop.inventory, shop, 50)).status_code == 201
