CORD = 1


def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(client, shop, order_id, product=CORD, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await client.post("/reservations", json=body, headers=internal(shop))


async def stock(shop, product):
    return (await shop.inventory.get(f"/stock/{product}")).json()


async def test_a_repeated_commit_sells_once(shop):
    await reserve(shop.inventory, shop, 1, CORD, 4)
    for _ in range(2):
        assert (await shop.inventory.post("/reservations/1/commit", headers=internal(shop))).status_code == 200
    now = await stock(shop, CORD)
    assert (now["stock"], now["reserved"]) == (36, 0)
