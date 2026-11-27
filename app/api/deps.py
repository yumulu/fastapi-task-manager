"""Reusable FastAPI dependencies.

Routes depend on these instead of building sessions or decoding tokens inline,
which keeps the endpoints short and makes permission rules testable in one place.
"""

from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.core.security import WWW_AUTHENTICATE, decode_access_token
from app.db.session import get_db
from app.models.user import User, UserRole

# auto_error=False: we raise AuthenticationError ourselves so that a missing
# header produces the same {"code", "message", "details"} body as every other
# error instead of FastAPI's default HTTPException detail.
bearer_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{get_settings().api_v1_prefix}/auth/login",
    auto_error=False,
)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    session: DbSession,
    token: Annotated[str | None, Depends(bearer_scheme)],
) -> User:
    """Resolve the bearer token to a user row.

    The role is read from the database rather than from a token claim, so
    demoting an admin takes effect on the next request instead of when the
    token expires.
    """

    if not token:
        raise AuthenticationError("Not authenticated", headers=WWW_AUTHENTICATE)

    payload = decode_access_token(token)
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError(
            "Invalid or expired token", headers=WWW_AUTHENTICATE
        ) from exc

    user = session.get(User, user_id)
    if user is None:
        # The token is valid but the account is gone.
        raise AuthenticationError(
            "Invalid or expired token", headers=WWW_AUTHENTICATE
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_admin(current_user: CurrentUser) -> User:
    """Reject authenticated non-admins with 403.

    Missing or broken credentials still produce 401 from ``get_current_user``,
    which keeps the two failure modes distinguishable: 401 means "identify
    yourself", 403 means "your account is known and still not allowed".
    """

    if current_user.role != UserRole.ADMIN:
        raise PermissionDeniedError("Admin privileges required")
    return current_user


AdminUser = Annotated[User, Depends(require_admin)]
