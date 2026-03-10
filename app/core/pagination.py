"""
AssetCore HRMS - Pagination
Cursor-based pagination for consistent, performant list endpoints.
"""
import base64
from dataclasses import dataclass
from typing import Any, Generic, Sequence, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


def encode_cursor(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode()


def decode_cursor(cursor: str) -> str:
    return base64.urlsafe_b64decode(cursor.encode()).decode()


@dataclass
class PageParams:
    """Parsed pagination params from query string."""
    limit: int = 25
    cursor: str | None = None  # decoded cursor value (usually an ID)
    direction: str = "next"    # "next" or "prev"

    @classmethod
    def from_query(cls, limit: int = 25, cursor: str | None = None, direction: str = "next") -> "PageParams":
        decoded = decode_cursor(cursor) if cursor else None
        return cls(limit=min(limit, 100), cursor=decoded, direction=direction)


class PageInfo(BaseModel):
    has_next: bool
    has_prev: bool
    next_cursor: str | None = None
    prev_cursor: str | None = None
    total: int | None = None


class PaginatedResponse(BaseModel):
    """Generic paginated response wrapper."""
    items: list[Any]
    page_info: PageInfo
