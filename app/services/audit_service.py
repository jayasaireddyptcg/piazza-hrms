"""
Audit Service — centralized audit logging.
Listens to ALL events via the event bus and persists audit records.
No more scattered prisma.auditLog.create() calls.
"""
import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import event_bus
from app.database import async_session_factory
from app.models.audit import AuditLog

logger = logging.getLogger(__name__)


class AuditService:
    """Writes audit logs for every event. Registered on event_bus at startup."""

    @staticmethod
    async def handle_event(event_name: str, payload: dict) -> None:
        """Event bus handler — writes one audit row per event."""
        try:
            data = payload.get("data", {}) if isinstance(payload, dict) else {}
            actor = payload.get("actor", {}) if isinstance(payload, dict) else {}

            # Derive entity from event name: "employee.created" → "employee"
            parts = event_name.split(".")
            entity = parts[0] if parts else "unknown"

            async with async_session_factory() as session:
                log = AuditLog(
                    user_id=actor.get("user_id"),
                    action=event_name,
                    entity=entity,
                    entity_id=str(data.get("id") or data.get("employee_id") or ""),
                    details=json.dumps(data, default=str),
                    ip_address=data.get("_ip_address"),
                    user_agent=data.get("_user_agent"),
                )
                session.add(log)
                await session.commit()
        except Exception as exc:
            # Never let audit logging crash the main operation
            logger.error(f"AuditService: failed to log event {event_name}: {exc}")

    @staticmethod
    async def get_recent(session: AsyncSession, limit: int = 20) -> list[AuditLog]:
        from sqlalchemy import select
        result = await session.execute(
            select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_for_entity(session: AsyncSession, entity: str, entity_id: str) -> list[AuditLog]:
        from sqlalchemy import select
        result = await session.execute(
            select(AuditLog)
            .where(AuditLog.entity == entity, AuditLog.entity_id == entity_id)
            .order_by(AuditLog.created_at.desc())
        )
        return list(result.scalars().all())


def register_audit_listener() -> None:
    """Called at app startup to wire audit logging into the event bus."""
    event_bus.on("*", AuditService.handle_event)
    logger.info("AuditService: registered on event_bus for all events")
