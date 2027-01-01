from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.common.models import Strict, Text

Price = Annotated[int, Field(ge=0, le=10_000_000)]
Sort = Literal["name", "price_asc", "price_desc", "newest"]


class NewProduct(Strict):
    sku: Text
    barcode: Text
    name: Text
    category: Text
    price_cents: Price


class ProductChange(Strict):
    name: Text | None = None
    price_cents: Price | None = None
    active: bool | None = None


class Import(Strict):
    products: Annotated[list[NewProduct], Field(min_length=1, max_length=5000)]


class Scan(Strict):
    codes: Annotated[list[Text], Field(min_length=1, max_length=100)]


class Search(BaseModel):
    """The query string of a product listing."""

    model_config = ConfigDict(extra="ignore")

    q: Annotated[str, Field(max_length=100, pattern=r"^[^\x00]*$")] = ""
    category: Text | None = None
    min_price: Price | None = None
    max_price: Price | None = None
    sort: Sort = "name"
    page: Annotated[int, Field(ge=1, le=10_000)] = 1
    size: Annotated[int, Field(ge=1, le=100)] = 20
