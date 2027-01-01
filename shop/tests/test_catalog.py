async def test_products_are_paged_and_sorted(shop):
    page = (await shop.catalog.get("/products", params={"sort": "price_asc", "size": 5})).json()
    prices = [item["price_cents"] for item in page["items"]]
    assert len(prices) == 5 and prices == sorted(prices)
    assert (page["total"], page["pages"], page["has_next"]) == (23, 5, True)


async def test_every_product_appears_once_over_all_pages(shop):
    seen = []
    for page in range(1, 5):
        seen += [p["id"] for p in (await shop.catalog.get("/products", params={"page": page, "size": 6})).json()["items"]]
    assert len(seen) == len(set(seen)) == 23


async def test_search_takes_wildcards_literally(shop):
    found = (await shop.catalog.get("/products", params={"q": "100%"})).json()["items"]
    assert [item["sku"] for item in found] == ["WOL-004"]
    assert (await shop.catalog.get("/products", params={"q": "_"})).json()["total"] == 0


async def test_filters_by_category_and_price(shop):
    found = (await shop.catalog.get("/products", params={"category": "wool", "max_price": 1150})).json()["items"]
    assert {item["sku"] for item in found} == {"WOL-001", "WOL-002", "WOL-003"}


async def test_suggestions_complete_a_prefix(shop):
    names = [item["name"] for item in (await shop.catalog.get("/products/suggest", params={"q": "Bamboo"})).json()]
    assert names == ["Bamboo Needles 4 mm", "Bamboo Needles 6 mm"]


async def test_unknown_and_inactive_products_are_not_found(shop):
    for product in (24, 9999):
        assert (await shop.catalog.get(f"/products/{product}")).status_code == 404


async def test_scan_finds_sku_and_barcode_in_order(shop):
    found = (await shop.catalog.post("/products/scan", json={"codes": ["5000000005", "CRD-001", "nope"]})).json()
    assert [item["id"] for item in found] == [5, 1]


async def test_a_changed_price_is_shown(shop):
    admin = shop.auth(1, admin=True)
    await shop.catalog.get("/products/3")
    assert (await shop.catalog.patch("/products/3", json={"price_cents": 99}, headers=admin)).status_code == 200
    assert (await shop.catalog.get("/products/3")).json()["price_cents"] == 99


async def test_only_admins_change_products(shop):
    assert (await shop.catalog.patch("/products/3", json={"price_cents": 1}, headers=shop.auth(1))).status_code == 403
    assert (await shop.catalog.patch("/products/3", json={"price_cents": 1})).status_code == 401


async def test_import_adds_products(shop):
    product = {"sku": "X-1", "barcode": "1", "name": "New", "category": "cord", "price_cents": 5}
    answer = await shop.catalog.post("/products/import", json={"products": [product]}, headers=shop.auth(1, admin=True))
    assert answer.json() == {"imported": 1}
    assert (await shop.catalog.get("/products", params={"q": "New"})).json()["total"] == 1
