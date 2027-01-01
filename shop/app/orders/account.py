from app.common.cache import JsonCache
from app.common.db import Database
from app.orders import repo

SUMMARY_TTL_S = 60


def _key(user_id: int) -> str:
    return f"orders:summary:{user_id}"


async def summary(db: Database, cache: JsonCache, user_id: int) -> dict:
    found = await cache.get(_key(user_id))
    if found is None:
        found = await repo.spending(db, user_id)
        await cache.set(_key(user_id), found, SUMMARY_TTL_S)
    return found


async def changed(cache: JsonCache, user_id: int) -> None:
    await cache.delete(_key(user_id))
