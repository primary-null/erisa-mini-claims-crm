"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the ERISA Recovery Mini Claims CRM."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ERISA Recovery Mini Claims CRM"
    database_url: str = "sqlite:///./erisa_crm.db"

    jwt_secret_key: str = "dev-only-change-me-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    cookie_name: str = "erisa_access_token"
    cookie_secure: bool = False

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 15.0

    max_upload_file_bytes: int = 10 * 1024 * 1024
    cors_origins: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

    @property
    def llm_configured(self) -> bool:
        """Return True when LLM base URL and model are configured."""
        return bool(self.llm_base_url.strip() and self.llm_model.strip())


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def resolve_repo_data_dir() -> Path:
    """Locate default sample data directory relative to backend or repo root."""
    candidates = [Path("data"), Path("../data")]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return Path("data")
