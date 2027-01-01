from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# What fits a Postgres bigint, and no NUL, which Postgres text cannot hold.
Id = Annotated[int, Field(ge=1, le=2**63 - 1)]
Text = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


class Strict(BaseModel):
    """A request body. Unknown fields are refused instead of ignored."""

    model_config = ConfigDict(extra="forbid")
