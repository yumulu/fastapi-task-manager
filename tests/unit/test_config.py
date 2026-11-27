import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_JWT_SECRET, Settings


def test_development_allows_placeholder_secret() -> None:
    assert Settings(environment="development").jwt_secret_key == DEFAULT_JWT_SECRET


def test_production_rejects_placeholder_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production")


def test_production_accepts_explicit_secret() -> None:
    settings = Settings(environment="production", jwt_secret_key="a-real-private-secret")

    assert settings.jwt_secret_key == "a-real-private-secret"
