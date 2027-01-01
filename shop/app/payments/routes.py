from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import ValidationError

from app.common.auth import AdminUser, ServiceCaller
from app.common.errors import NotFound, ShopError
from app.common.models import Id, Text
from app.common.service import Db
from app.payments import charges, refunds, webhooks
from app.payments.models import Charge, Event, Refund
from app.payments.provider_client import ProviderClient
from app.payments.signatures import valid

router = APIRouter()


def _provider(request: Request) -> ProviderClient:
    return request.app.state.provider


Provider = Annotated[ProviderClient, Depends(_provider)]


@router.post("/payments", dependencies=[ServiceCaller])
async def charge(body: Charge, db: Db, provider: Provider) -> dict:
    payment = await charges.charge(db, provider, body.order_id, body.amount_cents, body.card_token)
    return _shown(payment)


@router.get("/payments/{order_id}")
async def get_payment(order_id: Id, admin: AdminUser, db: Db) -> dict:
    payment = await charges.live_payment(db, order_id)
    if payment is None:
        raise NotFound("payment")
    return _shown(payment)


@router.post("/payments/{order_id}/undo", dependencies=[ServiceCaller])
async def undo(order_id: Id, db: Db, provider: Provider) -> dict:
    return await refunds.refund_everything(db, provider, order_id)


@router.post("/refunds", status_code=201)
async def refund(
    body: Refund, idempotency_key: Annotated[Text, Header()], admin: AdminUser, db: Db, provider: Provider
) -> dict:
    return await refunds.refund(db, provider, body.order_id, body.amount_cents, f"admin:{idempotency_key}")


@router.post("/webhooks/provider")
async def provider_event(request: Request, db: Db) -> dict:
    body = await request.body()
    if not valid(request.headers.get("X-Signature", ""), body, request.app.state.settings.webhook_secret):
        raise ShopError(401, "the signature is not valid")
    try:
        event = Event.model_validate_json(body)
    except ValidationError:
        raise ShopError(422, "the event is not understood") from None
    return {"result": await webhooks.receive(db, event)}


def _shown(payment) -> dict:
    return {key: payment[key] for key in ("order_id", "amount_cents", "status", "refunded_cents")}
