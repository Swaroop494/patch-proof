import logging

import asyncpg

from app.common.db import Database
from app.common.errors import Conflict
from app.payments.charges import payment_id
from app.payments.models import Event

log = logging.getLogger("shop.payments.webhooks")


async def receive(db: Database, event: Event) -> str:
    """Apply an event once. The provider sends it again until we answer with success.

    Remembering the event and acting on it is one transaction: a failure forgets the event as well,
    and the next delivery gets its chance.
    """
    async with db.transaction() as connection:
        new = await connection.fetchval(
            "INSERT INTO webhook_events (event_id, type) VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING event_id",
            event.id,
            event.type,
        )
        if new is None:
            return "duplicate"
        await _apply(connection, event)
    log.info("webhook_applied", extra={"event_id": event.id, "type": event.type})
    return "applied"


async def _apply(connection: asyncpg.Connection, event: Event) -> None:
    payment = payment_id(event.charge_key)
    if event.type == "charge.succeeded":
        await connection.execute(
            "UPDATE payments SET status = 'captured' WHERE id = $1 AND status = 'pending'", payment
        )
        return
    # A dispute: the bank took money back. It can overtake the news of the charge itself.
    updated = await connection.fetchval(
        """
        UPDATE payments SET refunded_cents = least(refunded_cents + $2, amount_cents)
        WHERE id = $1 AND status = 'captured' RETURNING id
        """,
        payment,
        event.amount_cents,
    )
    if updated is None:
        raise Conflict("the charge of this dispute is not known yet")
