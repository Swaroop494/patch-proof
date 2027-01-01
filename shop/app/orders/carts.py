from dataclasses import asdict, dataclass

from app.common.db import Database
from app.common.errors import Conflict, NotFound
from app.common.http import ServiceClient
from app.orders.models import MAX_PER_LINE


@dataclass(frozen=True)
class CartLine:
    product_id: int
    name: str
    unit_price_cents: int
    quantity: int


@dataclass(frozen=True)
class Cart:
    lines: list[CartLine]
    unavailable: list[int]
    """Products in the cart that the catalog no longer sells."""

    def shown(self) -> dict:
        return {
            "lines": [asdict(line) for line in self.lines],
            "unavailable": self.unavailable,
            "subtotal_cents": sum(line.unit_price_cents * line.quantity for line in self.lines),
        }


async def load(db: Database, catalog: ServiceClient, user_id: int) -> Cart:
    """The cart with today's names and prices."""
    items = await db.fetch("SELECT product_id, quantity FROM cart_items WHERE user_id = $1 ORDER BY product_id", user_id)
    if not items:
        return Cart([], [])
    products = await _products(catalog, [item["product_id"] for item in items])
    lines = [
        CartLine(item["product_id"], product["name"], product["price_cents"], item["quantity"])
        for item in items
        if (product := products.get(item["product_id"]))
    ]
    return Cart(lines, [item["product_id"] for item in items if item["product_id"] not in products])


async def add(db: Database, catalog: ServiceClient, user_id: int, product_id: int, quantity: int) -> None:
    """On top of what is in the cart already."""
    if not await _products(catalog, [product_id]):
        raise NotFound("product")
    added = await db.fetchval(
        """
        INSERT INTO cart_items AS item (user_id, product_id, quantity) VALUES ($1, $2, $3)
        ON CONFLICT (user_id, product_id) DO UPDATE SET quantity = item.quantity + excluded.quantity
            WHERE item.quantity + excluded.quantity <= $4
        RETURNING quantity
        """,
        user_id,
        product_id,
        quantity,
        MAX_PER_LINE,
    )
    if added is None:
        raise Conflict(f"at most {MAX_PER_LINE} of one product")


async def set_quantity(db: Database, user_id: int, product_id: int, quantity: int) -> None:
    changed = await db.fetchval(
        "UPDATE cart_items SET quantity = $3 WHERE user_id = $1 AND product_id = $2 RETURNING quantity",
        user_id,
        product_id,
        quantity,
    )
    if changed is None:
        raise NotFound("cart item")


async def remove(db: Database, user_id: int, product_ids: list[int]) -> None:
    await db.execute("DELETE FROM cart_items WHERE user_id = $1 AND product_id = ANY($2)", user_id, product_ids)


async def _products(catalog: ServiceClient, product_ids: list[int]) -> dict[int, dict]:
    found: dict[int, dict] = {}
    for start in range(0, len(product_ids), 100):
        ids = ",".join(str(product_id) for product_id in product_ids[start : start + 100])
        found |= {product["id"]: product for product in await catalog.get("/products/batch", {"ids": ids})}
    return found
