from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.common.auth import AdminUser, ServiceCaller
from app.common.errors import NotFound
from app.common.models import Id
from app.common.service import Db
from app.inventory import repo, reservations
from app.inventory.models import Expire, Reservation, Restock

router = APIRouter()


@router.get("/stock")
async def stock_levels(ids: Annotated[list[Id], Query(min_length=1, max_length=100)], db: Db) -> list[dict]:
    return await repo.levels(db, ids)


@router.get("/stock/low")
async def low_stock(admin: AdminUser, db: Db) -> list[dict]:
    return await repo.low(db)


@router.get("/stock/{product_id}")
async def stock_level(product_id: Id, db: Db) -> dict:
    found = await repo.levels(db, [product_id])
    if not found:
        raise NotFound("product")
    return found[0]


@router.post("/stock/{product_id}/restock")
async def restock(product_id: Id, body: Restock, admin: AdminUser, db: Db) -> dict:
    return await repo.add(db, product_id, body.quantity)


@router.post("/reservations", status_code=201, dependencies=[ServiceCaller])
async def reserve(body: Reservation, request: Request, db: Db) -> dict:
    await reservations.expire(db, request.app.state.settings.reservation_ttl_s)
    await reservations.reserve(db, body.order_id, body.lines)
    return {"order_id": body.order_id, "status": "held"}


@router.post("/reservations/expire")
async def expire(body: Expire, admin: AdminUser, request: Request, db: Db) -> dict:
    age = request.app.state.settings.reservation_ttl_s if body.older_than_s is None else body.older_than_s
    return {"released": await reservations.expire(db, age)}


@router.post("/reservations/{order_id}/commit", dependencies=[ServiceCaller])
async def commit(order_id: Id, db: Db) -> dict:
    await reservations.commit(db, order_id)
    return {"order_id": order_id, "status": "committed"}


@router.post("/reservations/{order_id}/release", dependencies=[ServiceCaller])
async def release(order_id: Id, db: Db) -> dict:
    await reservations.release(db, order_id)
    return {"order_id": order_id, "status": "released"}
