"""Application settings loaded from environment variables."""

import ipaddress
import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Legacy placeholder from older .env.example files. Treated the same as an empty value.
DEFAULT_JWT_SECRET = "change-me-in-local-dev-32bytes-min"


@lru_cache
def ephemeral_jwt_secret() -> str:
    """Random signing key generated once per process (sessions reset on restart)."""
    return secrets.token_urlsafe(48)


class Settings(BaseSettings):
    """Runtime settings for the ERISA Recovery Mini Claims CRM."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ERISA Recovery Mini Claims CRM"
    database_url: str = "sqlite:///./erisa_crm.db"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # IANA zone the business runs in. "Today" and appeal deadlines use this zone, not UTC.
    business_tz: str = "America/Chicago"

    # Empty (or the old placeholder) means "generate a random per-process key".
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    cookie_name: str = "erisa_access_token"
    cookie_secure: bool = False

    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    llm_timeout_seconds: float = 120.0

    # Optional zero-data-retention (ZDR) hosted OpenAI-compatible endpoint.
    # Base URL is the /v1 root (POST {base}/chat/completions), same convention as LLM_BASE_URL.
    llm_zdr_base_url: str = ""
    llm_zdr_api_key: str = ""
    llm_zdr_model: str = ""

    max_upload_file_bytes: int = 10 * 1024 * 1024
    cors_origins: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

    # Communications (click-to-call / SMS). "stub" never touches the network.
    comms_provider: str = "stub"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_e164: str = ""
    public_base_url: str = "http://127.0.0.1:8000"

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("business_tz")
    @classmethod
    def _valid_business_tz(cls, value: str) -> str:
        name = value.strip()
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValueError(
                f"BUSINESS_TZ {value!r} is not a known IANA time zone (e.g. America/Chicago)"
            ) from exc
        return name

    @model_validator(mode="after")
    def _fill_jwt_secret(self) -> "Settings":
        if not self.jwt_secret_key.strip() or self.jwt_secret_key == DEFAULT_JWT_SECRET:
            self.jwt_secret_key = ephemeral_jwt_secret()
        return self

    @property
    def llm_configured(self) -> bool:
        """Return True when LLM base URL and model are configured."""
        return bool(self.llm_base_url.strip() and self.llm_model.strip())

    @property
    def zdr_configured(self) -> bool:
        """True when the ZDR hosted endpoint can actually be called.

        Requires base URL, model, and API key. The base URL must be https://, or
        http:// only on a loopback host (a local ZDR proxy), so the bearer key and
        allowlisted ledger facts never cross the network in plaintext.
        """
        base = self.llm_zdr_base_url.strip()
        if not (base and self.llm_zdr_model.strip() and self.llm_zdr_api_key.strip()):
            return False
        try:
            parsed = urlparse(base)
        except ValueError:
            return False
        host = (parsed.hostname or "").lower()
        if not host:
            return False
        if parsed.scheme == "https":
            return True
        if parsed.scheme == "http":
            if host == "localhost":
                return True
            try:
                return ipaddress.ip_address(host).is_loopback
            except ValueError:
                return False
        return False


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def check_jwt_secret(settings: Settings) -> None:
    """Warn when the signing key was generated for this process.

    A blank JWT_SECRET_KEY (or the old placeholder) is replaced by a random key at
    settings load. That is safe, but every session is invalidated on restart and
    separate worker processes will not accept each other's cookies.
    """
    if settings.jwt_secret_key == ephemeral_jwt_secret():
        logger.warning(
            "JWT_SECRET_KEY is not set; generated a random per-process signing key. "
            "Sessions reset on restart. Set a persistent value for anything beyond a local demo."
        )


def resolve_repo_data_dir() -> Path:
    """Locate default sample data directory relative to backend or repo root."""
    candidates = [Path("data"), Path("../data")]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return Path("data")
