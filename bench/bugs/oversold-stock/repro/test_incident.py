import asyncio

CORD = 1
SCISSORS = 13


def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(client, shop, order_id, product=CORD, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await client.post("/reservations", json=body, headers=internal(shop))


async def stock(shop, product):
    return (await shop.inventory.get(f"/stock/{product}")).json()


async def test_the_last_units_are_sold_once(shop):
    async with shop.hold_writes("stock"):
        calls = [asyncio.create_task(reserve(shop.inventory, shop, n, SCISSORS, 2)) for n in (1, 2, 3)]
    statuses = sorted([(await call).status_code for call in calls])
    assert statuses == [201, 409, 409]
    assert (await stock(shop, SCISSORS))["available"] == 1
