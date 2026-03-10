"""
Webhook Service — enterprise event delivery engine.

Flow:
  1. Admin registers WebhookEndpoint with URL + event patterns
  2. Event bus fires → WebhookDispatcher matches endpoints → creates WebhookDelivery
  3. HMAC-SHA256 signed POST sent to endpoint URL
  4. Failed deliveries queued for retry with exponential backoff

Security:
  - Each endpoint has its own signing secret
  - Payloads signed with HMAC-SHA256 in X-AssetCore-Signature header
  - Timestamp included in X-AssetCore-Timestamp to prevent replay attacks
"""
import fnmatch
import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import NotFoundError
from app.core.events import Events, event_bus
from app.database import async_session_factory
from app.models.webhook import DeliveryStatus, WebhookDelivery, WebhookEndpoint
from app.schemas.webhook import (
    WebhookDeliveryResponse,
    WebhookEndpointCreate,
    WebhookEndpointResponse,
    WebhookEndpointUpdate,
)
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


def sign_payload(payload: str, secret: str, timestamp: str) -> str:
    """HMAC-SHA256 signature: sign(timestamp + "." + payload)."""
    message = f"{timestamp}.{payload}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


class WebhookService:
    """CRUD for webhook endpoints."""

    @staticmethod
    async def create(
        session: AsyncSession, data: WebhookEndpointCreate, actor_id: str | None = None
    ) -> WebhookEndpointResponse:
        endpoint = WebhookEndpoint(
            name=data.name,
            url=data.url,
            secret=secrets.token_hex(32),
            description=data.description,
            event_patterns=",".join(data.event_patterns),
            is_active=data.is_active,
            headers=json.dumps(data.headers) if data.headers else None,
        )
        session.add(endpoint)
        await session.flush()

        resp = WebhookEndpointResponse.model_validate(endpoint)
        resp.event_patterns = endpoint.patterns_list
        return resp

    @staticmethod
    async def get(session: AsyncSession, endpoint_id: str) -> WebhookEndpointResponse:
        result = await session.execute(
            select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)
        )
        ep = result.scalar_one_or_none()
        if not ep:
            raise NotFoundError("WebhookEndpoint", endpoint_id)
        resp = WebhookEndpointResponse.model_validate(ep)
        resp.event_patterns = ep.patterns_list
        return resp

    @staticmethod
    async def list(session: AsyncSession) -> list[WebhookEndpointResponse]:
        result = await session.execute(
            select(WebhookEndpoint).order_by(WebhookEndpoint.created_at.desc())
        )
        items = []
        for ep in result.scalars().all():
            resp = WebhookEndpointResponse.model_validate(ep)
            resp.event_patterns = ep.patterns_list
            items.append(resp)
        return items

    @staticmethod
    async def update(
        session: AsyncSession, endpoint_id: str, data: WebhookEndpointUpdate
    ) -> WebhookEndpointResponse:
        result = await session.execute(
            select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)
        )
        ep = result.scalar_one_or_none()
        if not ep:
            raise NotFoundError("WebhookEndpoint", endpoint_id)

        if data.name is not None:
            ep.name = data.name
        if data.url is not None:
            ep.url = data.url
        if data.description is not None:
            ep.description = data.description
        if data.event_patterns is not None:
            ep.event_patterns = ",".join(data.event_patterns)
        if data.headers is not None:
            ep.headers = json.dumps(data.headers)
        if data.is_active is not None:
            ep.is_active = data.is_active

        await session.flush()
        resp = WebhookEndpointResponse.model_validate(ep)
        resp.event_patterns = ep.patterns_list
        return resp

    @staticmethod
    async def delete(session: AsyncSession, endpoint_id: str) -> None:
        result = await session.execute(
            select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)
        )
        ep = result.scalar_one_or_none()
        if not ep:
            raise NotFoundError("WebhookEndpoint", endpoint_id)
        await session.delete(ep)

    @staticmethod
    async def get_deliveries(
        session: AsyncSession, endpoint_id: str, limit: int = 50
    ) -> list[WebhookDeliveryResponse]:
        result = await session.execute(
            select(WebhookDelivery)
            .where(WebhookDelivery.endpoint_id == endpoint_id)
            .order_by(WebhookDelivery.created_at.desc())
            .limit(limit)
        )
        return [WebhookDeliveryResponse.model_validate(d) for d in result.scalars().all()]

    @staticmethod
    async def get_available_events() -> dict:
        """Return all subscribable event names grouped by domain."""
        events_map = {}
        for attr_name in dir(Events):
            if attr_name.startswith("_"):
                continue
            value = getattr(Events, attr_name)
            if isinstance(value, str) and "." in value:
                domain = value.split(".")[0]
                if domain not in events_map:
                    events_map[domain] = []
                events_map[domain].append(value)
        return events_map

    @staticmethod
    async def test_endpoint(session: AsyncSession, endpoint_id: str) -> WebhookDeliveryResponse:
        """Send a test ping to verify connectivity."""
        result = await session.execute(
            select(WebhookEndpoint).where(WebhookEndpoint.id == endpoint_id)
        )
        ep = result.scalar_one_or_none()
        if not ep:
            raise NotFoundError("WebhookEndpoint", endpoint_id)

        test_payload = {
            "event": "webhook.test",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": {"message": "Test webhook from AssetCore HRMS"},
        }

        delivery = await WebhookDispatcher._deliver(session, ep, "webhook.test", test_payload)
        return WebhookDeliveryResponse.model_validate(delivery)


