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


async def test_two_instances_do_not_sell_the_same_units(shop):
    other = await shop.replica("inventory")
    async with shop.hold_writes("stock"):
        calls = [asyncio.create_task(reserve(client, shop, n, SCISSORS, 2)) for n, client in enumerate((shop.inventory, other), 1)]
    assert sorted([(await call).status_code for call in calls]) == [201, 409]
    assert (await stock(shop, SCISSORS))["available"] == 1


async def test_everything_that_is_there_can_be_sold(shop):
    answers = await asyncio.gather(*(reserve(shop.inventory, shop, n, SCISSORS) for n in range(1, 7)))
    assert sorted(a.status_code for a in answers) == [201] * 3 + [409] * 3
    assert (await stock(shop, SCISSORS))["available"] == 0


async def test_an_order_is_reserved_completely_or_not_at_all(shop):
    lines = [{"product_id": CORD, "quantity": 1}, {"product_id": SCISSORS, "quantity": 4}]
    answer = await shop.inventory.post("/reservations", json={"order_id": 1, "lines": lines}, headers=internal(shop))
    assert answer.status_code == 409 and (await stock(shop, CORD))["reserved"] == 0
