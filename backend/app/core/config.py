"""Application settings loaded from environment variables."""

import ipaddress
import logging
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Placeholder shipped in .env.example. Fine for a laptop demo, never for a real deployment.
DEFAULT_JWT_SECRET = "change-me-in-local-dev-32bytes-min"


class Settings(BaseSettings):
    """Runtime settings for the ERISA Recovery Mini Claims CRM."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ERISA Recovery Mini Claims CRM"
    database_url: str = "sqlite:///./erisa_crm.db"

    jwt_secret_key: str = DEFAULT_JWT_SECRET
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
    """Refuse the placeholder signing key on secure deployments; warn in local dev.

    Anyone who knows the placeholder can forge a session cookie, so a deployment
    that sets COOKIE_SECURE=true (served over HTTPS) must not start with it.
    """
    if settings.jwt_secret_key != DEFAULT_JWT_SECRET:
        return
    if settings.cookie_secure:
        raise RuntimeError(
            "JWT_SECRET_KEY is still the .env.example placeholder. Set a random value "
            "(python -c \"import secrets; print(secrets.token_urlsafe(48))\") "
            "before running with COOKIE_SECURE=true."
        )
    logger.warning(
        "JWT_SECRET_KEY is the .env.example placeholder. Acceptable for local demo only; "
        "set a random value before exposing this API."
    )


def resolve_repo_data_dir() -> Path:
    """Locate default sample data directory relative to backend or repo root."""
    candidates = [Path("data"), Path("../data")]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return Path("data")
