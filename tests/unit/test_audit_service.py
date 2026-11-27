"""Unit tests for the audit service in isolation from the HTTP layer."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction, AuditEntityType, AuditLog
from app.models.task import TaskPriority
from app.services import audit_service


def test_record_flattens_enums_and_lists_for_the_json_column(
    db_session: Session,
) -> None:
    log = audit_service.record(
        db_session,
        action=AuditAction.TASK_UPDATED,
        entity_type=AuditEntityType.TASK,
        entity_id=42,
        details={
            "changed_fields": ["title", TaskPriority.HIGH],
            "changes": {"due_date": datetime(2026, 1, 2, 3, 4, 5)},
        },
    )
    db_session.commit()

    stored = db_session.get(AuditLog, log.id)
    assert stored is not None
    # Enums and datetimes are not JSON serialisable on their own; nested lists
    # and dicts keep their shape with the leaves flattened.
    assert stored.details == {
        "changed_fields": ["title", "high"],
        "changes": {"due_date": "2026-01-02T03:04:05"},
    }


def test_record_stages_the_row_without_committing(session_factory) -> None:
    # The whole point of ``record`` is that the caller owns the transaction, so
    # a log line must stay invisible to other sessions until that commit.
    with session_factory() as writer:
        audit_service.record(
            writer,
            action=AuditAction.TASK_CREATED,
            entity_type=AuditEntityType.TASK,
            entity_id=7,
        )

        with session_factory() as reader:
            assert reader.scalar(select(func.count(AuditLog.id))) == 0

        writer.rollback()

    with session_factory() as reader:
        assert reader.scalar(select(func.count(AuditLog.id))) == 0
