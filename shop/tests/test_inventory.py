def internal(shop):
    return {"X-Service-Secret": shop.settings.service_secret}


async def reserve(shop, order_id, product=1, quantity=1):
    body = {"order_id": order_id, "lines": [{"product_id": product, "quantity": quantity}]}
    return await shop.inventory.post("/reservations", json=body, headers=internal(shop))


async def level(shop, product=1):
    found = (await shop.inventory.get(f"/stock/{product}")).json()
    return found["stock"], found["reserved"], found["available"]


async def test_reserve_commit_and_return(shop):
    assert (await reserve(shop, 1, quantity=4)).status_code == 201
    assert await level(shop) == (40, 4, 36)
    await shop.inventory.post("/reservations/1/commit", headers=internal(shop))
    assert await level(shop) == (36, 0, 36)
    await shop.inventory.post("/reservations/1/release", headers=internal(shop))
    assert await level(shop) == (40, 0, 40)


async def test_more_than_the_stock_is_refused(shop):
    assert (await reserve(shop, 1, product=13, quantity=4)).status_code == 409
    assert (await reserve(shop, 2, product=13, quantity=3)).status_code == 201
    assert (await reserve(shop, 3, product=13, quantity=1)).status_code == 409


async def test_an_order_reserves_once(shop):
    assert (await reserve(shop, 1)).status_code == 201
    assert (await reserve(shop, 1)).status_code == 409
    assert await level(shop) == (40, 1, 39)


async def test_nothing_to_commit_is_a_conflict(shop):
    assert (await shop.inventory.post("/reservations/5/commit", headers=internal(shop))).status_code == 409


async def test_old_reservations_expire(shop):
    await reserve(shop, 1, quantity=2)
    answer = await shop.inventory.post("/reservations/expire", json={"older_than_s": 0}, headers=shop.auth(1, admin=True))
    assert answer.json() == {"released": 1} and await level(shop) == (40, 0, 40)


async def test_restock_and_low_stock(shop):
    admin = shop.auth(1, admin=True)
    low = [item["product_id"] for item in (await shop.inventory.get("/stock/low", headers=admin)).json()]
    assert low == [13, 8, 22]
    await shop.inventory.post("/stock/13/restock", json={"quantity": 10}, headers=admin)
    assert await level(shop, 13) == (13, 0, 13)


async def test_reservations_are_internal(shop):
    body = {"order_id": 1, "lines": [{"product_id": 1, "quantity": 1}]}
    assert (await shop.inventory.post("/reservations", json=body, headers=shop.auth(1))).status_code == 403
