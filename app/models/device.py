"""Device inventory and assignment tracking."""
import enum
import uuid

from sqlalchemy import Boolean, Date, DateTime, Enum, Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class DeviceStatus(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    IN_USE = "IN_USE"
    IN_TRANSIT = "IN_TRANSIT"
    UNDER_REPAIR = "UNDER_REPAIR"
    RETIRED = "RETIRED"


class DeviceCondition(str, enum.Enum):
    NEW = "NEW"
    GOOD = "GOOD"
    FAIR = "FAIR"
    POOR = "POOR"


class Device(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "devices"

    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    serial_number: Mapped[str | None] = mapped_column(String(100), unique=True)
    asset_tag: Mapped[str | None] = mapped_column(String(50), unique=True)
    manufacturer: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str | None] = mapped_column(String(100))
    condition: Mapped[DeviceCondition] = mapped_column(Enum(DeviceCondition), default=DeviceCondition.NEW)
    cost: Mapped[float | None] = mapped_column(Float)
    purchase_date: Mapped[str | None] = mapped_column(Date)
    warranty_expiry: Mapped[str | None] = mapped_column(Date)
    entra_device_id: Mapped[str | None] = mapped_column(String(100))
    compliance_status: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[DeviceStatus] = mapped_column(Enum(DeviceStatus), default=DeviceStatus.AVAILABLE, index=True)
    notes: Mapped[str | None] = mapped_column(Text)

    assignments: Mapped[list["DeviceAssignment"]] = relationship(
        back_populates="device", cascade="all, delete-orphan", order_by="DeviceAssignment.assigned_date.desc()"
    )

    @property
    def active_assignment(self) -> "DeviceAssignment | None":
        return next((a for a in self.assignments if a.is_active), None)


class DeviceAssignment(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "device_assignments"

    device_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("devices.id"))
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    assigned_date: Mapped[str] = mapped_column(DateTime(timezone=True))
    returned_date: Mapped[str | None] = mapped_column(DateTime(timezone=True))
    return_label: Mapped[str | None] = mapped_column(String(500))
    tracking_number: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text)

    device: Mapped[Device] = relationship(back_populates="assignments")
    employee: Mapped["Employee"] = relationship(back_populates="device_assignments")
