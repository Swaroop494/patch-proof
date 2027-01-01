"""A stand-in for an external payment provider. It is not part of the shop.

`POST /control` makes it misbehave, `POST /webhooks/deliver` sends its events now instead of on a timer.
"""

import asyncio
import hashlib
import hmac
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.datastructures import State

from app.common.db import Database
from app.common.service import Db, Runtime, create_service

router = APIRouter()


class Control(BaseModel):
    """`times` requests misbehave (all of them without it), then the provider is healthy again.

    error: answers 503. hang: waits `hang_s` first. lost: does the work, then waits `hang_s` with the answer.
    """

    mode: Literal["ok", "error", "hang", "lost"] = "ok"
    times: Annotated[int, Field(ge=1)] | None = None
    hang_s: Annotated[float, Field(ge=0, le=60)] = 30


class NewCharge(BaseModel):
    reference: str
    amount_cents: Annotated[int, Field(gt=0)]
    card_token: str


class NewRefund(BaseModel):
    charge_key: str
    amount_cents: Annotated[int, Field(gt=0)]


class Dispute(BaseModel):
    reference: str
    amount_cents: Annotated[int, Field(gt=0)]


class Delivery(BaseModel):
    newest_first: bool = False
    repeat: Annotated[int, Field(ge=1, le=10)] = 1


def _next_mode(state: State, request: Request, key: str) -> Control:
    state.seen.append({"at": time.time(), "method": request.method, "path": request.url.path, "key": key})
    control = state.control
    if control.mode != "ok" and control.times is not None:
        state.control = control.model_copy(update={"times": control.times - 1}) if control.times > 1 else Control()
    return control


async def _before(control: Control) -> None:
    if control.mode == "error":
        raise HTTPException(503, "try again later")
    if control.mode == "hang":
        await asyncio.sleep(control.hang_s)


async def _after(control: Control) -> None:
    if control.mode == "lost":
        await asyncio.sleep(control.hang_s)


@router.post("/control")
async def set_control(body: Control, request: Request) -> Control:
    request.app.state.control = body
    return body


@router.get("/control")
async def get_control(request: Request) -> dict:
    """The current mode and every payment request that arrived, in order."""
    return {**request.app.state.control.model_dump(), "requests": list(request.app.state.seen)}


@router.post("/charges", status_code=201)
async def charge(body: NewCharge, idempotency_key: Annotated[str, Header()], request: Request, db: Db) -> dict:
    control = _next_mode(request.app.state, request, idempotency_key)
    await _before(control)
    status = "declined" if body.card_token == "tok_declined" else "captured"
    async with db.transaction() as connection:
        new = await connection.fetchval(
            """
            INSERT INTO provider_charges (idempotency_key, reference, amount_cents, status) VALUES ($1, $2, $3, $4)
            ON CONFLICT DO NOTHING RETURNING true
            """,
            idempotency_key,
            body.reference,
            body.amount_cents,
            status,
        )
        if new and status == "captured":
            await _emit(connection, "charge.succeeded", idempotency_key, body.amount_cents)
    await _after(control)
    return await _answer(db, idempotency_key)


@router.get("/charges/{key}")
async def get_charge(key: str, request: Request, db: Db) -> dict:
    await _before(_next_mode(request.app.state, request, key))
    found = await db.fetchrow("SELECT * FROM provider_charges WHERE idempotency_key = $1", key)
    if found is None:
        raise HTTPException(404, "no such charge")
    return dict(found)


@router.post("/refunds", status_code=201)
async def refund(body: NewRefund, idempotency_key: Annotated[str, Header()], request: Request, db: Db) -> dict:
    """Trusts the merchant with the amount: it may exceed the charge, as goodwill payments do."""
    control = _next_mode(request.app.state, request, idempotency_key)
    await _before(control)
    async with db.transaction() as connection:
        if not await connection.fetchval("SELECT true FROM provider_charges WHERE idempotency_key = $1", body.charge_key):
            raise HTTPException(404, "no such charge")
        new = await connection.fetchval(
            """
            INSERT INTO provider_refunds (idempotency_key, charge_key, amount_cents) VALUES ($1, $2, $3)
            ON CONFLICT DO NOTHING RETURNING true
            """,
            idempotency_key,
            body.charge_key,
            body.amount_cents,
        )
        if new:
            await connection.execute(
                "UPDATE provider_charges SET refunded_cents = refunded_cents + $2 WHERE idempotency_key = $1",
                body.charge_key,
                body.amount_cents,
            )
    await _after(control)
    return {"status": "refunded", "amount_cents": body.amount_cents}


