"""Offboarding schemas."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict


class OffboardingEmployeeBrief(BaseModel):
    id: UUID
    employee_code: str
    first_name: str
    last_name: str
    email: str

    model_config = ConfigDict(from_attributes=True)


class OffboardingStart(BaseModel):
    employee_id: str
    last_working_day: datetime | None = None


class OffboardingItemToggle(BaseModel):
    is_done: bool


class OffboardingItemResponse(BaseModel):
    id: UUID
    lane: str
    title: str
    description: str | None
    deadline: str | None
    is_done: bool
    completed_at: datetime | None
    completed_by: UUID | None
    sort_order: int

    model_config = ConfigDict(from_attributes=True)


class OffboardingResponse(BaseModel):
    id: UUID
    employee_id: UUID
    employee: OffboardingEmployeeBrief | None = None
    status: str
    initiated_by: UUID | None
    last_working_day: datetime | None
    start_date: datetime | None
    end_date: datetime | None
    items: list[OffboardingItemResponse]
    progress_percent: float = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OffboardingListFilters(BaseModel):
    status: str | None = None
    limit: int = 25
    cursor: str | None = None
