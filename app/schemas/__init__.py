"""Common schemas used across all domains."""
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: Any = None


class PageInfo(BaseModel):
    has_next: bool
    has_prev: bool
    next_cursor: str | None = None
    prev_cursor: str | None = None
    total: int | None = None


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    page_info: PageInfo


class SuccessResponse(BaseModel):
    success: bool = True
    message: str = "OK"


class TimestampMixin(BaseModel):
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
