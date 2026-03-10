"""Training schemas."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict


class TrainingModuleCreate(BaseModel):
    title: str
    description: str | None = None
    type: str | None = None
    duration: int | None = None
    is_required: bool = False


class TrainingModuleResponse(BaseModel):
    id: UUID
    title: str
    description: str | None
    type: str | None
    duration: int | None
    is_required: bool
    sort_order: int
    completion_count: int = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TrainingCompletionCreate(BaseModel):
    module_id: UUID
    employee_id: str


class TrainingCompletionUpdate(BaseModel):
    score: int | None = None
    completed: bool = False


class TrainingCompletionResponse(BaseModel):
    id: UUID
    module_id: UUID
    employee_id: str
    started_at: datetime
    completed_at: datetime | None
    score: int | None

    model_config = ConfigDict(from_attributes=True)
