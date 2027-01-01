from collections.abc import AsyncIterator

from fastapi import FastAPI
from starlette.datastructures import State

from app.common.service import Runtime, create_service
from app.payments.provider_client import ProviderClient
from app.payments.routes import router


async def lifespan(state: State) -> AsyncIterator[None]:
    state.provider = ProviderClient(state.settings, state.transport)
    yield
    await state.provider.close()


async def gauges(state: State) -> dict[str, float]:
    row = await state.db.fetchrow(
        """
        SELECT coalesce(sum(amount_cents) FILTER (WHERE status = 'captured'), 0) AS shop_captured_cents,
            coalesce(sum(refunded_cents), 0) AS shop_refunded_cents,
            count(*) FILTER (WHERE status = 'pending') AS shop_payments_pending,
            count(*) FILTER (WHERE status = 'captured') - count(DISTINCT order_id) FILTER (WHERE status = 'captured')
                AS shop_orders_charged_twice
        FROM payments
        """
    )
    return dict(row)


def create_app(runtime: Runtime | None = None) -> FastAPI:
    return create_service("payments", router, gauges, runtime, lifespan)
