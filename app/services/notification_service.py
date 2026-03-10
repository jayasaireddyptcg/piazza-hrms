"""
Notification Service — event-driven in-app notifications.
Listens to key events and creates notifications for relevant employees.
"""
import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import Events, event_bus
from app.database import async_session_factory
from app.models.notification import Notification

logger = logging.getLogger(__name__)


class NotificationService:

    @staticmethod
    async def create(
        session: AsyncSession,
        employee_id: str,
        title: str,
        message: str,
        type: str = "info",
        link: str | None = None,
    ) -> Notification:
        notif = Notification(
            employee_id=employee_id,
            title=title,
            message=message,
            type=type,
            link=link,
        )
        session.add(notif)
        await session.flush()
        return notif

    @staticmethod
    async def get_for_employee(
        session: AsyncSession, employee_id: str, unread_only: bool = False, limit: int = 50
    ) -> list[Notification]:
        query = select(Notification).where(Notification.employee_id == employee_id)
        if unread_only:
            query = query.where(Notification.is_read == False)
        query = query.order_by(Notification.created_at.desc()).limit(limit)
        result = await session.execute(query)
        return list(result.scalars().all())

    @staticmethod
    async def mark_read(session: AsyncSession, notification_id: str) -> None:
        await session.execute(
            update(Notification)
            .where(Notification.id == notification_id)
            .values(is_read=True)
        )

    @staticmethod
    async def mark_all_read(session: AsyncSession, employee_id: str) -> None:
        await session.execute(
            update(Notification)
            .where(Notification.employee_id == employee_id, Notification.is_read == False)
            .values(is_read=True)
        )


# ── Event Bus Listener ───────────────────────────────────

async def _notification_handler(event_name: str, payload: dict) -> None:
    """Create in-app notifications for key lifecycle events."""
    try:
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        employee_id = data.get("employee_id")
        if not employee_id:
            return

        NOTIFICATION_MAP = {
            Events.ONBOARDING_STARTED: ("Welcome aboard!", "Your onboarding has started. Check your tasks.", "success"),
            Events.ONBOARDING_COMPLETED: ("Onboarding complete!", "You're all set. Welcome to the team!", "success"),
            Events.OFFBOARDING_STARTED: ("Offboarding initiated", "Your offboarding process has been started.", "warning"),
            Events.TASK_CREATED: ("New task assigned", f"Task: {data.get('title', 'New task')}", "info"),
            Events.DEVICE_ASSIGNED: ("Device assigned", f"You've been assigned: {data.get('device_name', 'a device')}", "info"),
        }

        if event_name not in NOTIFICATION_MAP:
            return

        title, message, ntype = NOTIFICATION_MAP[event_name]

        async with async_session_factory() as session:
            notif = Notification(
                employee_id=employee_id,
                title=title,
                message=message,
                type=ntype,
            )
            session.add(notif)
            await session.commit()
    except Exception as exc:
        logger.error(f"NotificationService: failed to create notification for {event_name}: {exc}")


def register_notification_listener() -> None:
    """Wire notification creation into event bus at startup."""
    for event_name in [
        Events.ONBOARDING_STARTED,
        Events.ONBOARDING_COMPLETED,
        Events.OFFBOARDING_STARTED,
        Events.TASK_CREATED,
        Events.DEVICE_ASSIGNED,
    ]:
        event_bus.on(event_name, _notification_handler)
    logger.info("NotificationService: registered event listeners")
