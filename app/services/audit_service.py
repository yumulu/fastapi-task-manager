"""Audit trail use cases.

A log row is staged in the *same* transaction as the change it describes: the
caller adds both objects and commits once. That is deliberate — it makes "the
task was created" and "we recorded the creation" atomic, so the trail can never
claim something that did not happen, nor miss something that did.

``record`` therefore never commits on its own. If it did, a later failure in the
business write would leave an orphan log line describing a change that was
rolled back.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.audit_log import AuditAction, AuditEntityType, AuditLog


def _json_safe(value: Any) -> Any:
    """Make a value survive JSON serialisation inside ``details``.

    ``details`` is a JSON column, so enums (``TaskStatus``) and datetimes
    (``due_date``) must be flattened to primitives before they reach SQLite.
    Recursing keeps nested structures such as ``{"changes": {...}}`` intact.
    """

    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def record(
    session: Session,
    *,
    action: AuditAction,
    entity_type: AuditEntityType,
    entity_id: int,
    actor_user_id: int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage one audit row. The caller owns the commit.

    ``actor_user_id`` is optional because rows may describe system work that has
    no user behind it (a scheduled job, for instance).
    """

    log = AuditLog(
        actor_user_id=actor_user_id,
        action=action.value,
        entity_type=entity_type.value,
        entity_id=entity_id,
        details=_json_safe(details) if details else None,
    )
    session.add(log)
    return log


def list_logs(
    session: Session,
    *,
    page: int = 1,
    size: int = 20,
    action: AuditAction | None = None,
    entity_type: AuditEntityType | None = None,
    entity_id: int | None = None,
    actor_user_id: int | None = None,
) -> tuple[Sequence[AuditLog], int]:
    """Return one page of logs, newest first, plus the total before paging.

    ``selectinload`` fetches the actors in a second query instead of one per row,
    which matters as soon as a page holds more than one log entry.
    """

    filters = []
    if action is not None:
        filters.append(AuditLog.action == action.value)
    if entity_type is not None:
        filters.append(AuditLog.entity_type == entity_type.value)
    if entity_id is not None:
        filters.append(AuditLog.entity_id == entity_id)
    if actor_user_id is not None:
        filters.append(AuditLog.actor_user_id == actor_user_id)

    total = session.scalar(select(func.count(AuditLog.id)).where(*filters)) or 0

    statement = (
        select(AuditLog)
        .where(*filters)
        # The primary key tie-breaks equal timestamps so paging stays stable
        # when several rows are written within the same millisecond.
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .options(selectinload(AuditLog.actor))
        .offset((page - 1) * size)
        .limit(size)
    )
    return session.scalars(statement).all(), total
