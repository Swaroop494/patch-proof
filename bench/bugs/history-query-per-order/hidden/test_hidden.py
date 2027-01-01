CORD = 1
TWINE = 2


async def add(shop, user, product, quantity=1):
    body = {"product_id": product, "quantity": quantity}
    return await shop.orders.post("/cart/items", json=body, headers=shop.auth(user))


async def checkout(shop, user, key="k", coupon=None):
    headers = {**shop.auth(user), "Idempotency-Key": key}
    return await shop.orders.post("/checkout", json={"coupon": coupon}, headers=headers)


async def order(shop, user, product=CORD, quantity=1, key="k", coupon=None):
    await add(shop, user, product, quantity)
    return (await checkout(shop, user, key, coupon)).json()


async def pay(shop, user, order_id):
    return await shop.orders.post(f"/orders/{order_id}/pay", json={"card_token": "tok_visa"}, headers=shop.auth(user))


async def history(shop):
    shop.spans.clear()
    items = (await shop.orders.get("/orders", headers=shop.auth(1))).json()["items"]
    return items, next(s["attrs"]["db_queries"] for s in shop.spans if s["route"] == "GET /orders" and "db_queries" in s["attrs"])


async def test_queries_do_not_grow_with_the_page(shop):
    await order(shop, 1, key="first")
    _, few = await history(shop)
    for n in range(10):
        await order(shop, 1, TWINE, 2, key=f"k{n}")
    items, many = await history(shop)
    assert many <= few + 1 and len(items) == 11
    assert [[line["product_id"] for line in o["lines"]] for o in items] == [[TWINE]] * 10 + [[CORD]]


async def test_the_history_is_never_out_of_date(shop):
    bought = await order(shop, 1)
    assert (await history(shop))[0][0]["status"] == "pending"
    await pay(shop, 1, bought["id"])
    assert (await history(shop))[0][0]["status"] == "paid"
