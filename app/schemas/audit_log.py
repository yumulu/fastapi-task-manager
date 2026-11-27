"""Audit log response contracts.

``action`` and ``entity_type`` are typed as plain strings rather than enums: the
column stores historical values that must remain readable even if an action is
renamed or removed from the code in a later release. Rejecting an unknown action
at response time would turn an old row into a 500.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class AuditActorRead(BaseModel):
    """The account behind a log entry.

    Only what an administrator needs to answer "who did this". The actor's
    password hash and role are not part of the audit contract.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr


class AuditLogRead(BaseModel):
    """One audit row. Read-only by design — no endpoint edits or deletes these."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str = Field(examples=["TASK_CREATED"])
    entity_type: str = Field(examples=["TASK"])
    entity_id: int = Field(examples=[1])
    details: dict[str, Any] | None = Field(
        default=None, examples=[{"title": "写文档", "status": "todo"}]
    )
    created_at: datetime
    # ``None`` when the acting account has since been removed: the foreign key
    # is ON DELETE SET NULL so history outlives the user it mentions.
    actor: AuditActorRead | None = None