class WebhookDispatcher:
    """
    Event bus listener that dispatches webhooks to matching endpoints.
    Registered at app startup.
    """

    @staticmethod
    async def handle_event(event_name: str, payload: dict) -> None:
        """Called by event bus for every event. Matches against registered endpoints."""
        # Skip webhook-internal events to prevent loops
        if event_name.startswith("webhook."):
            return

        async with async_session_factory() as session:
            result = await session.execute(
                select(WebhookEndpoint).where(WebhookEndpoint.is_active == True)
            )
            endpoints = list(result.scalars().all())

            for ep in endpoints:
                if any(fnmatch.fnmatch(event_name, p) for p in ep.patterns_list):
                    try:
                        await WebhookDispatcher._deliver(session, ep, event_name, payload)
                    except Exception as e:
                        logger.error(f"Webhook delivery failed for {ep.url}: {e}")

            await session.commit()

    @staticmethod
    async def _deliver(
        session: AsyncSession,
        endpoint: WebhookEndpoint,
        event_name: str,
        payload: dict,
    ) -> WebhookDelivery:
        """Send HMAC-signed POST to endpoint, record delivery."""
        payload_json = json.dumps(payload, default=str)
        timestamp = datetime.now(timezone.utc).isoformat()
        signature = sign_payload(payload_json, endpoint.secret, timestamp)

        headers = {
            "Content-Type": "application/json",
            "X-AssetCore-Event": event_name,
            "X-AssetCore-Signature": f"sha256={signature}",
            "X-AssetCore-Timestamp": timestamp,
            "User-Agent": "AssetCore-Webhooks/2.0",
        }

        # Add custom headers
        if endpoint.headers:
            try:
                custom = json.loads(endpoint.headers)
                headers.update(custom)
            except json.JSONDecodeError:
                pass

        delivery = WebhookDelivery(
            endpoint_id=endpoint.id,
            event_name=event_name,
            payload=payload_json,
            status=DeliveryStatus.PENDING,
            max_attempts=settings.WEBHOOK_MAX_RETRIES,
        )
        session.add(delivery)
        await session.flush()

        try:
            async with httpx.AsyncClient(timeout=settings.WEBHOOK_TIMEOUT_SECONDS) as client:
                response = await client.post(endpoint.url, content=payload_json, headers=headers)

            delivery.response_status = response.status_code
            delivery.response_body = response.text[:2000]  # cap stored response
            delivery.delivered_at = datetime.now(timezone.utc)

            if 200 <= response.status_code < 300:
                delivery.status = DeliveryStatus.SUCCESS
                endpoint.failure_count = 0
            else:
                delivery.status = DeliveryStatus.FAILED
                delivery.error_message = f"HTTP {response.status_code}"
                endpoint.failure_count += 1

        except Exception as e:
            delivery.status = DeliveryStatus.FAILED
            delivery.error_message = str(e)[:1000]
            endpoint.failure_count += 1

        endpoint.last_triggered_at = datetime.now(timezone.utc)
        await session.flush()
        return delivery


def register_webhook_dispatcher() -> None:
    """Called at app startup to wire webhook delivery into event bus."""
    event_bus.on("*", WebhookDispatcher.handle_event)
    logger.info("WebhookDispatcher: registered on event_bus for all events")
