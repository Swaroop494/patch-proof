from typing import Annotated

from pydantic import Field

from app.common.models import Id, Strict, Text

MAX_PER_LINE = 50
Quantity = Annotated[int, Field(ge=1, le=MAX_PER_LINE)]


class CartItem(Strict):
    product_id: Id
    quantity: Quantity


class NewQuantity(Strict):
    quantity: Quantity


class Checkout(Strict):
    coupon: Text | None = None


class Pay(Strict):
    card_token: Text
