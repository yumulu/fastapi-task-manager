"""Schemas shared by every endpoint: the error contract and the page envelope."""

import math
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class ValidationErrorDetail(BaseModel):
    """One failed field, with a location string such as ``body.email``."""

    field: str
    message: str


class ErrorResponse(BaseModel):
    """Uniform error body returned for every non-2xx response.

    ``details`` is ``None`` for ordinary errors and a list of
    ``ValidationErrorDetail`` items for 422 responses. Keeping the key present
    in both cases lets clients branch on one shape only.
    """

    code: str = Field(examples=["NOT_FOUND"])
    message: str = Field(examples=["Task not found"])
    details: Any | None = Field(default=None, examples=[None])


class Page(BaseModel, Generic[T]):
    """Envelope for every list endpoint.

    ``pages`` is computed here instead of in the client so that "how many pages
    are there" has exactly one definition (and one rounding rule: an empty
    result is 0 pages, not 1).
    """

    items: list[T]
    total: int = Field(ge=0, examples=[42])
    page: int = Field(ge=1, examples=[1])
    size: int = Field(ge=1, examples=[20])
    pages: int = Field(ge=0, examples=[3])

    @classmethod
    def build(cls, items: Sequence[T], *, total: int, page: int, size: int) -> "Page[T]":
        return cls(
            items=list(items),
            total=total,
            page=page,
            size=size,
            pages=math.ceil(total / size) if total else 0,
        )