@router.post("/disputes", status_code=201)
async def dispute(body: Dispute, db: Db) -> dict:
    """The customer's bank takes money back."""
    async with db.transaction() as connection:
        key = await connection.fetchval(
            """
            UPDATE provider_charges SET refunded_cents = refunded_cents + $2
            WHERE reference = $1 AND status = 'captured' RETURNING idempotency_key
            """,
            body.reference,
            body.amount_cents,
        )
        if key is None:
            raise HTTPException(404, "no such charge")
        await _emit(connection, "charge.disputed", key, body.amount_cents)
    return {"charge_key": key}


@router.post("/webhooks/deliver")
async def deliver(body: Delivery, request: Request) -> list[dict]:
    """Send every event the shop has not accepted yet, each `repeat` times."""
    return await _deliver(request.app.state, body)


async def _emit(connection, kind: str, charge_key: str, amount_cents: int) -> None:
    await connection.execute(
        "INSERT INTO provider_events (type, charge_key, amount_cents) VALUES ($1, $2, $3)",
        kind,
        charge_key,
        amount_cents,
    )


async def _answer(db: Database, key: str) -> dict:
    row = await db.fetchrow("SELECT * FROM provider_charges WHERE idempotency_key = $1", key)
    if row["status"] == "declined":
        raise HTTPException(402, "card declined")
    return dict(row)


async def _deliver(state: State, delivery: Delivery) -> list[dict]:
    order = "DESC" if delivery.newest_first else "ASC"
    events = await state.db.fetch(f"SELECT * FROM provider_events WHERE NOT delivered ORDER BY id {order}")
    results = []
    for event in events:
        payload = {key: event[key] for key in ("type", "charge_key", "amount_cents")} | {"id": f"evt-{event['id']}"}
        statuses = [await _post(state, payload) for _ in range(delivery.repeat)]
        if any(status is not None and status < 300 for status in statuses):
            await state.db.execute("UPDATE provider_events SET delivered = true WHERE id = $1", event["id"])
        results.append({"event_id": payload["id"], "type": event["type"], "statuses": statuses})
    return results


def _signature(body: bytes, secret: str) -> str:
    sent = int(time.time())
    return f"t={sent},v1={hmac.new(secret.encode(), f'{sent}.'.encode() + body, hashlib.sha256).hexdigest()}"


async def _post(state: State, payload: dict) -> int | None:
    request = state.webhooks.build_request("POST", "/webhooks/provider", json=payload)
    request.headers["X-Signature"] = _signature(request.content, state.settings.webhook_secret)
    try:
        return (await state.webhooks.send(request)).status_code
    except httpx.TransportError:
        return None


async def _deliver_regularly(state: State, interval_s: float) -> None:
    while True:
        await asyncio.sleep(interval_s)
        with suppress(Exception):
            await _deliver(state, Delivery())


async def lifespan(state: State) -> AsyncIterator[None]:
    state.control, state.seen = Control(), deque(maxlen=10_000)
    state.webhooks = httpx.AsyncClient(base_url=state.settings.payments_url, timeout=5, transport=state.transport)
    timer = None
    if state.settings.webhook_interval_s:
        timer = asyncio.create_task(_deliver_regularly(state, state.settings.webhook_interval_s))
    yield
    if timer:
        timer.cancel()
    await state.webhooks.aclose()


async def gauges(state: State) -> dict[str, float]:
    return {"provider_requests": len(state.seen)}


def create_app(runtime: Runtime | None = None) -> FastAPI:
    return create_service("provider", router, gauges, runtime, lifespan)
