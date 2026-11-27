"""User request/response contracts.

``UserRead`` never declares ``password_hash``, so Pydantic cannot serialize it
even if a caller accidentally returns the ORM object.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.user import UserRole


class UserCreate(BaseModel):
    """Registration payload; role is intentionally absent (always ``user``)."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128, repr=False)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    role: UserRole
    created_at: datetime
