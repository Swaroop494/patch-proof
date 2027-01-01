"""Charging an order, at most once however often and however concurrently it is asked for."""

import asyncpg

from app.common.db import Database
from app.common.errors import ShopError
from app.payments.provider_client import ProviderClient


def charge_key(payment_id: int) -> str:
    return f"payment-{payment_id}"


def payment_id(key: str) -> int | None:
    """The reverse of `charge_key`, or None for a key that is not ours."""
    number = key.removeprefix("payment-")
    return int(number) if number != key and number.isascii() and number.isdigit() else None


async def live_payment(db: Database, order_id: int) -> asyncpg.Record | None:
    """The payment of an order, whether captured or still open. Declined attempts do not count."""
    return await db.fetchrow("SELECT * FROM payments WHERE order_id = $1 AND status <> 'declined'", order_id)


async def charge(
    db: Database, provider: ProviderClient, order_id: int, amount_cents: int, card_token: str
) -> asyncpg.Record:
    payment = await _claim(db, order_id, amount_cents)
    if payment["amount_cents"] != amount_cents:
        raise ShopError(409, "this order has a payment with another amount")
    if payment["status"] == "captured":
        return payment
    # An open payment may have reached the provider already. Its key makes asking again safe.
    accepted = await provider.charge(charge_key(payment["id"]), f"order-{order_id}", amount_cents, card_token)
    await settle(db, payment["id"], accepted)
    if not accepted:
        raise ShopError(402, "the card was declined")
    return await live_payment(db, order_id)


async def settle(db: Database, payment_id: int, captured: bool) -> None:
    await db.execute(
        "UPDATE payments SET status = $2 WHERE id = $1 AND status = 'pending'",
        payment_id,
        "captured" if captured else "declined",
    )


async def _claim(db: Database, order_id: int, amount_cents: int) -> asyncpg.Record:
    """The one live payment of the order, created if there is none."""
    async with db.connection() as connection:
        while True:
            payment = await connection.fetchrow(
                """
                INSERT INTO payments (order_id, amount_cents) VALUES ($1, $2)
                ON CONFLICT (order_id) WHERE status <> 'declined' DO NOTHING RETURNING *
                """,
                order_id,
                amount_cents,
            )
            # Empty again only if the other payment was declined in between. Then the next round inserts.
            payment = payment or await connection.fetchrow(
                "SELECT * FROM payments WHERE order_id = $1 AND status <> 'declined'", order_id
            )
            if payment:
                return payment
