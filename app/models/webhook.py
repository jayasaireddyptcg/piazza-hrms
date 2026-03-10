"""
Webhook models — external event subscriptions and delivery tracking.

Webhook flow:
  1. Admin creates a WebhookEndpoint for a URL, selects event patterns
  2. When matching event fires, WebhookDispatcher creates a WebhookDelivery
  3. Dispatcher sends HMAC-signed POST, records response
  4. Failed deliveries are retried with exponential backoff
"""
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class WebhookEndpoint(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """A registered webhook subscription."""
    __tablename__ = "webhook_endpoints"

    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000))
    secret: Mapped[str] = mapped_column(String(255))  # HMAC signing secret per endpoint
    description: Mapped[str | None] = mapped_column(String(500))

    # Event patterns this endpoint subscribes to (glob supported)
    # Stored as comma-separated: "employee.*,onboarding.completed,task.*"
    event_patterns: Mapped[str] = mapped_column(Text)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    headers: Mapped[str | None] = mapped_column(Text)  # JSON: custom headers to include

    # Stats
    last_triggered_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    failure_count: Mapped[int] = mapped_column(Integer, default=0)

    deliveries: Mapped[list["WebhookDelivery"]] = relationship(
        back_populates="endpoint", cascade="all, delete-orphan"
    )

    @property
    def patterns_list(self) -> list[str]:
        return [p.strip() for p in self.event_patterns.split(",") if p.strip()]


class DeliveryStatus(str, enum.Enum):
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    RETRYING = "RETRYING"


class WebhookDelivery(Base, UUIDPrimaryKeyMixin):
    """Record of a single webhook delivery attempt."""
    __tablename__ = "webhook_deliveries"

    endpoint_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("webhook_endpoints.id", ondelete="CASCADE"), index=True
    )
    event_name: Mapped[str] = mapped_column(String(100))
    payload: Mapped[str] = mapped_column(Text)  # JSON payload sent
    status: Mapped[DeliveryStatus] = mapped_column(Enum(DeliveryStatus), default=DeliveryStatus.PENDING)

    # Response tracking
    response_status: Mapped[int | None] = mapped_column(Integer)
    response_body: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(String(1000))

    # Retry tracking
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    next_retry_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[str] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())
    delivered_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    endpoint: Mapped[WebhookEndpoint] = relationship(back_populates="deliveries")
