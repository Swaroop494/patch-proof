import json
import logging
import time
from collections import OrderedDict

from redis.asyncio import Redis
from redis.exceptions import RedisError

log = logging.getLogger("shop.cache")


class JsonCache:
    """Redis as a cache: when it is down the callers go to the database instead of failing."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get(self, key: str):
        try:
            value = await self._redis.get(key)
        except RedisError:
            log.warning("cache_unavailable", exc_info=True)
            return None
        return None if value is None else json.loads(value)

    async def set(self, key: str, value, ttl_s: int) -> None:
        try:
            await self._redis.set(key, json.dumps(value), ex=ttl_s)
        except RedisError:
            log.warning("cache_unavailable", exc_info=True)

    async def delete(self, *keys: str) -> None:
        try:
            await self._redis.delete(*keys)
        except RedisError:
            log.warning("cache_unavailable", exc_info=True)

    async def generation(self, name: str) -> int:
        """Part of the keys of a group of entries. Bumping it drops the whole group at once."""
        try:
            return int(await self._redis.get(f"generation:{name}") or 0)
        except RedisError:
            log.warning("cache_unavailable", exc_info=True)
            return 0

    async def bump_generation(self, name: str) -> None:
        try:
            await self._redis.incr(f"generation:{name}")
        except RedisError:
            log.warning("cache_unavailable", exc_info=True)


class LocalCache:
    """In-process cache that forgets the least recently used entry when it is full."""

    def __init__(self, max_entries: int, ttl_s: float) -> None:
        self._max_entries = max_entries
        self._ttl_s = ttl_s
        self._entries: OrderedDict[str, tuple[float, object]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: str):
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= time.monotonic():
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return value

    def set(self, key: str, value) -> None:
        self._entries[key] = (time.monotonic() + self._ttl_s, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()
