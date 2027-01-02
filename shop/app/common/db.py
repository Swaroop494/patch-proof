import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

from app.common.errors import Unavailable
from app.common.settings import Settings
from app.common.telemetry import count_query, span

log = logging.getLogger("shop.db")
SQL = Path(__file__).parent
SLOW_QUERY_MS = 100


async def _traced(call, sql: str, *args, **options):
    count_query()
    with span("db.query", **{"db.statement": " ".join(sql.split())}) as current:
        begin = time.perf_counter()
        result = await call(sql, *args, **options)
        elapsed_ms = (time.perf_counter() - begin) * 1000
        if isinstance(result, list):
            current.set_attribute("db.rows", len(result))
        if elapsed_ms > SLOW_QUERY_MS:
            log.warning("slow_query", extra={"statement": " ".join(sql.split()), "duration_ms": round(elapsed_ms, 1)})
        return result


class TracedConnection(asyncpg.Connection):
    async def fetch(self, query, *args, **options):
        return await _traced(super().fetch, query, *args, **options)

    async def fetchrow(self, query, *args, **options):
        return await _traced(super().fetchrow, query, *args, **options)

    async def fetchval(self, query, *args, **options):
        return await _traced(super().fetchval, query, *args, **options)

    async def execute(self, query, *args, **options):
        return await _traced(super().execute, query, *args, **options)


class Database:
    def __init__(self, pool: asyncpg.Pool, acquire_timeout_s: float) -> None:
        self.pool = pool
        self._acquire_timeout_s = acquire_timeout_s

    @classmethod
    async def connect(cls, settings: Settings) -> "Database":
        pool = await asyncpg.create_pool(
            settings.database_url,
            min_size=1,
            max_size=settings.db_pool_size,
            command_timeout=10,
            connection_class=TracedConnection,
        )
        return cls(pool, settings.db_acquire_timeout_s)

    async def acquire(self) -> asyncpg.Connection:
        """Hand back with `release`. Prefer `connection` or `transaction`, which do that for you."""
        try:
            return await self.pool.acquire(timeout=self._acquire_timeout_s)
        except TimeoutError as error:
            raise Unavailable("the database") from error

    async def release(self, connection: asyncpg.Connection) -> None:
        await self.pool.release(connection)

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[asyncpg.Connection]:
        connection = await self.acquire()
        try:
            yield connection
        finally:
            await self.release(connection)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[asyncpg.Connection]:
        async with self.connection() as connection, connection.transaction():
            yield connection

    async def fetch(self, sql: str, *args) -> list[asyncpg.Record]:
        async with self.connection() as connection:
            return await connection.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args) -> asyncpg.Record | None:
        async with self.connection() as connection:
            return await connection.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args):
        async with self.connection() as connection:
            return await connection.fetchval(sql, *args)

    async def execute(self, sql: str, *args) -> str:
        async with self.connection() as connection:
            return await connection.execute(sql, *args)


async def migrate(connection: asyncpg.Connection) -> None:
    """Create whatever is missing and add the demo data. Safe to run again."""
    async with connection.transaction():
        await connection.execute((SQL / "schema.sql").read_text("utf-8"))
        await connection.execute((SQL / "seed.sql").read_text("utf-8"))
