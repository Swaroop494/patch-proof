"""Cached reads of the catalog, and the invalidation that keeps them honest."""

import hashlib

from app.catalog import repo
from app.catalog.models import Search
from app.common.cache import JsonCache, LocalCache
from app.common.db import Database

PRODUCT_TTL_S = 300
LISTING_TTL_S = 60
# Crawlers ask for products that do not exist over and over, so a miss is remembered too.
MISSING = {"missing": True}


def _product_key(product_id: int) -> str:
    return f"catalog:product:{product_id}"


def _listing_key(generation: int, query: Search) -> str:
    digest = hashlib.sha256(query.model_dump_json().encode()).hexdigest()
    return f"catalog:listing:{generation}:{digest}"


async def product(db: Database, cache: JsonCache, product_id: int) -> dict | None:
    key = _product_key(product_id)
    found = await cache.get(key)
    if found is None:
        rows = await repo.by_ids(db, [product_id])
        found = rows[0] if rows else MISSING
        await cache.set(key, found, PRODUCT_TTL_S)
    return None if found == MISSING else found


async def listing(db: Database, cache: JsonCache, query: Search) -> dict:
    key = _listing_key(await cache.generation("catalog"), query)
    found = await cache.get(key)
    if found is None:
        items, total = await repo.search(db, query)
        pages = -(-total // query.size)
        found = {
            "items": items,
            "total": total,
            "page": query.page,
            "pages": pages,
            "has_next": query.page < pages,
        }
        await cache.set(key, found, LISTING_TTL_S)
    return found


async def suggestions(db: Database, recent: LocalCache, text: str) -> list[dict]:
    """Completions for the search box. They may lag behind a change for as long as an entry lives."""
    key = text.strip().lower()
    found = recent.get(key)
    if found is None:
        found = await repo.suggest(db, key)
        recent.set(key, found)
    return found


async def changed(cache: JsonCache, product_ids: list[int]) -> None:
    """Call after every write: drops the products themselves and every listing."""
    await cache.delete(*(_product_key(product_id) for product_id in product_ids))
    await cache.bump_generation("catalog")
