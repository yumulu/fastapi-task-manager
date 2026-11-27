from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholder that makes an unconfigured deployment obvious instead of silently
# signing tokens with a secret anyone can read from the repository.
DEFAULT_JWT_SECRET = "change-me-in-production"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "FastAPI Task Manager"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./task_manager.db"

    # Auth
    jwt_secret_key: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    @model_validator(mode="after")
    def _reject_default_secret_outside_development(self) -> "Settings":
        """Fail fast: a non-development process must not use the placeholder key."""

        if (
            self.environment != "development"
            and self.jwt_secret_key == DEFAULT_JWT_SECRET
        ):
            raise ValueError(
                "JWT_SECRET_KEY must be private and non-default when "
                "ENVIRONMENT is not 'development'"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Reuse one immutable-by-convention settings object per process."""

    return Settings()
