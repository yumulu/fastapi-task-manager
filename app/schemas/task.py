"""Task request/response contracts and list-query enums.

The enums live here (not in the route module) because they double as OpenAPI
documentation: FastAPI turns them into ``?status=todo|in_progress|done`` and
renders the allowed values in Swagger, so an invalid value is rejected with 422
before any query reaches the database.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.task import TaskPriority, TaskStatus

TITLE_MAX_LENGTH = 100
DESCRIPTION_MAX_LENGTH = 2000


def clean_title(value: str) -> str:
    """Trim surrounding whitespace and reject strings that are only spaces.

    ``min_length=1`` alone is not enough: ``"   "`` has length 3 and would be
    stored as a task that looks empty in every list view.
    """

    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Title must not be blank")
    return cleaned


def clean_description(value: str | None) -> str | None:
    """Normalise an absent description to ``None``.

    The client may send ``""``, ``"   "`` or ``null``; all three mean "no
    description". Storing one canonical form keeps filters and equality checks
    from having to handle three variants.
    """

    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class TaskCreate(BaseModel):
    """Fields a client may set when creating a task.

    ``owner_id`` is deliberately absent: ownership comes from the access token,
    never from the request body, so a user cannot create a task for someone
    else.
    """

    title: str = Field(min_length=1, max_length=TITLE_MAX_LENGTH, examples=["写完阶段六"])
    description: str | None = Field(
        default=None, max_length=DESCRIPTION_MAX_LENGTH, examples=["包含 CRUD 与软删除"]
    )
    status: TaskStatus = TaskStatus.TODO
    priority: TaskPriority = TaskPriority.MEDIUM
    due_date: datetime | None = Field(default=None, examples=["2026-12-01T09:00:00Z"])

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str) -> str:
        return clean_title(value)

    @field_validator("description")
    @classmethod
    def _normalize_description(cls, value: str | None) -> str | None:
        return clean_description(value)


class TaskUpdate(BaseModel):
    """PATCH payload: every field is optional and absent means "leave as is".

    ``exclude_unset`` is what makes that distinction possible — an explicit
    ``null`` for ``description`` clears the field, while omitting it keeps the
    current value. ``None`` for a NOT NULL column is rejected in the service
    layer with 400, because Pydantic cannot tell "not provided" from "set to
    null" once the field has a default.
    """

    title: str | None = Field(default=None, min_length=1, max_length=TITLE_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str | None) -> str | None:
        return None if value is None else clean_title(value)

    @field_validator("description")
    @classmethod
    def _normalize_description(cls, value: str | None) -> str | None:
        return clean_description(value)

    def changes(self) -> dict[str, Any]:
        """Return only the fields the client actually sent."""

        return self.model_dump(exclude_unset=True)


class TaskRead(BaseModel):
    """Serialised task.

    ``deleted_at`` is part of the contract on purpose: the trashed view returns
    the same shape as the active view, and the client needs a field it can
    branch on instead of guessing from the endpoint it called.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    due_date: datetime | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class TaskView(StrEnum):
    """Which slice of the soft-delete state machine to list."""

    ACTIVE = "active"
    TRASHED = "trashed"
    ALL = "all"


class TaskSortField(StrEnum):
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    DUE_DATE = "due_date"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"
