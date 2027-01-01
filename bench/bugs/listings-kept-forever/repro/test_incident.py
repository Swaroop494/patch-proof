import gc
import tracemalloc


async def visit(shop, first):
    for n in range(first, first + 200):
        await shop.catalog.get("/products", params={"max_price": 10_000 + n})


async def test_visitors_leave_no_memory_behind(shop):
    kept = []
    tracemalloc.start()
    for first in (0, 200):
        await visit(shop, first)
        gc.collect()
        kept.append(tracemalloc.take_snapshot().filter_traces([tracemalloc.Filter(True, "*/app/catalog/*")]).statistics("filename"))
    tracemalloc.stop()
    before, after = (sum(s.size for s in stats) for stats in kept)
    assert after - before < 300_000
