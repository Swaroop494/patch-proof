"""The whole shop in one process, against a real Postgres and Redis. Only the network between services is replaced.

    async with running_shop() as shop:
        response = await shop.catalog.get("/products/1")
"""

import asyncio
import importlib
import os
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field

import asyncpg
import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from app.common.db import migrate
from app.common.service import Runtime
from app.common.settings import Settings
from app.common.telemetry import Capture
from app.common.tokens import issue

SERVICES = ("catalog", "orders", "inventory", "payments", "provider")


class _Network(httpx.AsyncBaseTransport):
    """Delivers requests for http://<service> to that service's app."""

    def __init__(self) -> None:
        self.apps: dict[str, httpx.ASGITransport] = {}

    def attach(self, name: str, app: FastAPI) -> None:
        self.apps[name] = httpx.ASGITransport(app=app, raise_app_exceptions=False)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self.apps[request.url.host].handle_async_request(request)


async def reseed(connection: asyncpg.Connection) -> None:
    """Empty every table and add the demo data again."""
    tables = await connection.fetchval(
        "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables WHERE schemaname = 'public'"
    )
    await connection.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
    await migrate(connection)


@dataclass
class Shop:
    settings: Settings
    db: asyncpg.Pool
    redis: Redis
    capture: Capture
    network: _Network
    lifespans: AsyncExitStack
    catalog: httpx.AsyncClient = field(init=False)
    orders: httpx.AsyncClient = field(init=False)
    inventory: httpx.AsyncClient = field(init=False)
    payments: httpx.AsyncClient = field(init=False)
    provider: httpx.AsyncClient = field(init=False)

    @property
    def logs(self) -> list[dict]:
        return self.capture.logs

    @property
    def spans(self) -> list[dict]:
        return self.capture.spans

    def auth(self, user_id: int, admin: bool = False, ttl_s: int = 3600) -> dict[str, str]:
        return {"Authorization": f"Bearer {issue(user_id, self.settings.token_secret, admin, ttl_s)}"}

    async def start(self, service: str, alias: str | None = None) -> httpx.AsyncClient:
        app = importlib.import_module(f"app.{service}.main").create_app(
            Runtime(self.settings, self.network, self.capture)
        )
        await self.lifespans.enter_async_context(app.router.lifespan_context(app))
        self.network.attach(alias or service, app)
        return await self.lifespans.enter_async_context(
            httpx.AsyncClient(base_url=f"http://{alias or service}", transport=self.network, timeout=30)
        )

    async def replica(self, service: str) -> httpx.AsyncClient:
        """A second instance of a service, like another server process: same database, own memory."""
        shared = {name: module for name, module in sys.modules.items() if name.partition(".")[0] == "app"}
        for name in shared:
            if name not in ("app", "app.common", "app.common.telemetry"):
                del sys.modules[name]
        try:
            return await self.start(service, f"{service}-replica-{len(self.network.apps)}")
        finally:
            sys.modules.update(shared)

    @asynccontextmanager
    async def hold_writes(self, table: str, settle_s: float = 0.3) -> AsyncIterator[None]:
        """Let reads of a table pass but keep writes waiting until the block ends.

        Requests started inside the block all do their reads before any of them writes, which makes a race
        between them happen every time. The block waits `settle_s` at its end for them to get that far.
        """
        async with self.db.acquire() as connection, connection.transaction():
            await connection.execute(f"LOCK TABLE {table} IN SHARE MODE")
            yield
            await asyncio.sleep(settle_s)

    async def reset(self) -> None:
        """Back to the seeded state, with no telemetry, and a provider that behaves."""
        async with self.db.acquire() as connection:
            await reseed(connection)
        await self.redis.flushdb()
        for name in SERVICES:
            state = self.network.apps[name].app.state
            if name == "catalog":
                state.suggestions.clear()
            if name == "provider":
                state.seen.clear()
        await self.provider.post("/control", json={"mode": "ok"})
        self.logs.clear()
        self.spans.clear()


@asynccontextmanager
async def running_shop() -> AsyncIterator[Shop]:
    settings = Settings(
        database_url=os.environ["DATABASE_URL"],
        redis_url=os.environ["REDIS_URL"],
        token_secret="test-token-secret",
        service_secret="test-service-secret",
        webhook_secret="test-webhook-secret",
        db_pool_size=5,
        db_acquire_timeout_s=1.5,
        provider_timeout_s=0.3,
        provider_backoff_s=0.02,
    )
    async with AsyncExitStack() as stack:
        db = await stack.enter_async_context(asyncpg.create_pool(settings.database_url, min_size=1, max_size=5))
        async with db.acquire() as connection:
            await connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
            await migrate(connection)
        redis = await stack.enter_async_context(Redis.from_url(settings.redis_url, decode_responses=True))
        await redis.flushdb()
        shop = Shop(settings, db, redis, Capture(), _Network(), stack)
        for name in SERVICES:
            setattr(shop, name, await shop.start(name))
        yield shop
