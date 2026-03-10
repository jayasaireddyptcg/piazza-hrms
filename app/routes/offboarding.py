"""Offboarding routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import PaginatedResponse
from app.schemas.offboarding import (
    OffboardingItemToggle,
    OffboardingListFilters,
    OffboardingResponse,
    OffboardingStart,
)
from app.services.offboarding_service import OffboardingService

router = APIRouter(prefix="/offboarding", tags=["Offboarding"])


@router.get("", response_model=PaginatedResponse[OffboardingResponse])
async def list_offboardings(
    status: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = None,
    user: CurrentUser = Depends(require_permission("offboarding.list")),
    db: AsyncSession = Depends(get_db),
):
    return await OffboardingService.list(db, OffboardingListFilters(status=status, limit=limit, cursor=cursor))


@router.post("", response_model=OffboardingResponse, status_code=201)
async def start_offboarding(
    data: OffboardingStart,
    user: CurrentUser = Depends(require_permission("offboarding.start")),
    db: AsyncSession = Depends(get_db),
):
    return await OffboardingService.start(db, data, actor_id=user.user_id)


@router.get("/{offboarding_id}", response_model=OffboardingResponse)
async def get_offboarding(
    offboarding_id: str,
    user: CurrentUser = Depends(require_permission("offboarding.list")),
    db: AsyncSession = Depends(get_db),
):
    return await OffboardingService.get(db, offboarding_id)


@router.patch("/items/{item_id}", response_model=OffboardingResponse)
async def toggle_offboarding_item(
    item_id: str,
    data: OffboardingItemToggle,
    user: CurrentUser = Depends(require_permission("offboarding.update")),
    db: AsyncSession = Depends(get_db),
):
    return await OffboardingService.toggle_item(db, item_id, data, actor_id=user.user_id)
