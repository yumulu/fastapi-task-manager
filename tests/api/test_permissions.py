"""Cross-account access rules.

Two invariants are checked here:

* a normal user must not learn that another user's task exists — every verb
  answers 404, never 403;
* an admin is allowed to work on any task, and the list endpoint reflects that
  scope instead of silently filtering to the admin's own rows.
"""

from typing import Callable

from fastapi.testclient import TestClient

from app.models.user import UserRole
from tests.api.helpers import TASKS_URL, bearer, create_task, register_and_bearer

ALICE = "alice@example.com"
BOB = "bob@example.com"
ADMIN = "admin@example.com"


def task_url(task_id: int) -> str:
    return f"{TASKS_URL}/{task_id}"


def alice_task(client: TestClient) -> tuple[dict[str, str], dict]:
    headers = register_and_bearer(client, ALICE)
    return headers, create_task(client, headers, title="Alice 的任务")


def test_other_user_gets_404_on_every_verb(client: TestClient) -> None:
    _, task = alice_task(client)
    bob = register_and_bearer(client, BOB)
    url = task_url(task["id"])

    responses = {
        "get": client.get(url, headers=bob),
        "patch": client.patch(url, json={"title": "改"}, headers=bob),
        "delete": client.delete(url, headers=bob),
        "restore": client.post(f"{url}/restore", headers=bob),
    }

    for name, response in responses.items():
        assert response.status_code == 404, f"{name} returned {response.status_code}"
        assert response.json()["code"] == "NOT_FOUND"
        # 403 would confirm the ID exists; 404 keeps it unguessable.
        assert response.json()["message"] == "Task not found"


def test_list_is_scoped_to_the_caller(client: TestClient) -> None:
    alice_headers, _ = alice_task(client)
    bob = register_and_bearer(client, BOB)
    create_task(client, bob, title="Bob 的任务")

    alice_list = client.get(TASKS_URL, headers=alice_headers).json()
    bob_list = client.get(TASKS_URL, headers=bob).json()

    assert [t["title"] for t in alice_list["items"]] == ["Alice 的任务"]
    assert [t["title"] for t in bob_list["items"]] == ["Bob 的任务"]


def test_trashed_view_is_also_scoped(client: TestClient) -> None:
    alice_headers, task = alice_task(client)
    client.delete(task_url(task["id"]), headers=alice_headers)
    bob = register_and_bearer(client, BOB)

    bob_trash = client.get(f"{TASKS_URL}?view=trashed", headers=bob).json()
    bob_all = client.get(f"{TASKS_URL}?view=all", headers=bob).json()

    assert bob_trash["total"] == 0
    assert bob_all["total"] == 0


def test_admin_can_read_any_task(
    client: TestClient, make_user: Callable[..., object]
) -> None:
    _, task = alice_task(client)
    make_user(email=ADMIN, role=UserRole.ADMIN)
    admin = bearer(client, ADMIN)

    response = client.get(task_url(task["id"]), headers=admin)

    assert response.status_code == 200
    assert response.json()["id"] == task["id"]


def test_admin_sees_every_task_in_the_list(
    client: TestClient, make_user: Callable[..., object]
) -> None:
    alice_headers, _ = alice_task(client)
    bob = register_and_bearer(client, BOB)
    create_task(client, bob, title="Bob 的任务")
    make_user(email=ADMIN, role=UserRole.ADMIN)
    admin = bearer(client, ADMIN)

    every = client.get(TASKS_URL, headers=admin).json()

    assert every["total"] == 2
    assert {t["title"] for t in every["items"]} == {"Alice 的任务", "Bob 的任务"}


def test_admin_can_modify_and_delete_foreign_task(
    client: TestClient, make_user: Callable[..., object]
) -> None:
    alice_headers, task = alice_task(client)
    make_user(email=ADMIN, role=UserRole.ADMIN)
    admin = bearer(client, ADMIN)

    patched = client.patch(
        task_url(task["id"]), json={"status": "done"}, headers=admin
    )
    deleted = client.delete(task_url(task["id"]), headers=admin)

    assert patched.status_code == 200
    assert patched.json()["status"] == "done"
    assert deleted.status_code == 204
    # The owner's active list no longer contains it.
    assert client.get(TASKS_URL, headers=alice_headers).json()["total"] == 0


def test_admin_created_task_belongs_to_the_admin(
    client: TestClient, make_user: Callable[..., object]
) -> None:
    make_user(email=ADMIN, role=UserRole.ADMIN)
    admin = bearer(client, ADMIN)

    task = create_task(client, admin, title="管理员自己的任务")
    me = client.get("/api/v1/users/me", headers=admin).json()

    assert task["owner_id"] == me["id"]
