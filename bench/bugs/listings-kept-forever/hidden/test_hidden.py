import gc
import tracemalloc


async def kept_after(shop, first, count):
    for n in range(first, first + count):
        await shop.catalog.get("/products", params={"max_price": 10_000 + n})
    gc.collect()
    found = tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, "*/app/catalog/*")]).statistics("filename")
    return sum(s.size for s in found)


async def test_memory_stops_growing(shop):
    """A cache with a sensible bound is fine: only growth after many different searches counts."""
    tracemalloc.start()
    before = await kept_after(shop, 0, 600)
    after = await kept_after(shop, 600, 400)
    tracemalloc.stop()
    assert after - before < 400_000


async def test_listings_stay_current(shop):
    await shop.catalog.get("/products", params={"size": 100})
    await shop.catalog.patch("/products/1", json={"price_cents": 5}, headers=shop.auth(9, admin=True))
    items = (await shop.catalog.get("/products", params={"size": 100})).json()["items"]
    assert next(p["price_cents"] for p in items if p["id"] == 1) == 5
