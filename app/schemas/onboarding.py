"""Onboarding schemas."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict


class OnboardingStart(BaseModel):
    employee_id: str
    template_id: UUID | None = None  # uses default if not specified


class OnboardingItemToggle(BaseModel):
    is_done: bool


class OnboardingItemResponse(BaseModel):
    id: UUID
    label: str
    is_done: bool
    completed_at: datetime | None
    completed_by: UUID | None

    model_config = ConfigDict(from_attributes=True)


class OnboardingPhaseResponse(BaseModel):
    id: UUID
    phase_num: int
    title: str
    icon: str | None
    color: str | None
    is_complete: bool
    completed_at: datetime | None
    items: list[OnboardingItemResponse]

    model_config = ConfigDict(from_attributes=True)


class OnboardingEmployeeBrief(BaseModel):
    id: UUID
    employee_code: str
    first_name: str
    last_name: str
    email: str

    model_config = ConfigDict(from_attributes=True)


class OnboardingResponse(BaseModel):
    id: UUID
    employee_id: UUID
    employee: OnboardingEmployeeBrief | None = None
    status: str
    start_date: datetime | None
    end_date: datetime | None
    phases: list[OnboardingPhaseResponse]
    progress_percent: float = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OnboardingListFilters(BaseModel):
    status: str | None = None
    limit: int = 25
    cursor: str | None = None


# Templates
class TemplateItemCreate(BaseModel):
    label: str
    category: str | None = None


class TemplatePhaseCreate(BaseModel):
    phase_num: int
    title: str
    icon: str | None = None
    color: str | None = None
    items: list[TemplateItemCreate]


class TemplateCreate(BaseModel):
    name: str
    description: str | None = None
    is_default: bool = False
    phases: list[TemplatePhaseCreate]


class TemplateResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    is_default: bool
    phases: list  # simplified

    model_config = ConfigDict(from_attributes=True)
