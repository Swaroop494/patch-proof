import asyncio

CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def test_overlapping_additions_all_count(shop):
    async with shop.hold_writes("cart_items"):
        calls = [asyncio.create_task(add(shop, 1, CORD, 2)) for _ in range(4)]
    for call in calls:
        assert (await call).status_code == 200
    assert (await shop.orders.get("/cart", headers=shop.auth(1))).json()["lines"][0]["quantity"] == 8
