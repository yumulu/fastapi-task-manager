"""Domain exceptions raised by services and dependencies.

Business code raises these instead of ``HTTPException`` so that HTTP details
(status code, headers) stay in one place and the domain logic does not import
web-layer objects. ``app.core.error_handlers`` turns them into JSON responses.
"""

from typing import Any


class AppError(Exception):
    """Base class for expected, client-visible business errors.

    A subclass normally only overrides ``status_code``, ``code`` and
    ``default_message``; call sites supply a specific message and, when needed,
    structured ``details``.
    """

    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    default_message: str = "Internal server error"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: Any = None,
        code: str | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        # Instance attributes shadow the class defaults, so a call site can
        # refine the error without defining a new subclass.
        self.code = code or type(self).code
        self.status_code = status_code or type(self).status_code
        self.headers = headers
        super().__init__(self.message)


class BadRequestError(AppError):
    """The request is syntactically valid JSON but semantically unusable."""

    status_code = 400
    code = "BAD_REQUEST"
    default_message = "Bad request"


class AuthenticationError(AppError):
    """No valid credentials were supplied."""

    status_code = 401
    code = "UNAUTHORIZED"
    default_message = "Authentication required"


class PermissionDeniedError(AppError):
    """Credentials are valid but the caller is not allowed to do this."""

    status_code = 403
    code = "FORBIDDEN"
    default_message = "You do not have permission to perform this action"


class NotFoundError(AppError):
    """The requested resource does not exist *or* is not visible to the caller.

    Ownership checks deliberately raise this instead of ``PermissionDeniedError``
    so that a normal user cannot probe whether another user's task exists.
    """

    status_code = 404
    code = "NOT_FOUND"
    default_message = "Resource not found"


class ConflictError(AppError):
    """The request conflicts with the current state of the resource."""

    status_code = 409
    code = "CONFLICT"
    default_message = "Resource conflict"
