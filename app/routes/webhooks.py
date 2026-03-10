"""Webhook routes — manage webhook endpoints and view delivery history."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas.webhook import (
    WebhookDeliveryResponse,
    WebhookEndpointCreate,
    WebhookEndpointResponse,
    WebhookEndpointUpdate,
    WebhookTestRequest,
)
from app.services.webhook_service import WebhookService

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.get("", response_model=list[WebhookEndpointResponse])
async def list_webhooks(
    user: CurrentUser = Depends(require_permission("webhooks.list")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.list(db)


@router.post("", response_model=WebhookEndpointResponse, status_code=201)
async def create_webhook(
    data: WebhookEndpointCreate,
    user: CurrentUser = Depends(require_permission("webhooks.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.create(db, data, actor_id=user.user_id)


@router.get("/events")
async def list_available_events(
    user: CurrentUser = Depends(require_permission("webhooks.list")),
):
    return await WebhookService.get_available_events()


@router.get("/{endpoint_id}", response_model=WebhookEndpointResponse)
async def get_webhook(
    endpoint_id: str,
    user: CurrentUser = Depends(require_permission("webhooks.list")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.get(db, endpoint_id)


@router.put("/{endpoint_id}", response_model=WebhookEndpointResponse)
async def update_webhook(
    endpoint_id: str,
    data: WebhookEndpointUpdate,
    user: CurrentUser = Depends(require_permission("webhooks.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.update(db, endpoint_id, data)


@router.delete("/{endpoint_id}", status_code=204)
async def delete_webhook(
    endpoint_id: str,
    user: CurrentUser = Depends(require_permission("webhooks.manage")),
    db: AsyncSession = Depends(get_db),
):
    await WebhookService.delete(db, endpoint_id)


@router.get("/{endpoint_id}/deliveries", response_model=list[WebhookDeliveryResponse])
async def get_deliveries(
    endpoint_id: str,
    user: CurrentUser = Depends(require_permission("webhooks.list")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.get_deliveries(db, endpoint_id)


@router.post("/{endpoint_id}/test", response_model=WebhookDeliveryResponse)
async def test_webhook(
    endpoint_id: str,
    user: CurrentUser = Depends(require_permission("webhooks.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await WebhookService.test_endpoint(db, endpoint_id)
