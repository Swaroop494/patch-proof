CORD = 1


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def order(shop, user, product=CORD, quantity=1, key="k", coupon=None):
    await add(shop, user, product, quantity)
    return (await checkout(shop, user, key, coupon)).json()


async def test_the_history_needs_few_queries(shop):
    for n in range(12):
        await order(shop, 1, key=f"k{n}")
    shop.spans.clear()
    assert len((await shop.orders.get("/orders", headers=shop.auth(1))).json()["items"]) == 12
    queries = [s["attrs"]["db_queries"] for s in shop.spans if s["route"] == "GET /orders" and "db_queries" in s["attrs"]]
    assert queries[0] <= 4
