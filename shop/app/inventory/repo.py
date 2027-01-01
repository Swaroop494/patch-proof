from app.common.db import Database

COLUMNS = "product_id, stock, reserved, stock - reserved AS available"


async def levels(db: Database, product_ids: list[int]) -> list[dict]:
    rows = await db.fetch(f"SELECT {COLUMNS} FROM stock WHERE product_id = ANY($1) ORDER BY product_id", product_ids)
    return [dict(row) for row in rows]


async def low(db: Database) -> list[dict]:
    """Products to order again: what can still be sold is at or below the threshold."""
    rows = await db.fetch(
        f"SELECT {COLUMNS}, low_stock_threshold FROM stock WHERE stock - reserved <= low_stock_threshold"
        " ORDER BY stock - reserved, product_id"
    )
    return [dict(row) for row in rows]


async def add(db: Database, product_id: int, quantity: int) -> dict:
    """Also how a product gets its first stock."""
    row = await db.fetchrow(
        f"""
        INSERT INTO stock (product_id, stock) VALUES ($1, $2)
        ON CONFLICT (product_id) DO UPDATE SET stock = stock.stock + excluded.stock
        RETURNING {COLUMNS}
        """,
        product_id,
        quantity,
    )
    return dict(row)
