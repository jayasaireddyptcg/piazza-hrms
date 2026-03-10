"""Employee model — central entity of the HRMS."""
import enum
import uuid

from sqlalchemy import Boolean, Date, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class M365LicenseStatus(str, enum.Enum):
    NONE = "NONE"
    ASSIGNED = "ASSIGNED"
    PENDING = "PENDING"
    FAILED = "FAILED"


class M365ProvisionStatus(str, enum.Enum):
    """Overall provisioning pipeline status."""
    IDLE = "IDLE"
    PROVISIONING = "PROVISIONING"
    COMPLETED = "COMPLETED"
    STALLED = "STALLED"
    RESUMING = "RESUMING"
    DEPROVISIONING = "DEPROVISIONING"
    DEPROVISIONED = "DEPROVISIONED"


class EmployeeStatus(str, enum.Enum):
    PRE_BOARDING = "PRE_BOARDING"
    ONBOARDING = "ONBOARDING"
    ACTIVE = "ACTIVE"
    ON_LEAVE = "ON_LEAVE"
    OFFBOARDING = "OFFBOARDING"
    OFFBOARDED = "OFFBOARDED"
    ARCHIVED = "ARCHIVED"


class Employee(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "employees"

    employee_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(20))
    date_of_birth: Mapped[str | None] = mapped_column(Date)
    hire_date: Mapped[str] = mapped_column(Date)
    start_date: Mapped[str | None] = mapped_column(Date)
    last_working_day: Mapped[str | None] = mapped_column(Date)
    job_title: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[EmployeeStatus] = mapped_column(
        Enum(EmployeeStatus), default=EmployeeStatus.PRE_BOARDING, index=True
    )

    # ── Microsoft 365 / Entra ID ──────────────────────────
    entra_user_id: Mapped[str | None] = mapped_column(String(128), index=True)
    entra_upn: Mapped[str | None] = mapped_column(String(255))
    entra_account_enabled: Mapped[bool | None] = mapped_column(Boolean)
    m365_license_status: Mapped[M365LicenseStatus] = mapped_column(
        Enum(M365LicenseStatus), default=M365LicenseStatus.NONE
    )
    m365_license_sku: Mapped[str | None] = mapped_column(String(100))

    # Pipeline state machine
    m365_provision_status: Mapped[M365ProvisionStatus] = mapped_column(
        Enum(M365ProvisionStatus), default=M365ProvisionStatus.IDLE, index=True
    )
    m365_provision_steps: Mapped[dict | None] = mapped_column(JSONB)
    m365_provision_error: Mapped[str | None] = mapped_column(Text)
    m365_provision_retries: Mapped[int] = mapped_column(Integer, default=0)

    # Concurrency lock — prevents double-resume from simultaneous page loads
    m365_provision_locked_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    # Cached Entra data (refreshed on every page load via live fetch)
    entra_profile: Mapped[dict | None] = mapped_column(JSONB)
    entra_groups: Mapped[list | None] = mapped_column(JSONB)
    entra_devices: Mapped[list | None] = mapped_column(JSONB)
    entra_sign_in: Mapped[dict | None] = mapped_column(JSONB)
    entra_last_synced_at: Mapped[str | None] = mapped_column(DateTime(timezone=True))

    # ── Department ────────────────────────────────────────
    department_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("departments.id"))
    department: Mapped["Department"] = relationship(back_populates="employees")

    # ── Manager (self-referential) ────────────────────────
    manager_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    manager: Mapped["Employee | None"] = relationship(
        "Employee", remote_side="Employee.id", foreign_keys=[manager_id], uselist=False
    )
    reports: Mapped[list["Employee"]] = relationship(
        "Employee", back_populates="manager", foreign_keys=[manager_id]
    )

    # ── User account link ─────────────────────────────────
    user: Mapped["User | None"] = relationship(
        "User", back_populates="employee", foreign_keys="User.employee_id", uselist=False
    )

    # ── Address ───────────────────────────────────────────
    address: Mapped[str | None] = mapped_column(String(500))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    zip_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(100))

    # ── Emergency contact ─────────────────────────────────
    emergency_name: Mapped[str | None] = mapped_column(String(200))
    emergency_phone: Mapped[str | None] = mapped_column(String(20))

    # ── Relations ─────────────────────────────────────────
    onboarding: Mapped["Onboarding | None"] = relationship(back_populates="employee", uselist=False)
    offboarding: Mapped["Offboarding | None"] = relationship(back_populates="employee", uselist=False)
    tasks: Mapped[list["Task"]] = relationship(back_populates="employee", foreign_keys="Task.employee_id")
    assigned_tasks: Mapped[list["Task"]] = relationship(
        back_populates="assignee", foreign_keys="Task.assignee_id"
    )
    device_assignments: Mapped[list["DeviceAssignment"]] = relationship(back_populates="employee")
    training_completions: Mapped[list["TrainingCompletion"]] = relationship(back_populates="employee")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="employee")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def m365_pipeline_complete(self) -> bool:
        return self.m365_provision_status == M365ProvisionStatus.COMPLETED

    @property
    def m365_pipeline_stalled(self) -> bool:
        return self.m365_provision_status == M365ProvisionStatus.STALLED

    @property
    def m365_has_account(self) -> bool:
        return bool(self.entra_user_id)
