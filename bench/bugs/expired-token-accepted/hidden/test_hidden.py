async def test_a_token_ends_when_it_says(shop):
    for ttl, status in ((-86400, 401), (-60, 401), (-1, 401), (30, 200)):
        assert (await shop.orders.get("/cart", headers=shop.auth(1, ttl_s=ttl))).status_code == status, ttl


async def test_expired_admins_lose_their_rights_everywhere(shop):
    old = shop.auth(9, admin=True, ttl_s=-60)
    assert (await shop.catalog.patch("/products/1", json={"price_cents": 1}, headers=old)).status_code == 401
    assert (await shop.inventory.get("/stock/low", headers=old)).status_code == 401
