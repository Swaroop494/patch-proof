"""Staff changing products that customers are looking at."""

from scenarios._traffic import CORD, TWINE, WOOL, expect, fill_cart


async def run(shop) -> None:
    admin = shop.auth(999, admin=True)

    async def look(product: int) -> int:
        return (await shop.catalog.get(f"/products/{product}")).json()["price_cents"]

    async def check(product: int, cents: int, route: str) -> None:
        shown = await look(product)
        expect(shop, shown == cents, "A product page shows the current price", "catalog", route, f"product {product} costs {cents}, shown {shown}")
        listed = (await shop.catalog.get("/products", params={"size": 100})).json()["items"]
        listed = next(item["price_cents"] for item in listed if item["id"] == product)
        expect(shop, listed == cents, "The product list shows the current price", "catalog", route, f"product {product} costs {cents}, listed {listed}")

    for product in (CORD, TWINE, WOOL):
        await look(product)
    await shop.catalog.get("/products", params={"size": 100})
    await shop.catalog.patch(f"/products/{WOOL}", json={"price_cents": 1234}, headers=admin)
    await check(WOOL, 1234, "PATCH /products/{product_id}")
    rows = [("CRD-001", "5000000001", "Cotton Cord 10 m", 701), ("CRD-002", "5000000002", "Jute Twine 50 m", 502), ("NEW-001", "5100000001", "Silk Cord 5 m", 1900)]
    products = [{"sku": sku, "barcode": code, "name": name, "category": "cord", "price_cents": cents} for sku, code, name, cents in rows]
    await shop.catalog.post("/products/import", json={"products": products}, headers=admin)
    await check(CORD, 701, "POST /products/import")
    await check(TWINE, 502, "POST /products/import")
    product = {"sku": "NEW-002", "barcode": "5100000002", "name": "Silk Cord 10 m", "category": "cord", "price_cents": 3500}
    await shop.catalog.post("/products", json=product, headers=admin)
    await shop.inventory.post(f"/stock/{CORD}/restock", json={"quantity": 5}, headers=admin)
    await shop.inventory.get("/stock/low", headers=admin)

    await fill_cart(shop, 1, {TWINE: 1, WOOL: 1})
    await shop.catalog.patch(f"/products/{TWINE}", json={"active": False}, headers=admin)
    cart = (await shop.orders.get("/cart", headers=shop.auth(1))).json()
    left = [line["product_id"] for line in cart.get("lines", [])]
    expect(shop, left == [WOOL], "A cart keeps what is still sold", "orders", "GET /cart", f"product {TWINE} was withdrawn, the cart shows {left}")
