"""Password hashing and JWT helpers.

Kept free of database and HTTP concerns so the primitives can be unit tested
and reused by the CLI.
"""

from datetime import datetime, timedelta, timezone

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError

# Argon2id via pwdlib; the hash string carries its own parameters, so the cost
# can be raised later without invalidating existing passwords.
_password_hasher = PasswordHash.recommended()

# Sent on every 401 so clients know which scheme to use.
WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}

TOKEN_TYPE = "access"


def hash_password(password: str) -> str:
    """Hash a plaintext password with the recommended algorithm."""

    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Check a password against a stored hash.

    A malformed or truncated hash raises inside pwdlib; treat that as a failed
    login instead of a 500, so a corrupted row cannot break the endpoint.
    """

    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def create_access_token(
    subject: str | int, *, expires_delta: timedelta | None = None
) -> tuple[str, int]:
    """Return ``(token, expires_in_seconds)`` for the given subject.

    ``sub`` is the user id as a string because the JWT spec requires a string
    claim. ``expires_delta`` exists so tests can mint already-expired tokens.
    """

    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_in = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.access_token_expire_minutes)
    )
    expires_at = now + expires_in

    payload = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "type": TOKEN_TYPE,
    }
    token = jwt.encode(
        payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm
    )
    return token, int(expires_in.total_seconds())


def decode_access_token(token: str) -> dict:
    """Validate signature, expiry and required claims.

    Any failure becomes ``AuthenticationError`` (401) so callers never have to
    distinguish between "malformed", "expired" and "wrong key".
    """

    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            # Passing the algorithm list explicitly blocks "alg: none" and
            # algorithm-confusion attacks.
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub"]},
        )
    except InvalidTokenError as exc:
        raise AuthenticationError(
            "Invalid or expired token", headers=WWW_AUTHENTICATE
        ) from exc

    if payload.get("type") != TOKEN_TYPE:
        raise AuthenticationError(
            "Invalid or expired token", headers=WWW_AUTHENTICATE
        )
    return payload
