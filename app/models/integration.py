"""
Integration credentials — encrypted storage for external service API keys.
Supports: Microsoft 365, Slack, Jira, custom integrations.
"""
import enum

from sqlalchemy import Boolean, DateTime, Enum, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class IntegrationType(str, enum.Enum):
    MICROSOFT_365 = "MICROSOFT_365"
    SLACK = "SLACK"
    JIRA = "JIRA"
    GOOGLE_WORKSPACE = "GOOGLE_WORKSPACE"
    BAMBOOHR = "BAMBOOHR"
    WORKDAY = "WORKDAY"
    CUSTOM = "CUSTOM"


class IntegrationStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ERROR = "ERROR"


class Integration(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "integrations"

    name: Mapped[str] = mapped_column(String(200))
    type: Mapped[IntegrationType] = mapped_column(Enum(IntegrationType))
    status: Mapped[IntegrationStatus] = mapped_column(
        Enum(IntegrationStatus), default=IntegrationStatus.INACTIVE
    )
    description: Mapped[str | None] = mapped_column(String(500))

    # Encrypted credentials blob (AES-256-GCM encrypted JSON)
    credentials_encrypted: Mapped[str | None] = mapped_column(Text)

    # Non-sensitive config
    config: Mapped[str | None] = mapped_column(Text)  # JSON: base_url, scopes, etc.

    is_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_sync_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(1000))
