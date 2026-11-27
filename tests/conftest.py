"""Shared pytest fixtures.

``client`` talks to the real application. ``error_client`` talks to a small
probe app that reuses the production exception handlers and deliberately raises
each error type, so the error contract can be tested without shipping fake
business routes in the application.
"""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, EmailStr, Field

from app.core.error_handlers import register_exception_handlers
from app.core.exceptions import ConflictError, NotFoundError
from app.main import app as application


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

    return probe


@pytest.fixture
def client() -> Iterator[TestClient]:
    """HTTP client bound to the real application."""

    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture
def error_client() -> Iterator[TestClient]:
    """Client for the probe app.

    ``raise_server_exceptions=False`` lets a 500 response be inspected instead
    of the test client re-raising the original exception.
    """

    with TestClient(_build_probe_app(), raise_server_exceptions=False) as test_client:
        yield test_client
