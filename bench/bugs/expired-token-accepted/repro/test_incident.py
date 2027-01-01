async def test_an_old_token_is_refused(shop):
    assert (await shop.orders.get("/cart", headers=shop.auth(1, ttl_s=-7200))).status_code == 401
    assert (await shop.orders.get("/cart", headers=shop.auth(1))).status_code == 200
