"""Turn every exception into one JSON error shape.

Response contract::

    {"code": "NOT_FOUND", "message": "Task not found", "details": null}

Only failures are wrapped; successful responses keep returning the plain
resource payload, so clients do not have to unwrap a success envelope.

Nothing here echoes stack traces, SQL statements, request bodies or raw
validation input, which keeps SQLite paths, table names and secrets out of
client-visible responses.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError

logger = logging.getLogger(__name__)

# Maps HTTP status codes raised by Starlette/FastAPI itself (unknown route,
# wrong method, ...) to the machine-readable codes used by our own errors.
_HTTP_STATUS_CODES = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "UNAUTHORIZED",
    status.HTTP_403_FORBIDDEN: "FORBIDDEN",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_405_METHOD_NOT_ALLOWED: "METHOD_NOT_ALLOWED",
    status.HTTP_409_CONFLICT: "CONFLICT",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "UNSUPPORTED_MEDIA_TYPE",
    status.HTTP_422_UNPROCESSABLE_ENTITY: "VALIDATION_ERROR",
    status.HTTP_429_TOO_MANY_REQUESTS: "TOO_MANY_REQUESTS",
}

_HTTP_MESSAGES = {
    status.HTTP_404_NOT_FOUND: "Resource not found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "Method not allowed",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "Unsupported media type",
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build the single error payload used by all handlers."""

    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "details": details},
        headers=headers,
    )


def _format_field(location: tuple[str | int, ...]) -> str:
    """Turn ``("body", "email")`` into ``body.email`` for readable messages."""

    return ".".join(str(part) for part in location) or "request"


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Handle the expected business errors raised by services."""

    if exc.status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:
        # A 5xx AppError means our own bug or an unavailable dependency.
        logger.error(
            "Application error on %s %s: %s",
            request.method,
            request.url.path,
            exc.message,
            exc_info=exc,
        )

    return error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        headers=exc.headers,
    )


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Reshape FastAPI's 422 body into the shared contract.

    Only the field location, a human message and the error type are kept. The
    offending value is intentionally dropped: echoing it back would reflect
    untrusted input into responses and could leak secrets from request bodies.
    """

    details = [
        {
            "field": _format_field(tuple(error.get("loc", ()))),
            "message": error.get("msg", "Invalid value"),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]
    return error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        code="VALIDATION_ERROR",
        message="Request validation failed",
        details=details,
    )


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Handle framework-raised HTTP errors (unknown route, wrong method, ...)."""

    if isinstance(exc.detail, str):
        message = exc.detail
        details = None
    else:
        # ``detail`` is not always a string; expose it as details instead of
        # forcing it into the message field.
        message = _HTTP_MESSAGES.get(exc.status_code, "Request failed")
        details = exc.detail

    return error_response(
        status_code=exc.status_code,
        code=_HTTP_STATUS_CODES.get(exc.status_code, "HTTP_ERROR"),
        message=message,
        details=details,
        # Preserve headers such as ``Allow`` on 405 and ``WWW-Authenticate`` on 401.
        headers=dict(exc.headers) if exc.headers else None,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Last-resort handler: log the traceback, return an opaque 500 body."""

    logger.error(
        "Unhandled exception on %s %s",
        request.method,
        request.url.path,
        exc_info=exc,
    )
    return error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_ERROR",
        message="Internal server error",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all handlers to the application.

    Registration order does not matter: Starlette looks handlers up by the
    exception's MRO, so ``AppError`` subclasses never fall through to the
    generic ``Exception`` handler.
    """

    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
