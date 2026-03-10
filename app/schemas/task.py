"""Task schemas."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    category: str = "CUSTOM"
    priority: str = "MEDIUM"
    context: str = "AD_HOC"
    due_date: datetime | None = None
    employee_id: UUID | None = None
    assignee_id: UUID | None = None


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    category: str | None = None
    priority: str | None = None
    status: str | None = None
    context: str | None = None
    due_date: datetime | None = None
    blocked_reason: str | None = None
    employee_id: UUID | None = None
    assignee_id: UUID | None = None


class TaskEmployeeBrief(BaseModel):
    id: UUID
    first_name: str
    last_name: str

    model_config = ConfigDict(from_attributes=True)


class TaskResponse(BaseModel):
    id: UUID
    title: str
    description: str | None
    category: str
    priority: str
    status: str
    context: str
    due_date: datetime | None
    blocked_reason: str | None
    employee: TaskEmployeeBrief | None = None
    assignee: TaskEmployeeBrief | None = None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TaskListFilters(BaseModel):
    status: str | None = None
    context: str | None = None
    priority: str | None = None
    category: str | None = None
    assignee_id: UUID | None = None
    employee_id: UUID | None = None
    search: str | None = None
    limit: int = Field(25, ge=1, le=100)
    cursor: str | None = None
