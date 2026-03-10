"""Onboarding models — templates + active onboarding tracking."""
import enum
import uuid

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


# ── Templates ────────────────────────────────────────────

class OnboardingTemplate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "onboarding_templates"

    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)

    phases: Mapped[list["OnboardingTemplatePhase"]] = relationship(
        back_populates="template", cascade="all, delete-orphan", order_by="OnboardingTemplatePhase.sort_order"
    )
    task_definitions: Mapped[list["OnboardingTaskDefinition"]] = relationship(
        back_populates="template", cascade="all, delete-orphan",
        order_by="OnboardingTaskDefinition.sort_order"
    )


class OnboardingTemplatePhase(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "onboarding_template_phases"

    template_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("onboarding_templates.id", ondelete="CASCADE"))
    phase_num: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    icon: Mapped[str | None] = mapped_column(String(50))
    color: Mapped[str | None] = mapped_column(String(20))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    template: Mapped[OnboardingTemplate] = relationship(back_populates="phases")
    items: Mapped[list["OnboardingTemplateItem"]] = relationship(
        back_populates="phase", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("template_id", "phase_num"),)


class OnboardingTemplateItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "onboarding_template_items"

    phase_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("onboarding_template_phases.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(100))

    phase: Mapped[OnboardingTemplatePhase] = relationship(back_populates="items")


# ── Active Onboarding ────────────────────────────────────

class OnboardingStatus(str, enum.Enum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class Onboarding(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "onboardings"

    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[OnboardingStatus] = mapped_column(
        Enum(OnboardingStatus), default=OnboardingStatus.NOT_STARTED
    )
    start_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    end_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    employee: Mapped["Employee"] = relationship(back_populates="onboarding")
    phases: Mapped[list["OnboardingPhase"]] = relationship(
        back_populates="onboarding", cascade="all, delete-orphan", order_by="OnboardingPhase.phase_num"
    )


class OnboardingPhase(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "onboarding_phases"

    onboarding_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("onboardings.id", ondelete="CASCADE")
    )
    phase_num: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    icon: Mapped[str | None] = mapped_column(String(50))
    color: Mapped[str | None] = mapped_column(String(20))
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    onboarding: Mapped[Onboarding] = relationship(back_populates="phases")
    items: Mapped[list["OnboardingItem"]] = relationship(
        back_populates="phase", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("onboarding_id", "phase_num"),)


class OnboardingItem(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "onboarding_items"

    phase_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("onboarding_phases.id", ondelete="CASCADE")
    )
    label: Mapped[str] = mapped_column(String(300))
    is_done: Mapped[bool] = mapped_column(Boolean, default=False)
    completed_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    phase: Mapped[OnboardingPhase] = relationship(back_populates="items")
