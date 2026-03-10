"""Device schemas."""
from datetime import date, datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str
    serial_number: str | None = None
    asset_tag: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    condition: str = "NEW"
    cost: float | None = None
    purchase_date: date | None = None
    warranty_expiry: date | None = None
    notes: str | None = None


class DeviceUpdate(BaseModel):
    name: str | None = None
    category: str | None = None
    serial_number: str | None = None
    asset_tag: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    condition: str | None = None
    status: str | None = None
    cost: float | None = None
    purchase_date: date | None = None
    warranty_expiry: date | None = None
    notes: str | None = None


class DeviceAssign(BaseModel):
    employee_id: str
    notes: str | None = None


class DeviceReturn(BaseModel):
    return_label: str | None = None
    tracking_number: str | None = None
    notes: str | None = None


class AssignmentBrief(BaseModel):
    id: UUID
    employee_id: str
    employee_name: str | None = None
    assigned_date: datetime
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class DeviceResponse(BaseModel):
    id: UUID
    name: str
    category: str
    serial_number: str | None
    asset_tag: str | None
    manufacturer: str | None
    model: str | None
    condition: str
    cost: float | None
    purchase_date: date | None
    warranty_expiry: date | None
    status: str
    notes: str | None
    active_assignment: AssignmentBrief | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DeviceListFilters(BaseModel):
    status: str | None = None
    category: str | None = None
    search: str | None = None
    limit: int = Field(25, ge=1, le=100)
    cursor: str | None = None
