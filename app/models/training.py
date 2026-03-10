"""Training modules and employee completion tracking."""
import uuid

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class TrainingModule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "training_modules"

    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(String(50))  # e.g. video, document, quiz
    duration: Mapped[int | None] = mapped_column(Integer)  # minutes
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    completions: Mapped[list["TrainingCompletion"]] = relationship(back_populates="module")


class TrainingCompletion(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "training_completions"

    module_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("training_modules.id"))
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    started_at: Mapped[str] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[int | None] = mapped_column(Integer)

    module: Mapped[TrainingModule] = relationship(back_populates="completions")
    employee: Mapped["Employee"] = relationship(back_populates="training_completions")

    __table_args__ = (UniqueConstraint("module_id", "employee_id"),)
