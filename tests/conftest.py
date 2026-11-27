"""Shared pytest fixtures.

Two kinds of app are used here:

* ``client`` — the real application, with ``get_db`` overridden to a temporary
  SQLite file so each test starts from an empty database.
* ``error_client`` — a probe app that only registers the production exception
  handlers and deliberately raises errors, so the error contract can be tested
  without shipping fake routes.

The test schema is built with ``Base.metadata.create_all`` for speed; the
migrations themselves are verified separately in ``tests/db/test_migrations.py``.
"""

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  (importing registers every table on Base.metadata)
from app.core.error_handlers import register_exception_handlers
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app as application
from app.models.user import User, UserRole


class _ProbePayload(BaseModel):
    """Minimal body model used to trigger a real 422 response."""

    email: EmailStr
    quantity: int = Field(gt=0)


def _build_probe_app() -> FastAPI:
    probe = FastAPI()
    register_exception_handlers(probe)

    @probe.get("/boom/not-found")
    def raise_not_found() -> None:
        raise NotFoundError("Task not found")

    @probe.get("/boom/conflict")
    def raise_conflict() -> None:
        raise ConflictError("Task is already deleted", details={"field": "deleted_at"})

    @probe.post("/boom/validate")
    def validate_payload(payload: _ProbePayload) -> dict[str, str]:
        return {"email": payload.email}

    @probe.get("/boom/unhandled")
    def raise_unexpected() -> None:
        # Contains values that must never reach the client.
        raise RuntimeError("database is locked: sqlite:////data/secret.db password=hunter2")

    @probe.get("/boom/app-5xx")
    def raise_server_side_app_error() -> None:
        # A 5xx AppError means a dependency or our own code failed. It is
        # client-visible and structured, but must still be logged as an error.
        raise AppError(
            "upstream storage unavailable",
            code="STORAGE_UNAVAILABLE",
            status_code=503,
            details={"retry_after": 30},
        )

    @probe.get("/boom/http-detail")
    def raise_http_exception_with_structured_detail() -> None:
        # Framework-raised errors do not always carry a string detail.
        raise HTTPException(status_code=404, detail={"reason": "gateway"})

    return probe


@pytest.fixture
def db_engine(tmp_path) -> Iterator[Engine]:
    """A throwaway SQLite database, isolated per test."""

    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=db_engine, class_=Session, expire_on_commit=False)


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    """HTTP client bound to the real app, sharing one test database."""

    def override_get_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    application.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(application) as test_client:
            yield test_client
    finally:
        application.dependency_overrides.clear()


@pytest.fixture
def error_client() -> Iterator[TestClient]:
    """Client for the probe app.

    ``raise_server_exceptions=False`` lets a 500 response be inspected instead
    of the test client re-raising the original exception.
    """

    with TestClient(_build_probe_app(), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def make_user(session_factory: sessionmaker[Session]) -> Callable[..., User]:
    """Factory that inserts a user directly, bypassing the API."""

    def _make(
        email: str = "user@example.com",
        password: str = "password123",
        role: UserRole = UserRole.USER,
    ) -> User:
        with session_factory() as session:
            user = User(
                email=email, password_hash=hash_password(password), role=role
            )
            session.add(user)
            session.commit()
            session.refresh(user)
            return user

    return _make
