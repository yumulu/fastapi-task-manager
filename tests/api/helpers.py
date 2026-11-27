"""Shared helpers for API tests.

Kept in one module so the task tests do not each re-implement "register, log in,
carry a bearer token". Nothing here asserts business behaviour beyond "the
account exists and the token works" — that contract is covered by
``tests/api/test_auth.py``.
"""

from typing import Any

from fastapi.testclient import TestClient

API_PREFIX = "/api/v1"
REGISTER_URL = f"{API_PREFIX}/auth/register"
LOGIN_URL = f"{API_PREFIX}/auth/login"
TASKS_URL = f"{API_PREFIX}/tasks"
DEFAULT_PASSWORD = "password123"


def register_user(
    client: TestClient, email: str, password: str = DEFAULT_PASSWORD
) -> dict[str, Any]:
    response = client.post(REGISTER_URL, json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return response.json()


def bearer(client: TestClient, email: str, password: str = DEFAULT_PASSWORD) -> dict[str, str]:
    """Log in an existing account and return the Authorization header."""

    response = client.post(
        LOGIN_URL, data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def register_and_bearer(
    client: TestClient, email: str, password: str = DEFAULT_PASSWORD
) -> dict[str, str]:
    register_user(client, email, password)
    return bearer(client, email, password)


def create_task(
    client: TestClient, headers: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": "A task"}
    payload.update(overrides)
    response = client.post(TASKS_URL, json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()
