"""Task model — provisioning, ad-hoc, and lifecycle tasks."""
import enum
import uuid

from sqlalchemy import DateTime, Enum, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TaskCategory(str, enum.Enum):
    LICENSE = "LICENSE"
    ACCESS = "ACCESS"
    EQUIPMENT = "EQUIPMENT"
    TRAINING = "TRAINING"
    CUSTOM = "CUSTOM"


class TaskPriority(str, enum.Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class TaskStatus(str, enum.Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    DONE = "DONE"


class TaskContext(str, enum.Enum):
    ONBOARDING = "ONBOARDING"
    OFFBOARDING = "OFFBOARDING"
    AD_HOC = "AD_HOC"
    TRANSFER = "TRANSFER"


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "tasks"

    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[TaskCategory] = mapped_column(Enum(TaskCategory), default=TaskCategory.CUSTOM)
    priority: Mapped[TaskPriority] = mapped_column(Enum(TaskPriority), default=TaskPriority.MEDIUM)
    status: Mapped[TaskStatus] = mapped_column(Enum(TaskStatus), default=TaskStatus.PENDING, index=True)
    context: Mapped[TaskContext] = mapped_column(Enum(TaskContext), default=TaskContext.AD_HOC)
    due_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    blocked_reason: Mapped[str | None] = mapped_column(String(500))

    employee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    employee: Mapped["Employee | None"] = relationship(back_populates="tasks", foreign_keys=[employee_id])

    assignee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    assignee: Mapped["Employee | None"] = relationship(back_populates="assigned_tasks", foreign_keys=[assignee_id])

    completed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
