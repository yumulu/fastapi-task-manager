"""Audit trail behaviour.

Four things are worth pinning down here, because they are the reasons the audit
log exists at all:

1. **It is written** — every business write leaves one row with the right action.
2. **It is atomic** — a rejected request must not leave a row behind, and a
   successful one must not be missing its row.
3. **It is honest** — details record what changed, and never the password.
4. **It is admin-only** — a normal account gets 403, not an empty list.
"""

import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.task import Task
from app.models.user import User, UserRole
from tests.api.helpers import (
    API_PREFIX,
    bearer,
    create_task,
    register_and_bearer,
    register_user,
)

AUDIT_URL = f"{API_PREFIX}/audit-logs"
TASKS_URL = f"{API_PREFIX}/tasks"
ADMIN_PASSWORD = "password123"


def admin_auth(
    client: TestClient, make_user: Callable[..., User]
) -> dict[str, str]:
    """Create an admin directly in the database and log in as them.

    Going through the API is not an option: no endpoint can grant the role.
    """

    make_user(email="admin@example.com", role=UserRole.ADMIN)
    return bearer(client, "admin@example.com", ADMIN_PASSWORD)


def get_logs(
    client: TestClient, headers: dict[str, str], **params: object
) -> dict:
    response = client.get(AUDIT_URL, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def actions(body: dict) -> list[str]:
    return [item["action"] for item in body["items"]]


# --------------------------------------------------------------------------- #
# who may read the trail
# --------------------------------------------------------------------------- #


def test_normal_user_forbidden(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")

    response = client.get(AUDIT_URL, headers=headers)

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


def test_missing_token_is_401_not_403(client: TestClient) -> None:
    """Unauthenticated and unauthorised must stay distinguishable."""

    response = client.get(AUDIT_URL)

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_audit_log_is_append_only(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """No endpoint creates or mutates log rows: forged history is worse than none."""

    headers = admin_auth(client, make_user)

    assert client.post(AUDIT_URL, headers=headers, json={}).status_code == 405
    assert client.delete(f"{AUDIT_URL}/1", headers=headers).status_code in (404, 405)


# --------------------------------------------------------------------------- #
# account events
# --------------------------------------------------------------------------- #


def test_registration_is_logged(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    register_user(client, "alice@example.com")
    headers = admin_auth(client, make_user)

    body = get_logs(client, headers, action="USER_REGISTERED")

    assert body["total"] == 1
    entry = body["items"][0]
    assert entry["entity_type"] == "USER"
    assert entry["details"] == {"email": "alice@example.com"}
    assert entry["actor"]["email"] == "alice@example.com"


def test_login_is_logged(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    register_user(client, "alice@example.com")
    bearer(client, "alice@example.com", "password123")
    headers = admin_auth(client, make_user)

    body = get_logs(client, headers, action="USER_LOGGED_IN")

    # One row for alice, one for the admin who just logged in.
    assert body["total"] == 2
    emails = {item["actor"]["email"] for item in body["items"]}
    assert emails == {"alice@example.com", "admin@example.com"}


def test_failed_login_writes_nothing(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """A wrong password must not leave a row: it would confirm the email exists."""

    registered = register_user(client, "alice@example.com")
    response = client.post(
        f"{API_PREFIX}/auth/login",
        data={"username": "alice@example.com", "password": "definitely-wrong"},
    )
    assert response.status_code == 401

    headers = admin_auth(client, make_user)
    body = get_logs(client, headers, actor_user_id=registered["id"])

    assert actions(body) == ["USER_REGISTERED"]


def test_details_never_contain_the_password(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    register_user(client, "alice@example.com", "swordfish-42")
    headers = admin_auth(client, make_user)

    raw = json.dumps(get_logs(client, headers))

    assert "swordfish-42" not in raw
    assert "password_hash" not in raw
    assert "$argon2" not in raw


# --------------------------------------------------------------------------- #
# task events
# --------------------------------------------------------------------------- #


def test_task_creation_is_logged(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers, title="写第二阶段文档")

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_CREATED")

    assert body["total"] == 1
    entry = body["items"][0]
    assert entry["entity_type"] == "TASK"
    assert entry["entity_id"] == task["id"]
    assert entry["details"]["title"] == "写第二阶段文档"
    assert entry["details"]["status"] == "todo"


def test_update_records_before_and_after(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers, title="原标题")

    client.patch(
        f"{TASKS_URL}/{task['id']}",
        json={"status": "done", "title": "新标题"},
        headers=headers,
    )

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_UPDATED")

    assert body["total"] == 1
    changes = body["items"][0]["details"]["changes"]
    assert changes["status"] == {"from": "todo", "to": "done"}
    assert changes["title"] == {"from": "原标题", "to": "新标题"}


def test_update_with_unchanged_values_is_not_logged(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """A PATCH that resends the current value changes nothing, so it logs nothing."""

    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers, title="保持不变")

    response = client.patch(
        f"{TASKS_URL}/{task['id']}",
        json={"title": "保持不变"},
        headers=headers,
    )
    assert response.status_code == 200

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_UPDATED")

    assert body["total"] == 0


def test_delete_and_restore_are_logged(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers)

    assert client.delete(f"{TASKS_URL}/{task['id']}", headers=headers).status_code == 204
    assert (
        client.post(f"{TASKS_URL}/{task['id']}/restore", headers=headers).status_code
        == 200
    )

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, entity_type="TASK", entity_id=task["id"])

    assert actions(body) == ["TASK_RESTORED", "TASK_DELETED", "TASK_CREATED"]


def test_repeated_delete_does_not_duplicate_the_log(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers)

    client.delete(f"{TASKS_URL}/{task['id']}", headers=headers)
    client.delete(f"{TASKS_URL}/{task['id']}", headers=headers)

    admin = admin_auth(client, make_user)
    body = get_logs(
        client, admin, action="TASK_DELETED", entity_type="TASK", entity_id=task["id"]
    )

    assert body["total"] == 1


def test_rejected_write_leaves_no_log(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """Restoring a task that is not deleted fails, so nothing is recorded.

    This is the observable side of "business write and audit row share one
    transaction": a refused request rolls back both halves.
    """

    headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, headers)

    response = client.post(f"{TASKS_URL}/{task['id']}/restore", headers=headers)
    assert response.status_code == 409

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_RESTORED")

    assert body["total"] == 0


def test_business_write_is_rolled_back_when_the_log_fails(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the audit sink is unavailable, the task must not exist either.

    Without a shared transaction this test would fail in the worst way: the task
    would be committed and the failure would surface only as a missing log line,
    which nobody notices until the trail is needed as evidence.
    """

    headers = register_and_bearer(client, "alice@example.com")
    before = db_session.scalar(select(func.count(Task.id)))

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit sink unavailable")

    monkeypatch.setattr("app.services.task_service.audit_service.record", explode)

    with pytest.raises(RuntimeError):
        client.post(TASKS_URL, json={"title": "只写了一半"}, headers=headers)

    after = db_session.scalar(select(func.count(Task.id)))
    assert (before, after) == (0, 0)


def test_admin_action_on_foreign_task_records_the_admin_as_actor(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """The actor is whoever performed the write, not the task owner."""

    owner_headers = register_and_bearer(client, "alice@example.com")
    task = create_task(client, owner_headers)

    admin_headers = admin_auth(client, make_user)
    response = client.patch(
        f"{TASKS_URL}/{task['id']}", json={"status": "done"}, headers=admin_headers
    )
    assert response.status_code == 200

    body = get_logs(
        client, admin_headers, action="TASK_UPDATED", entity_type="TASK",
        entity_id=task["id"],
    )

    assert body["items"][0]["actor"]["email"] == "admin@example.com"


# --------------------------------------------------------------------------- #
# querying the trail
# --------------------------------------------------------------------------- #


def test_list_is_newest_first(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    first = create_task(client, headers, title="第一条")
    second = create_task(client, headers, title="第二条")

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_CREATED")

    assert [item["entity_id"] for item in body["items"]] == [second["id"], first["id"]]


def test_pagination_envelope(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = register_and_bearer(client, "alice@example.com")
    for index in range(5):
        create_task(client, headers, title=f"任务 {index}")

    admin = admin_auth(client, make_user)
    body = get_logs(client, admin, action="TASK_CREATED", page=2, size=2)

    assert body["total"] == 5
    assert body["pages"] == 3
    assert body["page"] == 2
    assert len(body["items"]) == 2


def test_filter_by_entity_and_actor(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    alice = register_and_bearer(client, "alice@example.com")
    bob = register_and_bearer(client, "bob@example.com")
    alice_task = create_task(client, alice, title="alice 的任务")
    create_task(client, bob, title="bob 的任务")

    admin = admin_auth(client, make_user)
    by_entity = get_logs(
        client, admin, entity_type="TASK", entity_id=alice_task["id"]
    )
    assert {(item["action"], item["entity_id"]) for item in by_entity["items"]} == {
        ("TASK_CREATED", alice_task["id"])
    }

    registrations = get_logs(client, admin, action="USER_REGISTERED")["items"]
    alice_actor_id = next(
        item["actor"]["id"]
        for item in registrations
        if item["actor"]["email"] == "alice@example.com"
    )
    by_actor = get_logs(client, admin, actor_user_id=alice_actor_id)
    assert all(item["actor"]["id"] == alice_actor_id for item in by_actor["items"])
    assert "TASK_CREATED" in actions(by_actor)


def test_entity_id_requires_entity_type(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    """ID 1 exists both as a user and as a task, so filtering by ID alone is ambiguous."""

    headers = admin_auth(client, make_user)

    response = client.get(AUDIT_URL, headers=headers, params={"entity_id": 1})

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "BAD_REQUEST"
    assert body["details"] == {"parameter": "entity_type"}


def test_size_upper_bound_is_enforced(
    client: TestClient, make_user: Callable[..., User]
) -> None:
    headers = admin_auth(client, make_user)

    response = client.get(AUDIT_URL, headers=headers, params={"size": 101})

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"
