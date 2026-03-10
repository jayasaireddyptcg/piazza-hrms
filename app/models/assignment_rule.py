"""
Task Assignment Models — Auto-routing configuration.

Two layers:
  1. OnboardingTaskDefinition — tasks baked into an onboarding template
     with per-task assignment overrides (assignee or role).
  2. TaskAssignmentRule — global rules that match by category/context
     and assign to a role, specific person, or the employee's manager.

Resolution priority: template override > global rule > manager > unassigned
"""
import enum
import uuid

from sqlalchemy import Boolean, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AssignmentStrategy(str, enum.Enum):
    SPECIFIC_EMPLOYEE = "SPECIFIC_EMPLOYEE"
    ROLE = "ROLE"
    MANAGER = "MANAGER"
    UNASSIGNED = "UNASSIGNED"


class TaskAssignmentRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """
    Global rule: "When an ACCESS task is created during ONBOARDING, assign to IT role."
    Rules are evaluated in priority order (higher = first). First match wins.
    """
    __tablename__ = "task_assignment_rules"

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)

    # Match conditions (all non-null must match)
    task_category: Mapped[str | None] = mapped_column(String(50))
    task_context: Mapped[str | None] = mapped_column(String(50))

    # Assignment target
    strategy: Mapped[AssignmentStrategy] = mapped_column(
        Enum(AssignmentStrategy), default=AssignmentStrategy.ROLE
    )
    target_employee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL")
    )
    target_role: Mapped[str | None] = mapped_column(String(50))
    due_date_offset_days: Mapped[int | None] = mapped_column(Integer)

    target_employee: Mapped["Employee | None"] = relationship(foreign_keys=[target_employee_id])


class OnboardingTaskDefinition(Base, UUIDPrimaryKeyMixin):
    """
    A task to auto-create when onboarding starts from this template.
    Can override global rules with a direct assignee or role.
    """
    __tablename__ = "onboarding_task_definitions"

    template_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("onboarding_templates.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50), default="CUSTOM")
    priority: Mapped[str] = mapped_column(String(20), default="MEDIUM")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    # Assignment override (takes precedence over global rules)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id", ondelete="SET NULL")
    )
    assign_to_role: Mapped[str | None] = mapped_column(String(50))
    assign_to_manager: Mapped[bool] = mapped_column(Boolean, default=False)

    # Due date offset from employee.start_date (days)
    due_date_offset_days: Mapped[int | None] = mapped_column(Integer)

    template: Mapped["OnboardingTemplate"] = relationship(back_populates="task_definitions")
    assignee: Mapped["Employee | None"] = relationship(foreign_keys=[assignee_id])
