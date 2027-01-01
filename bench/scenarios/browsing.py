"""Visitors and crawlers in the catalog. Their filters differ every time, as price sliders do."""

import random

from scenarios._traffic import together


async def run(shop) -> None:
    for page in (1, 2, 3):
        await shop.catalog.get("/products", params={"page": page, "size": 10, "sort": "price_asc"})
    for _ in range(12):
        limits = [random.randrange(10_000, 10_000_000) for _ in range(5)]
        await together(*(shop.catalog.get("/products", params={"max_price": limit}) for limit in limits))
    for product in (1, 2, 3, 1, 2, 3, 24, 9999):
        await shop.catalog.get(f"/products/{product}")
    for text in ("wool", "co", "cotton", "x", "linen"):
        await shop.catalog.get("/products/suggest", params={"q": text})
    await shop.catalog.post("/products/scan", json={"codes": ["CRD-001", "5000000005", "nothing"]})
