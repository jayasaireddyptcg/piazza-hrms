"""Onboarding routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import PaginatedResponse
from app.schemas.onboarding import (
    OnboardingItemToggle,
    OnboardingListFilters,
    OnboardingResponse,
    OnboardingStart,
)
from app.services.onboarding_service import OnboardingService

router = APIRouter(prefix="/onboarding", tags=["Onboarding"])


@router.get("", response_model=PaginatedResponse[OnboardingResponse])
async def list_onboardings(
    status: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = None,
    user: CurrentUser = Depends(require_permission("onboarding.list")),
    db: AsyncSession = Depends(get_db),
):
    return await OnboardingService.list(db, OnboardingListFilters(status=status, limit=limit, cursor=cursor))


@router.post("", response_model=OnboardingResponse, status_code=201)
async def start_onboarding(
    data: OnboardingStart,
    user: CurrentUser = Depends(require_permission("onboarding.start")),
    db: AsyncSession = Depends(get_db),
):
    return await OnboardingService.start(db, data, actor_id=user.user_id)


@router.get("/{onboarding_id}", response_model=OnboardingResponse)
async def get_onboarding(
    onboarding_id: str,
    user: CurrentUser = Depends(require_permission("onboarding.list")),
    db: AsyncSession = Depends(get_db),
):
    return await OnboardingService.get(db, onboarding_id)


@router.patch("/items/{item_id}", response_model=OnboardingResponse)
async def toggle_onboarding_item(
    item_id: str,
    data: OnboardingItemToggle,
    user: CurrentUser = Depends(require_permission("onboarding.update")),
    db: AsyncSession = Depends(get_db),
):
    return await OnboardingService.toggle_item(db, item_id, data, actor_id=user.user_id)
