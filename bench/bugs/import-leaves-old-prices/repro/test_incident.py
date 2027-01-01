async def test_an_imported_price_is_shown_at_once(shop):
    await shop.catalog.get("/products/1")
    product = {"sku": "CRD-001", "barcode": "5000000001", "name": "Cotton Cord 10 m", "category": "cord", "price_cents": 777}
    await shop.catalog.post("/products/import", json={"products": [product]}, headers=shop.auth(9, admin=True))
    assert (await shop.catalog.get("/products/1")).json()["price_cents"] == 777
