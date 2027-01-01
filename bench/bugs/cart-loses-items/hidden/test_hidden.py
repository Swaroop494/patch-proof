import asyncio

CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def quantity(shop):
    return (await shop.orders.get("/cart", headers=shop.auth(1))).json()["lines"][0]["quantity"]


async def test_the_limit_holds_for_overlapping_additions(shop):
    async with shop.hold_writes("cart_items"):
        calls = [asyncio.create_task(add(shop, 1, CORD, 30)) for _ in range(2)]
    assert sorted([(await call).status_code for call in calls]) == [200, 409]
    assert await quantity(shop) == 30


async def test_additions_add_up(shop):
    await add(shop, 1, CORD, 3)
    async with shop.hold_writes("cart_items"):
        calls = [asyncio.create_task(add(shop, 1, CORD, n)) for n in (1, 2, 4)]
    for call in calls:
        await call
    assert await quantity(shop) == 10
