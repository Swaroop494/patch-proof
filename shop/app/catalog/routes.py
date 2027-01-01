from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.catalog import repo, views
from app.catalog.models import Import, NewProduct, ProductChange, Scan, Search
from app.common.auth import AdminUser
from app.common.errors import Conflict, NotFound, ShopError
from app.common.models import Id, Text
from app.common.service import Cache, Db

router = APIRouter()


@router.get("/products")
async def list_products(query: Annotated[Search, Query()], db: Db, cache: Cache) -> dict:
    return await views.listing(db, cache, query)


@router.get("/products/suggest")
async def suggest(request: Request, q: Text, db: Db) -> list[dict]:
    return await views.suggestions(db, request.app.state.suggestions, q)


@router.get("/products/batch")
async def batch(ids: Annotated[str, Query(pattern=r"^\d{1,18}(,\d{1,18}){0,99}$")], db: Db) -> list[dict]:
    """Current data, never cached: orders are priced from this."""
    return await repo.by_ids(db, [int(product_id) for product_id in ids.split(",")])


@router.get("/products/{product_id}")
async def get_product(product_id: Id, db: Db, cache: Cache) -> dict:
    product = await views.product(db, cache, product_id)
    if product is None:
        raise NotFound("product")
    return product


@router.post("/products/scan")
async def scan(body: Scan, db: Db) -> list[dict]:
    return await repo.by_codes(db, body.codes)


@router.post("/products", status_code=201)
async def create_product(body: NewProduct, admin: AdminUser, db: Db, cache: Cache) -> dict:
    product = await repo.insert(db, body)
    if product is None:
        raise Conflict("this SKU exists already")
    await views.changed(cache, [product["id"]])
    return product


@router.post("/products/import")
async def import_products(body: Import, admin: AdminUser, db: Db, cache: Cache) -> dict:
    if len({product.sku for product in body.products}) < len(body.products):
        raise ShopError(422, "the same SKU appears twice")
    products = await repo.upsert(db, body.products)
    await views.changed(cache, [product["id"] for product in products])
    return {"imported": len(products)}


@router.patch("/products/{product_id}")
async def change_product(product_id: Id, body: ProductChange, admin: AdminUser, db: Db, cache: Cache) -> dict:
    product = await repo.update(db, product_id, body)
    if product is None:
        raise NotFound("product")
    await views.changed(cache, [product_id])
    return product
