from typing import Literal

from pydantic import BaseModel


class Token(BaseModel):
    """OAuth2-style token response understood by Swagger's Authorize button."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
