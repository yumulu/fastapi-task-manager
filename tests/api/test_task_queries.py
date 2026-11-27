"""List endpoint: pagination, filtering, keyword search, views and sorting.

These tests all go through ``GET /tasks`` because that is where the query logic
is user-visible; the service function is exercised indirectly on purpose so a
change in either layer is caught here.
"""

from typing import Any

from fastapi.testclient import TestClient

from tests.api.helpers import TASKS_URL, create_task, register_and_bearer

OWNER = "owner@example.com"


def seeded(client: TestClient, titles: list[str], **overrides: Any) -> dict[str, str]:
    """Create one account plus a task per title, returning its auth headers."""

    headers = register_and_bearer(client, OWNER)
    for title in titles:
        create_task(client, headers, title=title, **overrides)
    return headers


def list_tasks(client: TestClient, headers: dict[str, str], **params: Any) -> dict:
    response = client.get(TASKS_URL, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


# --- pagination -------------------------------------------------------------


def test_pagination_reports_total_and_pages(client: TestClient) -> None:
    headers = seeded(client, [f"任务{i}" for i in range(5)])

    first = list_tasks(client, headers, page=1, size=2)
    last = list_tasks(client, headers, page=3, size=2)

    assert first["total"] == 5
    assert first["pages"] == 3
    assert len(first["items"]) == 2
    assert len(last["items"]) == 1  # 5 items, page 3 of size 2 → 1 item


def test_page_beyond_range_is_empty_but_keeps_total(client: TestClient) -> None:
    headers = seeded(client, ["只有一个"])

    body = list_tasks(client, headers, page=9, size=20)

    assert body["items"] == []
    assert body["total"] == 1
    assert body["pages"] == 1


def test_empty_list_has_zero_pages(client: TestClient) -> None:
    headers = seeded(client, [])

    body = list_tasks(client, headers)

    assert body == {"items": [], "total": 0, "page": 1, "size": 20, "pages": 0}


def test_pagination_rejects_out_of_range_params(client: TestClient) -> None:
    headers = seeded(client, [])

    assert client.get(TASKS_URL, params={"size": 101}, headers=headers).status_code == 422
    assert client.get(TASKS_URL, params={"size": 0}, headers=headers).status_code == 422
    assert client.get(TASKS_URL, params={"page": 0}, headers=headers).status_code == 422


# --- filtering --------------------------------------------------------------


def test_filter_by_status_and_priority(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)
    create_task(client, headers, title="待办", status="todo", priority="low")
    create_task(client, headers, title="在做", status="in_progress", priority="high")
    create_task(client, headers, title="做完", status="done", priority="high")

    only_done = list_tasks(client, headers, status="done")
    high = list_tasks(client, headers, priority="high")
    both = list_tasks(client, headers, status="done", priority="high")

    assert [t["title"] for t in only_done["items"]] == ["做完"]
    assert {t["title"] for t in high["items"]} == {"在做", "做完"}
    assert [t["title"] for t in both["items"]] == ["做完"]


def test_unknown_filter_value_is_rejected(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)

    response = client.get(TASKS_URL, params={"status": "doing"}, headers=headers)

    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_keyword_matches_title_case_insensitively(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)
    create_task(client, headers, title="Deploy staging")
    create_task(client, headers, title="Write docs")

    body = list_tasks(client, headers, keyword="deploy")

    assert [t["title"] for t in body["items"]] == ["Deploy staging"]


def test_keyword_treats_wildcards_literally(client: TestClient) -> None:
    """``%`` and ``_`` are LIKE wildcards; a search box must not treat them as such."""

    headers = register_and_bearer(client, OWNER)
    create_task(client, headers, title="完成 100% 的测试")
    create_task(client, headers, title="完成 100 的测试")
    create_task(client, headers, title="a_c")
    create_task(client, headers, title="abc")

    percent = list_tasks(client, headers, keyword="%")
    underscore = list_tasks(client, headers, keyword="a_c")

    assert [t["title"] for t in percent["items"]] == ["完成 100% 的测试"]
    assert [t["title"] for t in underscore["items"]] == ["a_c"]


# --- views ------------------------------------------------------------------


def test_views_split_active_and_trashed(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)
    keep = create_task(client, headers, title="保留")
    drop = create_task(client, headers, title="删除")
    client.delete(f"{TASKS_URL}/{drop['id']}", headers=headers)

    active = list_tasks(client, headers)
    trashed = list_tasks(client, headers, view="trashed")
    everything = list_tasks(client, headers, view="all")

    assert [t["id"] for t in active["items"]] == [keep["id"]]
    assert [t["id"] for t in trashed["items"]] == [drop["id"]]
    assert everything["total"] == 2


# --- sorting ----------------------------------------------------------------


def test_sort_by_created_at_in_both_directions(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)
    ids = [create_task(client, headers, title=f"任务{i}")["id"] for i in range(3)]

    ascending = list_tasks(client, headers, sort="created_at", order="asc")
    descending = list_tasks(client, headers, sort="created_at", order="desc")

    assert [t["id"] for t in ascending["items"]] == ids
    assert [t["id"] for t in descending["items"]] == list(reversed(ids))


def test_default_sort_is_newest_first(client: TestClient) -> None:
    headers = register_and_bearer(client, OWNER)
    first = create_task(client, headers, title="先建")
    second = create_task(client, headers, title="后建")

    body = list_tasks(client, headers)

    assert [t["id"] for t in body["items"]] == [second["id"], first["id"]]


def test_due_date_sort_puts_undated_tasks_last(client: TestClient) -> None:
    """No deadline is not "due first": NULLs go last in both directions."""

    headers = register_and_bearer(client, OWNER)
    create_task(client, headers, title="无期限")
    create_task(client, headers, title="晚", due_date="2026-12-03T09:00:00Z")
    create_task(client, headers, title="早", due_date="2026-12-01T09:00:00Z")

    ascending = list_tasks(client, headers, sort="due_date", order="asc")
    descending = list_tasks(client, headers, sort="due_date", order="desc")

    assert [t["title"] for t in ascending["items"]] == ["早", "晚", "无期限"]
    assert [t["title"] for t in descending["items"]] == ["晚", "早", "无期限"]
