"""Audit log endpoints.

Read-only and admin-only. The trail is written by the services as a side effect
of the business change, so there is no POST here on purpose: a client that could
create log entries could also forge them.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AdminUser, DbSession
from app.core.exceptions import BadRequestError
from app.models.audit_log import AuditAction, AuditEntityType
from app.schemas.audit_log import AuditLogRead
from app.schemas.common import ErrorResponse, Page
from app.services import audit_service

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])

RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "未认证或令牌失效"},
    403: {"model": ErrorResponse, "description": "需要管理员权限"},
}


@router.get(
    "",
    response_model=Page[AuditLogRead],
    summary="查询审计日志（仅管理员）",
    responses=RESPONSES,
)
def list_audit_logs(
    session: DbSession,
    admin: AdminUser,
    page: Annotated[int, Query(ge=1, description="页码，从 1 开始")] = 1,
    size: Annotated[int, Query(ge=1, le=100, description="每页数量，最大 100")] = 20,
    action: Annotated[
        AuditAction | None, Query(description="按操作类型筛选")
    ] = None,
    entity_type: Annotated[
        AuditEntityType | None, Query(description="按对象类型筛选")
    ] = None,
    entity_id: Annotated[
        int | None, Query(ge=1, description="按被操作对象 ID 筛选")
    ] = None,
    actor_user_id: Annotated[
        int | None, Query(ge=1, description="按操作者用户 ID 筛选")
    ] = None,
) -> object:
    """Page through the audit trail, newest first.

    ``admin`` carries no logic beyond the dependency: reaching this body at all
    already proves the caller holds the ``admin`` role.
    """

    del admin  # dependency-only; kept named for the generated docs

    # Entity IDs are only unique per table — task 1 and user 1 both exist. Asking
    # by ID alone would silently mix them, so the type must come along.
    if entity_id is not None and entity_type is None:
        raise BadRequestError(
            "entity_type is required when filtering by entity_id",
            details={"parameter": "entity_type"},
        )

    items, total = audit_service.list_logs(
        session,
        page=page,
        size=size,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_user_id=actor_user_id,
    )
    return Page[AuditLogRead].build(items, total=total, page=page, size=size)
