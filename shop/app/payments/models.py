from typing import Annotated, Literal

from pydantic import Field

from app.common.models import Id, Strict, Text

Amount = Annotated[int, Field(ge=1, le=1_000_000_000)]


class Charge(Strict):
    order_id: Id
    amount_cents: Amount
    card_token: Text


class Refund(Strict):
    order_id: Id
    amount_cents: Amount


class Event(Strict):
    """What the provider tells us. `charge_key` is the idempotency key we charged with."""

    id: Text
    type: Literal["charge.succeeded", "charge.disputed"]
    charge_key: Text
    amount_cents: Amount
