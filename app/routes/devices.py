"""Device routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import PaginatedResponse
from app.schemas.device import (
    DeviceAssign,
    DeviceCreate,
    DeviceListFilters,
    DeviceResponse,
    DeviceReturn,
    DeviceUpdate,
)
from app.services.device_service import DeviceService

router = APIRouter(prefix="/devices", tags=["Devices"])


@router.get("", response_model=PaginatedResponse[DeviceResponse])
async def list_devices(
    status: str | None = None,
    category: str | None = None,
    search: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = None,
    user: CurrentUser = Depends(require_permission("devices.list")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.list(db, DeviceListFilters(
        status=status, category=category, search=search, limit=limit, cursor=cursor,
    ))


@router.post("", response_model=DeviceResponse, status_code=201)
async def create_device(
    data: DeviceCreate,
    user: CurrentUser = Depends(require_permission("devices.create")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.create(db, data, actor_id=user.user_id)


@router.get("/{device_id}", response_model=DeviceResponse)
async def get_device(
    device_id: str,
    user: CurrentUser = Depends(require_permission("devices.list")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.get(db, device_id)


@router.put("/{device_id}", response_model=DeviceResponse)
async def update_device(
    device_id: str,
    data: DeviceUpdate,
    user: CurrentUser = Depends(require_permission("devices.update")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.update(db, device_id, data, actor_id=user.user_id)


@router.post("/{device_id}/assign", response_model=DeviceResponse)
async def assign_device(
    device_id: str,
    data: DeviceAssign,
    user: CurrentUser = Depends(require_permission("devices.assign")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.assign(db, device_id, data, actor_id=user.user_id)


@router.post("/{device_id}/return", response_model=DeviceResponse)
async def return_device(
    device_id: str,
    data: DeviceReturn,
    user: CurrentUser = Depends(require_permission("devices.assign")),
    db: AsyncSession = Depends(get_db),
):
    return await DeviceService.return_device(db, device_id, data, actor_id=user.user_id)
