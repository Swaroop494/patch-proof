from app.catalog.models import NewProduct, ProductChange, Search
from app.common.db import Database

COLUMNS = "id, sku, barcode, name, category, price_cents, active"
# The id makes every order total, so that pages neither repeat nor skip products that tie.
ORDER_BY = {
    "name": "name, id",
    "price_asc": "price_cents, id",
    "price_desc": "price_cents DESC, id",
    "newest": "id DESC",
}


def _contains(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def search(db: Database, query: Search) -> tuple[list[dict], int]:
    """One page of active products, and how many match in total."""
    conditions = ["active"]
    args: list = []

    def where(condition: str, value) -> None:
        args.append(value)
        conditions.append(condition.format(f"${len(args)}"))

    if query.q:
        where("name ILIKE {}", _contains(query.q))
    if query.category:
        where("category = {}", query.category)
    if query.min_price is not None:
        where("price_cents >= {}", query.min_price)
    if query.max_price is not None:
        where("price_cents <= {}", query.max_price)
    matching = " AND ".join(conditions)

    async with db.connection() as connection:
        total = await connection.fetchval(f"SELECT count(*) FROM products WHERE {matching}", *args)
        rows = await connection.fetch(
            f"SELECT {COLUMNS} FROM products WHERE {matching} ORDER BY {ORDER_BY[query.sort]}"
            f" LIMIT ${len(args) + 1} OFFSET ${len(args) + 2}",
            *args,
            query.size,
            (query.page - 1) * query.size,
        )
    return [dict(row) for row in rows], total


async def suggest(db: Database, prefix: str) -> list[dict]:
    rows = await db.fetch(
        "SELECT id, name, category FROM products WHERE active AND name ILIKE $1 ORDER BY name, id LIMIT 8",
        _contains(prefix)[1:],
    )
    return [dict(row) for row in rows]


async def by_ids(db: Database, ids: list[int]) -> list[dict]:
    rows = await db.fetch(f"SELECT {COLUMNS} FROM products WHERE active AND id = ANY($1) ORDER BY id", ids)
    return [dict(row) for row in rows]


async def by_codes(db: Database, codes: list[str]) -> list[dict]:
    """Products whose SKU or barcode was scanned, in the order of the scans."""
    rows = await db.fetch(
        """
        SELECT scan.code, p.id, p.sku, p.barcode, p.name, p.category, p.price_cents, p.active
        FROM unnest($1::text[]) WITH ORDINALITY AS scan (code, position)
        JOIN products p ON p.sku = scan.code OR p.barcode = scan.code
        ORDER BY scan.position, p.id
        """,
        codes,
    )
    return [dict(row) for row in rows]


async def upsert(db: Database, products: list[NewProduct]) -> list[dict]:
    rows = await db.fetch(
        f"""
        INSERT INTO products (sku, barcode, name, category, price_cents)
        SELECT * FROM unnest($1::text[], $2::text[], $3::text[], $4::text[], $5::bigint[])
        ON CONFLICT (sku) DO UPDATE SET barcode = excluded.barcode, name = excluded.name,
            category = excluded.category, price_cents = excluded.price_cents
        RETURNING {COLUMNS}
        """,
        [product.sku for product in products],
        [product.barcode for product in products],
        [product.name for product in products],
        [product.category for product in products],
        [product.price_cents for product in products],
    )
    return [dict(row) for row in rows]


async def insert(db: Database, product: NewProduct) -> dict | None:
    """None when the SKU is taken."""
    row = await db.fetchrow(
        f"""
        INSERT INTO products (sku, barcode, name, category, price_cents) VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (sku) DO NOTHING RETURNING {COLUMNS}
        """,
        product.sku,
        product.barcode,
        product.name,
        product.category,
        product.price_cents,
    )
    return dict(row) if row else None


async def update(db: Database, product_id: int, change: ProductChange) -> dict | None:
    row = await db.fetchrow(
        f"""
        UPDATE products SET name = coalesce($2, name), price_cents = coalesce($3, price_cents),
            active = coalesce($4, active)
        WHERE id = $1 RETURNING {COLUMNS}
        """,
        product_id,
        change.name,
        change.price_cents,
        change.active,
    )
    return dict(row) if row else None
