"""Schemas shared by every endpoint, mostly the error contract."""

from typing import Any

from pydantic import BaseModel, Field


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
