"""The life of a reservation: held -> committed (sold) -> returned, or held -> released.

Every step moves the reservation and the stock together, and claims the reservation first, so that
repeating a step or running it twice at once changes the stock only once. Rows are always taken in
product order, which keeps two orders with the same products from blocking each other.
"""

import asyncpg

from app.common.db import Database
from app.common.errors import Conflict
from app.inventory.models import Line


async def reserve(db: Database, order_id: int, lines: list[Line]) -> None:
    """All lines or none."""
    async with db.transaction() as connection:
        for line in sorted(lines, key=lambda line: line.product_id):
            reserved = await connection.fetchval(
                """
                UPDATE stock SET reserved = reserved + $2
                WHERE product_id = $1 AND stock - reserved >= $2
                RETURNING product_id
                """,
                line.product_id,
                line.quantity,
            )
            if reserved is None:
                raise Conflict(f"product {line.product_id} is out of stock")
            try:
                await connection.execute(
                    "INSERT INTO reservations (order_id, product_id, quantity) VALUES ($1, $2, $3)",
                    order_id,
                    line.product_id,
                    line.quantity,
                )
            except asyncpg.UniqueViolationError:
                raise Conflict(f"order {order_id} has a reservation already") from None


async def commit(db: Database, order_id: int) -> None:
    """The goods are sold: they leave the stock."""
    async with db.transaction() as connection:
        lines = await connection.fetch(
            """
            UPDATE reservations SET status = 'committed' WHERE order_id = $1 AND status = 'held'
            RETURNING product_id, quantity
            """,
            order_id,
        )
        if not lines:
            sold = await connection.fetchval(
                "SELECT EXISTS (SELECT FROM reservations WHERE order_id = $1 AND status = 'committed')", order_id
            )
            if not sold:
                raise Conflict(f"order {order_id} has no open reservation")
        for line in sorted(lines, key=lambda line: line["product_id"]):
            await connection.execute(
                "UPDATE stock SET stock = stock - $2, reserved = reserved - $2 WHERE product_id = $1",
                line["product_id"],
                line["quantity"],
            )


async def release(db: Database, order_id: int) -> None:
    """The order will not happen: free what it held, take back what it had bought."""
    async with db.transaction() as connection:
        held = await connection.fetch(
            """
            UPDATE reservations SET status = 'released' WHERE order_id = $1 AND status = 'held'
            RETURNING product_id, quantity
            """,
            order_id,
        )
        sold = await connection.fetch(
            """
            UPDATE reservations SET status = 'returned' WHERE order_id = $1 AND status = 'committed'
            RETURNING product_id, quantity
            """,
            order_id,
        )
        await _free(connection, held)
        for line in sorted(sold, key=lambda line: line["product_id"]):
            await connection.execute(
                "UPDATE stock SET stock = stock + $2 WHERE product_id = $1", line["product_id"], line["quantity"]
            )


async def expire(db: Database, older_than_s: int) -> int:
    """Free what abandoned orders still hold. Returns the number of lines."""
    async with db.transaction() as connection:
        lines = await connection.fetch(
            """
            UPDATE reservations SET status = 'released'
            WHERE status = 'held' AND created_at <= now() - make_interval(secs => $1)
            RETURNING product_id, quantity
            """,
            older_than_s,
        )
        await _free(connection, lines)
    return len(lines)


async def _free(connection: asyncpg.Connection, lines: list[asyncpg.Record]) -> None:
    for line in sorted(lines, key=lambda line: line["product_id"]):
        await connection.execute(
            "UPDATE stock SET reserved = reserved - $2 WHERE product_id = $1", line["product_id"], line["quantity"]
        )
