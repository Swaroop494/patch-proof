import asyncpg

from app.common.db import Database
from app.common.errors import Conflict, NotFound, ShopError
from app.payments import charges
from app.payments.provider_client import ProviderClient

CANCEL_KEY = "cancel"


async def refund(db: Database, provider: ProviderClient, order_id: int, amount_cents: int, key: str) -> dict:
    """Give back part of a payment. Repeating a key repeats the answer, not the refund."""
    async with db.transaction() as connection:
        # The lock makes refunds of one payment wait for each other, so that together they stay within it.
        payment = await connection.fetchrow(
            "SELECT * FROM payments WHERE order_id = $1 AND status = 'captured' FOR UPDATE", order_id
        )
        if payment is None:
            raise NotFound("payment")
        claimed = await connection.fetchrow(
            "SELECT * FROM refunds WHERE payment_id = $1 AND idempotency_key = $2", payment["id"], key
        )
        if claimed is None:
            if amount_cents > await _refundable(connection, payment):
                raise ShopError(422, "the refund is larger than what is left of the payment")
            claimed = await _claim(connection, payment["id"], amount_cents, key)
        elif claimed["amount_cents"] != amount_cents:
            raise Conflict("this idempotency key was used for another amount")
    await _send(db, provider, claimed)
    return {"order_id": order_id, "refunded_cents": claimed["amount_cents"]}


async def refund_everything(db: Database, provider: ProviderClient, order_id: int) -> dict:
    """Undo the payment of an order that will not happen. Fine to call when nothing was charged."""
    payment = await charges.live_payment(db, order_id)
    if payment and payment["status"] == "pending":
        # We never learned how this charge ended, and only the provider knows.
        accepted = await provider.find_charge(charges.charge_key(payment["id"]))
        if accepted is not None:
            await charges.settle(db, payment["id"], accepted)

    async with db.transaction() as connection:
        payment = await connection.fetchrow(
            "SELECT * FROM payments WHERE order_id = $1 AND status = 'captured' FOR UPDATE", order_id
        )
        if payment is None:
            return {"order_id": order_id, "refunded_cents": 0}
        remaining = await _refundable(connection, payment)
        if remaining > 0:
            await _claim(connection, payment["id"], remaining, CANCEL_KEY)
        unfinished = await connection.fetch(
            "SELECT * FROM refunds WHERE payment_id = $1 AND status = 'pending' ORDER BY id", payment["id"]
        )
    for claimed in unfinished:
        await _send(db, provider, claimed)
    return {"order_id": order_id, "refunded_cents": payment["amount_cents"]}


async def _refundable(connection: asyncpg.Connection, payment: asyncpg.Record) -> int:
    """What is left of a payment after finished refunds and those on their way."""
    on_the_way = await connection.fetchval(
        "SELECT coalesce(sum(amount_cents), 0)::bigint FROM refunds WHERE payment_id = $1 AND status = 'pending'",
        payment["id"],
    )
    return payment["amount_cents"] - payment["refunded_cents"] - on_the_way


async def _claim(connection: asyncpg.Connection, payment_id: int, amount_cents: int, key: str) -> asyncpg.Record:
    return await connection.fetchrow(
        "INSERT INTO refunds (payment_id, idempotency_key, amount_cents) VALUES ($1, $2, $3) RETURNING *",
        payment_id,
        key,
        amount_cents,
    )


async def _send(db: Database, provider: ProviderClient, claimed: asyncpg.Record) -> None:
    """Carry out a claimed refund. If the provider fails it stays pending, and a later call sends it again."""
    if claimed["status"] == "succeeded":
        return
    accepted = await provider.refund(
        f"refund-{claimed['id']}", charges.charge_key(claimed["payment_id"]), claimed["amount_cents"]
    )
    if not accepted:
        raise ShopError(502, "the payment provider refused the refund")
    async with db.transaction() as connection:
        finished = await connection.fetchval(
            "UPDATE refunds SET status = 'succeeded' WHERE id = $1 AND status = 'pending' RETURNING id", claimed["id"]
        )
        if finished:
            await connection.execute(
                "UPDATE payments SET refunded_cents = refunded_cents + $2 WHERE id = $1",
                claimed["payment_id"],
                claimed["amount_cents"],
            )
