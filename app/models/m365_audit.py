"""M365 Audit Log — tracks every Graph API action for compliance."""
import enum
import uuid

from sqlalchemy import Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class M365Action(str, enum.Enum):
    ACCOUNT_CREATED = "ACCOUNT_CREATED"
    ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
    LICENSE_ASSIGNED = "LICENSE_ASSIGNED"
    LICENSE_FAILED = "LICENSE_FAILED"
    LICENSE_REMOVED = "LICENSE_REMOVED"
    GROUPS_ADDED = "GROUPS_ADDED"
    GROUPS_REMOVED = "GROUPS_REMOVED"
    SESSIONS_REVOKED = "SESSIONS_REVOKED"
    PROFILE_SYNCED = "PROFILE_SYNCED"
    MAILBOX_CONVERTED = "MAILBOX_CONVERTED"
    MANAGER_SET = "MANAGER_SET"


class M365AuditStatus(str, enum.Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class M365AuditLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "m365_audit_log"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), index=True)
    action: Mapped[M365Action] = mapped_column(Enum(M365Action), index=True)
    status: Mapped[M365AuditStatus] = mapped_column(Enum(M365AuditStatus))
    details: Mapped[dict | None] = mapped_column(JSONB)
    graph_request_id: Mapped[str | None] = mapped_column(String(255))
    error_message: Mapped[str | None] = mapped_column(Text)
