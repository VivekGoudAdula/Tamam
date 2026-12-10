"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    """Environment-driven settings for the Tamam backend."""

    mongodb_uri: str = ""
    db_name: str = "marhaba_ops"
    frontend_origin: str = "http://localhost:5173"
    groq_api_key: str = ""
    model_orchestrator: str = "openai/gpt-oss-120b"
    model_fast: str = "openai/gpt-oss-20b"
    eval_enabled: bool = False
    demo_login_enabled: bool = False
    jwt_secret: str = ""
    jwt_expire_hours: int = 8
    seed_password: str = ""
    superadmin_email: str = ""
    superadmin_password: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = "no-reply@tamam.hotel"
    app_base_url: str = "http://localhost:5173"
    cashfree_app_id: str = ""
    cashfree_secret_key: str = ""
    cashfree_env: str = "sandbox"
    cashfree_api_version: str = "2025-01-01"

    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def allowed_origins(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
