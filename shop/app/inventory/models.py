from typing import Annotated

from pydantic import Field, field_validator

from app.common.models import Id, Strict

Quantity = Annotated[int, Field(ge=1, le=100_000)]


class Line(Strict):
    product_id: Id
    quantity: Quantity


class Reservation(Strict):
    order_id: Id
    lines: Annotated[list[Line], Field(min_length=1, max_length=100)]

    @field_validator("lines")
    @classmethod
    def one_line_per_product(cls, lines: list[Line]) -> list[Line]:
        if len({line.product_id for line in lines}) < len(lines):
            raise ValueError("a product may appear only once")
        return lines


class Restock(Strict):
    quantity: Quantity


class Expire(Strict):
    """Without an age, the normal lifetime of a reservation applies."""

    older_than_s: Annotated[int, Field(ge=0)] | None = None
