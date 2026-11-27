"""Task endpoints.

The routes stay thin: they read the caller from the auth dependency, hand the
query parameters to ``task_service`` and map ORM rows onto response schemas.
All permission and state rules live in the service, so a change there applies to
every verb at once.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.models.task import TaskPriority, TaskStatus
from app.schemas.common import ErrorResponse, Page
from app.schemas.task import (
    SortOrder,
    TaskCreate,
    TaskRead,
    TaskSortField,
    TaskUpdate,
    TaskView,
)
from app.services import task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])

AUTH_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "未认证或令牌失效"},
}

OWNERSHIP_RESPONSES: dict[int | str, dict[str, object]] = {
    **AUTH_RESPONSES,
    404: {"model": ErrorResponse, "description": "任务不存在，或不属于当前用户"},
}


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=TaskRead,
    summary="创建任务",
    responses=AUTH_RESPONSES,
)
def create_task(
    payload: TaskCreate, session: DbSession, current_user: CurrentUser
) -> object:
    """Create a task owned by the caller.

    ``owner_id`` comes from the token; there is no way to create a task for
    another account.
    """

    return task_service.create_task(session, current_user, payload)


@router.get(
    "",
    response_model=Page[TaskRead],
    summary="分页查询任务",
    responses=AUTH_RESPONSES,
)
def list_tasks(
    session: DbSession,
    current_user: CurrentUser,
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    size: Annotated[int, Query(ge=1, le=100, description="每页数量，最大 100")] = 20,
    task_status: Annotated[
        TaskStatus | None, Query(alias="status", description="按状态筛选")
    ] = None,
    priority: Annotated[
        TaskPriority | None, Query(description="按优先级筛选")
    ] = None,
    keyword: Annotated[
        str | None, Query(max_length=100, description="标题关键字，忽略大小写")
    ] = None,
    view: Annotated[
        TaskView, Query(description="active=未删除，trashed=已删除，all=全部")
    ] = TaskView.ACTIVE,
    sort: Annotated[TaskSortField, Query(description="排序字段")] = (
        TaskSortField.CREATED_AT
    ),
    order: Annotated[SortOrder, Query(description="排序方向")] = SortOrder.DESC,
) -> object:
    """List tasks the caller can see, newest first by default.

    A normal user only ever sees their own rows; an admin sees everyone's. The
    scoping happens in the service so it cannot be forgotten here.
    """

    items, total = task_service.list_tasks(
        session,
        current_user,
        page=page,
        size=size,
        status=task_status,
        priority=priority,
        keyword=keyword,
        view=view,
        sort=sort,
        order=order,
    )
    return Page[TaskRead].build(items, total=total, page=page, size=size)


@router.get(
    "/{task_id}",
    response_model=TaskRead,
    summary="查询任务详情",
    responses=OWNERSHIP_RESPONSES,
)
def get_task(
    task_id: Annotated[int, Path(ge=1)],
    session: DbSession,
    current_user: CurrentUser,
) -> object:
    """Return one task.

    Soft-deleted tasks are returned with ``deleted_at`` filled in, so the trashed
    list and the detail view stay consistent: an item you can see in a list is an
    item you can open.
    """

    return task_service.get_task_for_user(session, task_id, current_user)


@router.patch(
    "/{task_id}",
    response_model=TaskRead,
    summary="部分更新任务",
    responses={
        **OWNERSHIP_RESPONSES,
        409: {"model": ErrorResponse, "description": "任务已删除，需先恢复"},
    },
)
def update_task(
    task_id: Annotated[int, Path(ge=1)],
    payload: TaskUpdate,
    session: DbSession,
    current_user: CurrentUser,
) -> object:
    """Update only the fields present in the request body.

    An empty body is a 400 rather than a silent no-op: it almost always means the
    client built the payload wrong.
    """

    task = task_service.get_task_for_user(session, task_id, current_user)
    return task_service.update_task(
        session, task, payload.changes(), current_user
    )


@router.delete(
    "/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="软删除任务",
    responses=OWNERSHIP_RESPONSES,
)
def delete_task(
    task_id: Annotated[int, Path(ge=1)],
    session: DbSession,
    current_user: CurrentUser,
) -> Response:
    """Soft delete a task. Repeating the call still returns 204."""

    task = task_service.get_task_for_user(session, task_id, current_user)
    task_service.soft_delete_task(session, task, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{task_id}/restore",
    response_model=TaskRead,
    summary="恢复已删除任务",
    responses={
        **OWNERSHIP_RESPONSES,
        409: {"model": ErrorResponse, "description": "任务未被删除，无需恢复"},
    },
)
def restore_task(
    task_id: Annotated[int, Path(ge=1)],
    session: DbSession,
    current_user: CurrentUser,
) -> object:
    """Move a trashed task back to the active view."""

    task = task_service.get_task_for_user(session, task_id, current_user)
    return task_service.restore_task(session, task, current_user)
