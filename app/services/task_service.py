"""Task use cases: creation, visibility, queries, updates and soft delete.

Two rules are enforced here rather than in the routes, because they must hold
for every caller (HTTP today, CLI or worker tomorrow):

1. **Visibility** — a task is visible only to its owner and to admins; anything
   else raises ``NotFoundError`` (404), never 403, so IDs cannot be probed.
2. **Soft-delete state machine** — ``deleted_at`` is the single source of truth.
   Deleted tasks are hidden from the default view, cannot be edited, and can be
   restored; deleting twice is a no-op instead of an error.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError
from app.models.audit_log import AuditAction, AuditEntityType
from app.models.common import utc_now
from app.models.task import Task, TaskPriority, TaskStatus
from app.models.user import User, UserRole
from app.schemas.task import SortOrder, TaskCreate, TaskSortField, TaskView
from app.services import audit_service

# Columns offered as ``?sort=`` values. Whitelisting through a dict means the
# query parameter can never reach ``order_by`` as raw SQL.
SORT_COLUMNS = {
    TaskSortField.CREATED_AT: Task.created_at,
    TaskSortField.UPDATED_AT: Task.updated_at,
    TaskSortField.DUE_DATE: Task.due_date,
}

# NOT NULL columns cannot be cleared, so an explicit ``null`` in a PATCH body is
# a client bug worth a 400 rather than an IntegrityError (500) from SQLite.
NOT_NULLABLE_ON_UPDATE = ("title", "status", "priority")


def _escape_like(term: str) -> str:
    """Escape LIKE wildcards so a keyword search matches text literally.

    Without this, ``keyword=%`` would match every task and ``a_c`` would match
    ``abc`` — the parameter is not an injection risk, but it is a behaviour bug.
    """

    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_admin(user: User) -> bool:
    return user.role == UserRole.ADMIN


def can_access(user: User, task: Task) -> bool:
    """Owners and admins may touch a task; everyone else must not see it."""

    return _is_admin(user) or task.owner_id == user.id


def get_task_for_user(session: Session, task_id: int, user: User) -> Task:
    """Load a task by ID, hiding foreign tasks behind a 404.

    Soft-deleted tasks are still returned: the caller decides what to do
    (detail view returns them, writes refuse them), and the ``deleted_at`` field
    tells the client which state it got.
    """

    task = session.get(Task, task_id)
    if task is None or not can_access(user, task):
        raise NotFoundError("Task not found")
    return task


def create_task(session: Session, owner: User, payload: TaskCreate) -> Task:
    """Create a task and its audit row in a single transaction."""

    task = Task(owner_id=owner.id, **payload.model_dump())
    session.add(task)
    # Flush first: the primary key is assigned here and the audit row needs it.
    # The commit stays at the end so both rows land together or not at all.
    session.flush()
    audit_service.record(
        session,
        action=AuditAction.TASK_CREATED,
        entity_type=AuditEntityType.TASK,
        entity_id=task.id,
        actor_user_id=owner.id,
        details={
            "title": task.title,
            "status": task.status,
            "priority": task.priority,
        },
    )
    session.commit()
    session.refresh(task)
    return task


def _build_filters(
    user: User,
    *,
    status: TaskStatus | None,
    priority: TaskPriority | None,
    keyword: str | None,
    view: TaskView,
) -> list[ColumnElement[bool]]:
    """Translate query parameters into an AND-ed filter list.

    Scoping to ``owner_id`` for non-admins happens here, so no route can forget
    it and leak another user's rows.
    """

    filters: list[ColumnElement[bool]] = []

    if not _is_admin(user):
        filters.append(Task.owner_id == user.id)

    if view is TaskView.ACTIVE:
        filters.append(Task.deleted_at.is_(None))
    elif view is TaskView.TRASHED:
        filters.append(Task.deleted_at.is_not(None))
    # TaskView.ALL adds no condition on purpose.

    if status is not None:
        filters.append(Task.status == status)
    if priority is not None:
        filters.append(Task.priority == priority)
    if keyword:
        filters.append(
            Task.title.ilike(f"%{_escape_like(keyword.strip())}%", escape="\\")
        )

    return filters


def list_tasks(
    session: Session,
    user: User,
    *,
    page: int = 1,
    size: int = 20,
    status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
    keyword: str | None = None,
    view: TaskView = TaskView.ACTIVE,
    sort: TaskSortField = TaskSortField.CREATED_AT,
    order: SortOrder = SortOrder.DESC,
) -> tuple[Sequence[Task], int]:
    """Return one page of visible tasks plus the total count before paging.

    The count runs as a separate ``SELECT count(*)`` over the same filters
    instead of ``len(results)``, because the page only ever holds ``size`` rows.
    """

    filters = _build_filters(
        user, status=status, priority=priority, keyword=keyword, view=view
    )
    column = SORT_COLUMNS[sort]
    ascending = order is SortOrder.ASC

    query = select(Task).where(*filters)
    if sort is TaskSortField.DUE_DATE:
        # NULL due dates sort last in both directions: "no deadline" is not
        # "due earliest", which is what SQLite would do with a plain ORDER BY.
        query = query.order_by(
            column.is_(None), column.asc() if ascending else column.desc()
        )
    else:
        query = query.order_by(column.asc() if ascending else column.desc())

    # Tie-break on the primary key so equal timestamps (very likely in tests and
    # on SQLite, which stores microseconds but can insert within the same
    # millisecond) still produce a stable page order.
    query = query.order_by(Task.id.asc() if ascending else Task.id.desc())

    total = session.scalar(select(func.count(Task.id)).where(*filters)) or 0
    items = session.scalars(query.offset((page - 1) * size).limit(size)).all()
    return items, total


def update_task(
    session: Session, task: Task, changes: dict[str, Any], actor: User
) -> Task:
    """Apply a partial update and log what actually changed."""

    if task.deleted_at is not None:
        raise ConflictError(
            "Task is deleted; restore it before updating",
            details={"reason": "task_deleted"},
        )

    if not changes:
        raise BadRequestError("No fields to update")

    nullified = [
        field
        for field in NOT_NULLABLE_ON_UPDATE
        if field in changes and changes[field] is None
    ]
    if nullified:
        raise BadRequestError(
            f"{nullified[0]} cannot be null", details={"fields": nullified}
        )

    # Record before/after only for fields whose value really moves. A PATCH that
    # resends the current value is a no-op and should not clutter the trail.
    diff: dict[str, dict[str, Any]] = {}
    for field, value in changes.items():
        previous = getattr(task, field)
        if previous != value:
            diff[field] = {"from": previous, "to": value}
        setattr(task, field, value)

    if diff:
        audit_service.record(
            session,
            action=AuditAction.TASK_UPDATED,
            entity_type=AuditEntityType.TASK,
            entity_id=task.id,
            actor_user_id=actor.id,
            details={"changes": diff},
        )

    session.commit()
    session.refresh(task)
    return task


def soft_delete_task(session: Session, task: Task, actor: User) -> Task:
    """Mark a task as deleted; calling it twice is a no-op, not a 409.

    This keeps ``DELETE`` idempotent for retrying clients. The original
    ``deleted_at`` is preserved, so a retry does not rewrite the deletion time —
    and, for the same reason, it does not append a second audit row.
    """

    if task.deleted_at is not None:
        return task

    task.deleted_at = utc_now()
    audit_service.record(
        session,
        action=AuditAction.TASK_DELETED,
        entity_type=AuditEntityType.TASK,
        entity_id=task.id,
        actor_user_id=actor.id,
        details={"title": task.title},
    )
    session.commit()
    session.refresh(task)
    return task


def restore_task(session: Session, task: Task, actor: User) -> Task:
    """Bring a trashed task back into the active list."""

    if task.deleted_at is None:
        raise ConflictError(
            "Task is not deleted", details={"reason": "task_not_deleted"}
        )

    task.deleted_at = None
    audit_service.record(
        session,
        action=AuditAction.TASK_RESTORED,
        entity_type=AuditEntityType.TASK,
        entity_id=task.id,
        actor_user_id=actor.id,
        details={"title": task.title},
    )
    session.commit()
    session.refresh(task)
    return task
