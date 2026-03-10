"""Dashboard schemas — aggregate stats and activity feed."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel


class StatusCount(BaseModel):
    status: str
    count: int


class DashboardStats(BaseModel):
    total_employees: int
    employees_by_status: list[StatusCount]
    active_onboardings: int
    active_offboardings: int
    tasks_pending: int
    tasks_in_progress: int
    tasks_blocked: int
    tasks_completed_this_month: int
    devices_total: int
    devices_available: int
    devices_in_use: int


class ActivityItem(BaseModel):
    id: UUID
    action: str
    entity: str
    entity_id: UUID | None
    details: str | None
    user_id: UUID | None
    created_at: datetime


class DashboardResponse(BaseModel):
    stats: DashboardStats
    recent_activity: list[ActivityItem]
