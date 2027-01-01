"""What every service has in common: its connections, error answers, health and metrics."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.asyncio import Redis
from starlette.datastructures import State

from app.common.cache import JsonCache
from app.common.db import Database
from app.common.errors import ShopError
from app.common.http import ServiceClient
from app.common.settings import Settings
from app.common.telemetry import Capture, Telemetry, TelemetryMiddleware

log = logging.getLogger("shop.service")


@dataclass(frozen=True)
class Runtime:
    """Where a service runs: real network and telemetry by default, in-memory ones in the tests."""

    settings: Settings
    transport: httpx.AsyncBaseTransport | None = None
    capture: Capture | None = None


Gauges = Callable[[State], Awaitable[dict[str, float]]]


def create_service(
    name: str,
    router: APIRouter,
    gauges: Gauges,
    runtime: Runtime | None,
    lifespan: Callable[[State], AsyncIterator[None]] | None = None,
) -> FastAPI:
    runtime = runtime or Runtime(Settings.from_env())
    settings = runtime.settings
    telemetry = Telemetry(name, settings.otlp_endpoint, runtime.capture)

    def client(target: str, url: str) -> ServiceClient:
        return ServiceClient(target, url, settings.service_secret, settings.service_timeout_s, runtime.transport)

    @asynccontextmanager
    async def connections(app: FastAPI) -> AsyncIterator[None]:
        state = app.state
        state.db = await Database.connect(settings)
        redis = Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2)
        state.redis = redis
        state.cache = JsonCache(redis)
        state.catalog = client("catalog", settings.catalog_url)
        state.inventory = client("inventory", settings.inventory_url)
        state.payments = client("payments", settings.payments_url)
        try:
            async with (asynccontextmanager(lifespan)(state) if lifespan else _nothing()):
                yield
        finally:
            for upstream in (state.catalog, state.inventory, state.payments):
                await upstream.close()
            await redis.aclose()
            state.db.pool.terminate()
            telemetry.shutdown()

    app = FastAPI(title=f"Shop {name}", lifespan=connections)
    app.state.settings = settings
    app.state.transport = runtime.transport
    app.add_middleware(TelemetryMiddleware, telemetry=telemetry)
    app.include_router(router)

    @app.exception_handler(ShopError)
    async def expected_failure(request: Request, error: ShopError) -> JSONResponse:
        if error.status >= 500:
            log.warning("dependency_failed", exc_info=error)
        return JSONResponse({"detail": error.detail}, error.status)

    @app.get("/health")
    async def health(db: "Db") -> dict[str, str]:
        await db.fetchval("SELECT 1")
        return {"status": "ok", "service": name}

    @app.get("/metrics")
    async def metrics(request: Request) -> Response:
        for gauge, value in (await gauges(request.app.state)).items():
            telemetry.set_gauge(gauge, value)
        return Response(generate_latest(telemetry.registry), media_type=CONTENT_TYPE_LATEST)

    return app


@asynccontextmanager
async def _nothing() -> AsyncIterator[None]:
    yield


def _from_state(name: str):
    def dependency(request: Request):
        return getattr(request.app.state, name)

    return Depends(dependency)


Db = Annotated[Database, _from_state("db")]
Cache = Annotated[JsonCache, _from_state("cache")]
Catalog = Annotated[ServiceClient, _from_state("catalog")]
Inventory = Annotated[ServiceClient, _from_state("inventory")]
Payments = Annotated[ServiceClient, _from_state("payments")]
