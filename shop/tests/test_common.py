async def test_a_busy_database_is_reported_as_unavailable(shop):
    db = shop.network.apps["payments"].app.state.db
    db._acquire_timeout_s = 0.05
    held = [await db.acquire() for _ in range(shop.settings.db_pool_size)]
    body = {"order_id": 1, "amount_cents": 100, "card_token": "tok_visa"}
    headers = {"X-Service-Secret": shop.settings.service_secret}
    assert (await shop.payments.post("/payments", json=body, headers=headers)).status_code == 503
    for connection in held:
        await db.release(connection)
    assert (await shop.payments.post("/payments", json=body, headers=headers)).status_code == 200
