"""
AssetCore HRMS - Configuration
All settings from environment variables with sensible defaults.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── App ──────────────────────────────────────────────
    APP_NAME: str = "AssetCore HRMS"
    APP_VERSION: str = "2.0.0"
    DEBUG: bool = False
    ENVIRONMENT: str = "development"  # development | staging | production
    API_PREFIX: str = "/api/v1"
    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # ── Database ─────────────────────────────────────────
    DATABASE_URL: str = "postgresql+asyncpg://assetcore:assetcore@localhost:5432/assetcore"
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_RECYCLE: int = 3600
    DB_ECHO: bool = False

    # ── Auth / JWT ───────────────────────────────────────
    JWT_SECRET_KEY: str = "CHANGE-ME-IN-PRODUCTION-use-openssl-rand-hex-64"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # ── Microsoft 365 ────────────────────────────────────
    M365_TENANT_ID: str = ""
    M365_CLIENT_ID: str = ""
    M365_CLIENT_SECRET: str = ""
    M365_DOMAIN: str = ""
    M365_LICENSE_SKU_ID: str = ""
    M365_DEFAULT_GROUPS: str = ""  # Comma-separated group names
    M365_USAGE_LOCATION: str = "US"
    M365_CONVERT_MAILBOX_ON_OFFBOARD: bool = False

    # ── Email (Graph API) ────────────────────────────────
    EMAIL_SENDER: str = ""  # Shared mailbox or service account UPN
    EMAIL_HR_NOTIFY: str = ""  # HR notification recipient
    EMAIL_IT_NOTIFY: str = ""  # IT notification recipient

    # ── Slack ────────────────────────────────────────────
    SLACK_BOT_TOKEN: str = ""
    SLACK_SIGNING_SECRET: str = ""

    # ── Webhook Engine ───────────────────────────────────
    WEBHOOK_SECRET_KEY: str = "CHANGE-ME-webhook-signing-key"
    WEBHOOK_TIMEOUT_SECONDS: int = 10
    WEBHOOK_MAX_RETRIES: int = 3
    WEBHOOK_RETRY_DELAY_SECONDS: int = 60

    # ── Rate Limiting ────────────────────────────────────
    RATE_LIMIT_PER_MINUTE: int = 120

    @property
    def m365_enabled(self) -> bool:
        return all([self.M365_TENANT_ID, self.M365_CLIENT_ID, self.M365_CLIENT_SECRET])

    @property
    def email_enabled(self) -> bool:
        return self.m365_enabled and bool(self.EMAIL_SENDER)

    @property
    def slack_enabled(self) -> bool:
        return bool(self.SLACK_BOT_TOKEN)

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "case_sensitive": True}


@lru_cache
def get_settings() -> Settings:
    return Settings()
