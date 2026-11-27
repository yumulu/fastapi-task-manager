from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.models.user import User
from app.schemas.common import ErrorResponse
from app.schemas.user import UserRead

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/me",
    response_model=UserRead,
    responses={401: {"model": ErrorResponse, "description": "未认证或令牌失效"}},
)
def read_current_user(current_user: CurrentUser) -> User:
    """Return the caller's own account.

    There is deliberately no ``/users/{id}``: accounts are not browsable, and
    the only way to read a user is to be that user.
    """

    return current_user
