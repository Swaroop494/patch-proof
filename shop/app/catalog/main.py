from collections.abc import AsyncIterator

from fastapi import FastAPI
from redis.exceptions import RedisError
from starlette.datastructures import State

from app.catalog.routes import router
from app.common.cache import LocalCache
from app.common.service import Runtime, create_service


async def lifespan(state: State) -> AsyncIterator[None]:
    state.suggestions = LocalCache(max_entries=500, ttl_s=30)
    yield


async def gauges(state: State) -> dict[str, float]:
    values = {"cache_entries": len(state.suggestions)}
    try:
        keyspace = (await state.redis.info("keyspace")).get("db0", {"keys": 0, "expires": 0})
    except RedisError:
        return values
    return values | {
        "redis_keys": keyspace["keys"],
        "redis_keys_without_expiry": keyspace["keys"] - keyspace["expires"],
    }


def create_app(runtime: Runtime | None = None) -> FastAPI:
    return create_service("catalog", router, gauges, runtime, lifespan)
