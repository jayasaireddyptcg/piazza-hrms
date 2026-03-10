"""Offboarding models — 3-lane kanban with checklist items."""
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class OffboardingStatus(str, enum.Enum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class OffboardingLane(str, enum.Enum):
    ACCESS_REVOCATION = "ACCESS_REVOCATION"
    DEVICE_RETURN = "DEVICE_RETURN"
    HR_ADMIN = "HR_ADMIN"


class Offboarding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "offboardings"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[OffboardingStatus] = mapped_column(
        Enum(OffboardingStatus), default=OffboardingStatus.NOT_STARTED
    )
    initiated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_working_day: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    start_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    employee: Mapped["Employee"] = relationship(back_populates="offboarding")
    items: Mapped[list["OffboardingItem"]] = relationship(
        back_populates="offboarding", cascade="all, delete-orphan", order_by="OffboardingItem.sort_order"
    )


class OffboardingItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "offboarding_items"

    offboarding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("offboardings.id", ondelete="CASCADE")
    )
    lane: Mapped[OffboardingLane] = mapped_column(Enum(OffboardingLane))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(String(500))
    deadline: Mapped[str | None] = mapped_column(String(100))
    is_done: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    offboarding: Mapped[Offboarding] = relationship(back_populates="items")
