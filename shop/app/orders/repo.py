import asyncpg

from app.common.db import Database
from app.common.errors import Conflict
from app.orders.carts import CartLine
from app.orders.pricing import Coupon, Totals

# Every status an order can move to, and the ones it can come from. Nothing else changes a status.
SOURCES = {
    "paid": ("pending",),
    "shipped": ("paid",),
    "delivered": ("shipped",),
    # Cancelling may be interrupted half way, so it can be started again.
    "cancelling": ("pending", "paid", "cancelling"),
    "cancelled": ("cancelling",),
    "failed": ("pending",),
}


async def coupon(db: Database, code: str) -> Coupon | None:
    row = await db.fetchrow("SELECT code, percent_off, amount_off_cents FROM coupons WHERE code = $1", code)
    return Coupon(**row) if row else None


async def create(
    db: Database, user_id: int, key: str, lines: list[CartLine], coupon: Coupon | None, totals: Totals
) -> int | None:
    """The new order's id, or None when this user used the idempotency key before."""
    async with db.transaction() as connection:
        order_id = await connection.fetchval(
            """
            INSERT INTO orders (user_id, idempotency_key, coupon_code, subtotal_cents, discount_cents, tax_cents,
                total_cents)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (user_id, idempotency_key) DO NOTHING RETURNING id
            """,
            user_id,
            key,
            coupon.code if coupon else None,
            totals.subtotal_cents,
            totals.discount_cents,
            totals.tax_cents,
            totals.total_cents,
        )
        if order_id is None:
            return None
        if coupon:
            used = await connection.fetchval(
                "UPDATE coupons SET uses = uses + 1 WHERE code = $1 AND uses < max_uses RETURNING uses", coupon.code
            )
            if used is None:
                raise Conflict("this coupon is used up")
        await connection.execute(
            """
            INSERT INTO order_lines (order_id, product_id, name, unit_price_cents, quantity)
            SELECT $1, * FROM unnest($2::bigint[], $3::text[], $4::bigint[], $5::integer[])
            """,
            order_id,
            [line.product_id for line in lines],
            [line.name for line in lines],
            [line.unit_price_cents for line in lines],
            [line.quantity for line in lines],
        )
    return order_id


async def by_id(db: Database, order_id: int) -> dict | None:
    row = await db.fetchrow("SELECT * FROM orders WHERE id = $1", order_id)
    return (await _with_lines(db, [row]))[0] if row else None


async def by_key(db: Database, user_id: int, key: str) -> dict | None:
    row = await db.fetchrow("SELECT * FROM orders WHERE user_id = $1 AND idempotency_key = $2", user_id, key)
    return (await _with_lines(db, [row]))[0] if row else None


async def history(db: Database, user_id: int, limit: int, before: int | None) -> tuple[list[dict], int | None]:
    """A page of the user's orders, newest first, and the `before` of the next page if there is one."""
    rows = await db.fetch(
        "SELECT * FROM orders WHERE user_id = $1 AND ($2::bigint IS NULL OR id < $2) ORDER BY id DESC LIMIT $3",
        user_id,
        before,
        limit + 1,
    )
    page = rows[:limit]
    return await _with_lines(db, page), page[-1]["id"] if len(rows) > limit else None


async def spending(db: Database, user_id: int) -> dict:
    row = await db.fetchrow(
        """
        SELECT count(*) AS orders, coalesce(sum(total_cents), 0)::bigint AS spent_cents
        FROM orders WHERE user_id = $1 AND status IN ('paid', 'shipped', 'delivered')
        """,
        user_id,
    )
    return dict(row)


async def move(db: Database, order_id: int, status: str) -> bool:
    """Whether the order changed. It does not when its present status forbids the move."""
    async with db.connection() as connection:
        return await _move(connection, order_id, status) is not None


async def close(db: Database, order_id: int, status: str) -> None:
    """End an order that will not happen, and give its coupon back."""
    async with db.transaction() as connection:
        order = await _move(connection, order_id, status)
        if order and order["coupon_code"]:
            await connection.execute("UPDATE coupons SET uses = uses - 1 WHERE code = $1", order["coupon_code"])


async def _move(connection: asyncpg.Connection, order_id: int, status: str) -> asyncpg.Record | None:
    return await connection.fetchrow(
        """
        UPDATE orders SET status = $2, shipped_at = CASE WHEN $2 = 'shipped' THEN now() ELSE shipped_at END
        WHERE id = $1 AND status = ANY($3) RETURNING *
        """,
        order_id,
        status,
        SOURCES[status],
    )


async def _with_lines(db: Database, orders: list[asyncpg.Record]) -> list[dict]:
    rows = await db.fetch(
        """
        SELECT order_id, product_id, name, unit_price_cents, quantity FROM order_lines
        WHERE order_id = ANY($1) ORDER BY order_id, product_id
        """,
        [order["id"] for order in orders],
    )
    lines: dict[int, list[dict]] = {order["id"]: [] for order in orders}
    for row in rows:
        line = dict(row)
        lines[line.pop("order_id")].append(line)
    return [dict(order) | {"lines": lines[order["id"]]} for order in orders]
