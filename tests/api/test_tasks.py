"""Task CRUD: creation rules, partial updates and the soft-delete lifecycle."""

from datetime import datetime

from fastapi.testclient import TestClient

from tests.api.helpers import TASKS_URL, create_task, register_and_bearer

OWNER = "owner@example.com"

CREATE_URL = TASKS_URL


def owner_headers(client: TestClient) -> dict[str, str]:
    return register_and_bearer(client, OWNER)


def task_url(task_id: int) -> str:
    return f"{TASKS_URL}/{task_id}"


def restore_url(task_id: int) -> str:
    return f"{TASKS_URL}/{task_id}/restore"


# --- creation ---------------------------------------------------------------


def test_create_returns_defaults_and_owner(client: TestClient) -> None:
    headers = owner_headers(client)

    body = create_task(client, headers, title="  写阶段六  ")

    me = client.get("/api/v1/users/me", headers=headers).json()
    assert body["title"] == "写阶段六"  # trimmed before storing
    assert body["status"] == "todo"
    assert body["priority"] == "medium"
    assert body["description"] is None
    assert body["due_date"] is None
    assert body["deleted_at"] is None
    assert body["owner_id"] == me["id"]


def test_create_accepts_all_optional_fields(client: TestClient) -> None:
    headers = owner_headers(client)

    body = create_task(
        client,
        headers,
        title="部署一次",
        description="docker compose up",
        status="in_progress",
        priority="high",
        due_date="2026-12-01T09:00:00Z",
    )

    assert body["status"] == "in_progress"
    assert body["priority"] == "high"
    assert body["description"] == "docker compose up"
    assert body["due_date"].startswith("2026-12-01T09:00:00")


def test_blank_description_is_stored_as_null(client: TestClient) -> None:
    """``""`` and ``"   "`` both mean "no description"."""

    headers = owner_headers(client)

    assert create_task(client, headers, description="   ")["description"] is None


def test_create_ignores_owner_id_in_body(client: TestClient) -> None:
    """Ownership comes from the token; a client cannot hand a task to someone else."""

    headers = owner_headers(client)
    response = client.post(
        CREATE_URL, json={"title": "伪造归属", "owner_id": 999}, headers=headers
    )

    me = client.get("/api/v1/users/me", headers=headers).json()
    assert response.status_code == 201
    assert response.json()["owner_id"] == me["id"]


def test_create_rejects_blank_title(client: TestClient) -> None:
    headers = owner_headers(client)

    response = client.post(CREATE_URL, json={"title": "   "}, headers=headers)

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"][0]["field"] == "body.title"


def test_create_rejects_too_long_fields(client: TestClient) -> None:
    headers = owner_headers(client)

    long_title = client.post(CREATE_URL, json={"title": "x" * 101}, headers=headers)
    long_description = client.post(
        CREATE_URL,
        json={"title": "ok", "description": "x" * 2001},
        headers=headers,
    )

    assert long_title.status_code == 422
    assert long_description.status_code == 422


def test_create_rejects_unknown_enum_value(client: TestClient) -> None:
    headers = owner_headers(client)

    response = client.post(
        CREATE_URL, json={"title": "状态写错", "status": "doing"}, headers=headers
    )

    assert response.status_code == 422
    assert response.json()["details"][0]["field"] == "body.status"


def test_write_endpoints_require_authentication(client: TestClient) -> None:
    assert client.post(CREATE_URL, json={"title": "x"}).status_code == 401
    assert client.get(TASKS_URL).status_code == 401
    assert client.delete(task_url(1)).status_code == 401
    assert client.post(restore_url(1)).status_code == 401


# --- reading ----------------------------------------------------------------


