"""Email models — templates and delivery log."""
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class EmailStatus(str, enum.Enum):
    QUEUED = "QUEUED"
    SENT = "SENT"
    FAILED = "FAILED"


class EmailTemplate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "email_templates"

    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    subject_template: Mapped[str] = mapped_column(String(500))
    body_template: Mapped[str] = mapped_column(Text)
    default_to: Mapped[str | None] = mapped_column(String(500))
    default_cc: Mapped[str | None] = mapped_column(String(500))
    event_trigger: Mapped[str | None] = mapped_column(String(100), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(Text)


class EmailLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "email_log"

    template_name: Mapped[str] = mapped_column(String(100), index=True)
    to_addresses: Mapped[str] = mapped_column(String(500))
    cc_addresses: Mapped[str | None] = mapped_column(String(500))
    subject: Mapped[str] = mapped_column(String(500))
    body_preview: Mapped[str | None] = mapped_column(Text)
    status: Mapped[EmailStatus] = mapped_column(Enum(EmailStatus), default=EmailStatus.QUEUED)
    error_message: Mapped[str | None] = mapped_column(Text)
    graph_message_id: Mapped[str | None] = mapped_column(String(255))
    employee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    triggered_by_event: Mapped[str | None] = mapped_column(String(100))
    sent_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
