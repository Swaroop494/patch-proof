def product(sku, name, cents):
    return {"sku": sku, "barcode": "b" + sku, "name": name, "category": "cord", "price_cents": cents}


async def test_every_imported_product_is_current(shop):
    for product_id in (1, 2, 3):
        await shop.catalog.get(f"/products/{product_id}")
    rows = [product("CRD-001", "A", 1), product("CRD-002", "B", 2)]
    await shop.catalog.post("/products/import", json={"products": rows}, headers=shop.auth(9, admin=True))
    shown = [(await shop.catalog.get(f"/products/{n}")).json() for n in (1, 2, 3)]
    assert [(p["name"], p["price_cents"]) for p in shown] == [("A", 1), ("B", 2), ("Sailor's Knot Cord", 1290)]


async def test_a_product_that_was_missing_appears(shop):
    assert (await shop.catalog.get("/products/25")).status_code == 404
    await shop.catalog.post("/products/import", json={"products": [product("N-1", "New", 9)]}, headers=shop.auth(9, admin=True))
    new = (await shop.catalog.get("/products", params={"q": "New"})).json()["items"][0]["id"]
    assert (await shop.catalog.get(f"/products/{new}")).status_code == 200


async def test_product_pages_are_still_cached(shop):
    await shop.catalog.get("/products/1")
    shop.spans.clear()
    await shop.catalog.get("/products/1")
    assert next(s["attrs"]["db_queries"] for s in shop.spans if "db_queries" in s["attrs"]) == 0