def test_get_returns_the_created_task(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    response = client.get(task_url(created["id"]), headers=headers)

    assert response.status_code == 200
    assert response.json() == created


def test_get_unknown_id_returns_404_contract(client: TestClient) -> None:
    headers = owner_headers(client)

    response = client.get(task_url(9999), headers=headers)

    assert response.status_code == 404
    assert response.json() == {
        "code": "NOT_FOUND",
        "message": "Task not found",
        "details": None,
    }


# --- partial update ---------------------------------------------------------


def test_patch_only_touches_sent_fields(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(
        client, headers, title="原标题", description="原描述", priority="high"
    )

    response = client.patch(
        task_url(created["id"]), json={"title": "新标题"}, headers=headers
    )

    body = response.json()
    assert response.status_code == 200
    assert body["title"] == "新标题"
    assert body["description"] == "原描述"  # untouched
    assert body["priority"] == "high"  # untouched


def test_patch_bumps_updated_at(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    body = client.patch(
        task_url(created["id"]), json={"status": "done"}, headers=headers
    ).json()

    assert datetime.fromisoformat(body["updated_at"]) > datetime.fromisoformat(
        created["updated_at"]
    )


def test_patch_can_clear_nullable_fields(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(
        client,
        headers,
        description="将被清空",
        due_date="2026-12-01T09:00:00Z",
    )

    body = client.patch(
        task_url(created["id"]),
        json={"description": None, "due_date": None},
        headers=headers,
    ).json()

    assert body["description"] is None
    assert body["due_date"] is None


def test_patch_rejects_empty_body(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    response = client.patch(task_url(created["id"]), json={}, headers=headers)

    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_patch_rejects_null_title(client: TestClient) -> None:
    """``null`` for a NOT NULL column is a client bug, not a way to clear it."""

    headers = owner_headers(client)
    created = create_task(client, headers)

    response = client.patch(
        task_url(created["id"]), json={"title": None}, headers=headers
    )

    assert response.status_code == 400
    assert response.json()["details"] == {"fields": ["title"]}


# --- soft delete and restore ------------------------------------------------


def test_delete_hides_task_from_active_view(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    response = client.delete(task_url(created["id"]), headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    active = client.get(TASKS_URL, headers=headers).json()
    trashed = client.get(f"{TASKS_URL}?view=trashed", headers=headers).json()
    assert active["total"] == 0
    assert trashed["total"] == 1
    assert trashed["items"][0]["deleted_at"] is not None


def test_deleted_task_detail_still_readable(client: TestClient) -> None:
    """A task you can list in the trashed view is a task you can open."""

    headers = owner_headers(client)
    created = create_task(client, headers)
    client.delete(task_url(created["id"]), headers=headers)

    response = client.get(task_url(created["id"]), headers=headers)

    assert response.status_code == 200
    assert response.json()["deleted_at"] is not None


def test_delete_is_idempotent(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    first = client.delete(task_url(created["id"]), headers=headers)
    deleted_at = client.get(task_url(created["id"]), headers=headers).json()["deleted_at"]
    second = client.delete(task_url(created["id"]), headers=headers)
    after = client.get(task_url(created["id"]), headers=headers).json()["deleted_at"]

    assert first.status_code == second.status_code == 204
    # A retry must not rewrite the deletion timestamp.
    assert after == deleted_at


def test_patch_on_deleted_task_returns_409(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)
    client.delete(task_url(created["id"]), headers=headers)

    response = client.patch(
        task_url(created["id"]), json={"title": "改不动"}, headers=headers
    )

    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"
    assert response.json()["details"] == {"reason": "task_deleted"}


def test_restore_brings_task_back(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)
    client.delete(task_url(created["id"]), headers=headers)

    response = client.post(restore_url(created["id"]), headers=headers)

    assert response.status_code == 200
    assert response.json()["deleted_at"] is None
    assert client.get(TASKS_URL, headers=headers).json()["total"] == 1


def test_restore_active_task_returns_409(client: TestClient) -> None:
    headers = owner_headers(client)
    created = create_task(client, headers)

    response = client.post(restore_url(created["id"]), headers=headers)

    assert response.status_code == 409
    assert response.json()["details"] == {"reason": "task_not_deleted"}
