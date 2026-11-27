from datetime import timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_is_hashed_not_stored_in_plaintext() -> None:
    password = "password123"
    password_hash = hash_password(password)

    assert password not in password_hash
    assert password_hash.startswith("$argon2")
    assert verify_password(password, password_hash) is True


def test_same_password_produces_different_hashes() -> None:
    # Argon2 uses a random salt per hash, so two hashes never match.
    assert hash_password("password123") != hash_password("password123")


def test_verify_password_rejects_wrong_password() -> None:
    assert verify_password("wrong-password", hash_password("password123")) is False


def test_verify_password_treats_corrupted_hash_as_failure() -> None:
    # A truncated row must not turn a login attempt into a 500.
    assert verify_password("password123", "not-a-valid-hash") is False


def test_access_token_roundtrip_carries_subject() -> None:
    token, expires_in = create_access_token(42)
    payload = decode_access_token(token)

    assert payload["sub"] == "42"
    assert payload["type"] == "access"
    assert expires_in == get_settings().access_token_expire_minutes * 60


def test_expired_token_is_rejected() -> None:
    token, _ = create_access_token(1, expires_delta=timedelta(seconds=-1))

    with pytest.raises(AuthenticationError) as excinfo:
        decode_access_token(token)
    assert excinfo.value.status_code == 401


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = jwt.encode({"sub": "1", "iat": 0, "exp": 9999999999, "type": "access"},
                        "another-secret", algorithm="HS256")

    with pytest.raises(AuthenticationError):
        decode_access_token(forged)


def test_token_without_required_claims_is_rejected() -> None:
    settings = get_settings()
    incomplete = jwt.encode({"sub": "1"}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)

    with pytest.raises(AuthenticationError):
        decode_access_token(incomplete)


def test_refresh_style_token_cannot_be_used_as_access_token() -> None:
    settings = get_settings()
    wrong_type = jwt.encode(
        {"sub": "1", "iat": 0, "exp": 9999999999, "type": "refresh"},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )

    with pytest.raises(AuthenticationError):
        decode_access_token(wrong_type)
