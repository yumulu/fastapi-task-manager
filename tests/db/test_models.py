from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import (
    AuditAction,
    AuditEntityType,
    AuditLog,
    Task,
    TaskPriority,
    TaskStatus,
    User,
    UserRole,
)


def build_test_session() -> tuple[Engine, Session]:
    """Create an isolated in-memory schema directly from ORM metadata."""

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, Session(engine)


def test_model_defaults_relationships_and_json_details() -> None:
    engine, session = build_test_session()

    with session:
        user = User(email="user@example.com", password_hash="test-hash")
        session.add(user)
        session.flush()

        task = Task(owner_id=user.id, title="Read the project README")
        audit_log = AuditLog(
            actor_user_id=user.id,
            action=AuditAction.USER_REGISTERED.value,
            entity_type=AuditEntityType.USER.value,
            entity_id=user.id,
            details={"source": "test"},
        )
        session.add_all([task, audit_log])
        session.commit()

        stored_user = session.scalars(select(User)).one()
        stored_task = session.scalars(select(Task)).one()
        stored_audit = session.scalars(select(AuditLog)).one()

        assert stored_user.role is UserRole.USER
        assert stored_task.status is TaskStatus.TODO
        assert stored_task.priority is TaskPriority.MEDIUM
        assert stored_task.deleted_at is None
        assert stored_task.created_at is not None
        assert stored_task.updated_at is not None
        assert stored_audit.details == {"source": "test"}
        assert stored_user.tasks == [stored_task]
        assert stored_user.audit_logs == [stored_audit]
        assert stored_task.owner == stored_user
        assert stored_audit.actor == stored_user

        # Enum columns store lowercase values, not uppercase Python member names.
        values = session.execute(
            text(
                "SELECT users.role, tasks.status, tasks.priority "
                "FROM users JOIN tasks ON tasks.owner_id = users.id"
            )
        ).one()
        assert tuple(values) == ("user", "todo", "medium")

    engine.dispose()
