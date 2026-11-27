from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import DbSession
from app.models.user import User
from app.schemas.common import ErrorResponse
from app.schemas.token import Token
from app.schemas.user import UserCreate, UserRead
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse, "description": "邮箱已注册"}},
)
def register(payload: UserCreate, session: DbSession) -> User:
    """Create a regular account. The role is always ``user``."""

    return auth_service.register_user(session, payload.email, payload.password)


@router.post(
    "/login",
    response_model=Token,
    responses={401: {"model": ErrorResponse, "description": "邮箱或密码错误"}},
)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DbSession,
) -> Token:
    """OAuth2 password flow: ``username`` carries the email.

    The form body (not JSON) is what Swagger's Authorize dialog sends, which
    keeps the interactive docs usable without extra configuration.
    """

    user = auth_service.authenticate_user(session, form.username, form.password)
    return auth_service.issue_token(user)
