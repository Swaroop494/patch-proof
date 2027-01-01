from fastapi import FastAPI
from starlette.datastructures import State

from app.common.service import Runtime, create_service
from app.orders.routes import router


async def gauges(state: State) -> dict[str, float]:
    row = await state.db.fetchrow(
        """
        SELECT count(*) AS shop_orders,
            count(*) FILTER (WHERE status = 'pending') AS shop_orders_pending,
            count(*) FILTER (WHERE status = 'paid') AS shop_orders_paid,
            count(*) FILTER (WHERE status = 'cancelling') AS shop_orders_cancelling,
            count(*) FILTER (WHERE status = 'failed') AS shop_orders_failed
        FROM orders
        """
    )
    return dict(row)


def create_app(runtime: Runtime | None = None) -> FastAPI:
    return create_service("orders", router, gauges, runtime)
