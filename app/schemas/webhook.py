"""Webhook schemas — endpoint management and delivery history."""
from datetime import datetime

from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class WebhookEndpointCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    url: str  # HttpUrl
    description: str | None = None
    event_patterns: list[str]  # ["employee.*", "onboarding.completed"]
    headers: dict[str, str] | None = None  # custom headers
    is_active: bool = True


class WebhookEndpointUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    description: str | None = None
    event_patterns: list[str] | None = None
    headers: dict[str, str] | None = None
    is_active: bool | None = None


class WebhookEndpointResponse(BaseModel):
    id: UUID
    name: str
    url: str
    description: str | None
    event_patterns: list[str]
    is_active: bool
    last_triggered_at: datetime | None
    failure_count: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WebhookDeliveryResponse(BaseModel):
    id: UUID
    endpoint_id: UUID
    event_name: str
    status: str
    response_status: int | None
    error_message: str | None
    attempt: int
    max_attempts: int
    created_at: datetime
    delivered_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class WebhookTestRequest(BaseModel):
    """Send a test payload to verify endpoint connectivity."""
    endpoint_id: UUID


class WebhookEventList(BaseModel):
    """Return all available event names for webhook subscription."""
    events: list[str]
    categories: dict[str, list[str]]  # grouped by domain
