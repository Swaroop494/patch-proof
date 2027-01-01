from fastapi import FastAPI
from starlette.datastructures import State

from app.common.service import Runtime, create_service
from app.inventory.routes import router


async def gauges(state: State) -> dict[str, float]:
    row = await state.db.fetchrow(
        """
        SELECT count(*) FILTER (WHERE stock < 0 OR reserved < 0) AS shop_stock_negative_products,
            count(*) FILTER (WHERE reserved > stock) AS shop_stock_oversold_products,
            coalesce(sum(stock), 0) AS shop_stock_units,
            coalesce(sum(reserved), 0) AS shop_stock_reserved_units
        FROM stock
        """
    )
    return dict(row)


def create_app(runtime: Runtime | None = None) -> FastAPI:
    return create_service("inventory", router, gauges, runtime)
