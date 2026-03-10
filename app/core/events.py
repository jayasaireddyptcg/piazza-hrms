"""
AssetCore HRMS - Event Bus
Async in-process event system with glob pattern matching.

Every domain service emits events. Listeners react:
  - AuditService: logs to audit_logs table
  - WebhookDispatcher: delivers to registered webhook endpoints
  - NotificationService: creates in-app notifications
  - IntegrationService: triggers external system sync

Usage:
    from app.core.events import event_bus

    # Register handler
    event_bus.on("employee.created", my_handler)
    event_bus.on("employee.*", wildcard_handler)
    event_bus.on("*", catch_all)

    # Emit event
    await event_bus.emit("employee.created", {
        "employee_id": "...",
        "email": "...",
    }, actor_id="user-123")
"""
import asyncio
import fnmatch
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

logger = logging.getLogger(__name__)

EventHandler = Callable[[str, dict[str, Any]], Coroutine[Any, Any, None]]


# ── Event Names Registry ─────────────────────────────────
# Centralized event name constants — services import these.

class Events:
    """All event names as constants. Prevents typos."""

    # Employee lifecycle
    EMPLOYEE_CREATED = "employee.created"
    EMPLOYEE_UPDATED = "employee.updated"
    EMPLOYEE_DELETED = "employee.deleted"
    EMPLOYEE_STATUS_CHANGED = "employee.status_changed"

    # Onboarding
    ONBOARDING_STARTED = "onboarding.started"
    ONBOARDING_ITEM_TOGGLED = "onboarding.item_toggled"
    ONBOARDING_PHASE_COMPLETED = "onboarding.phase_completed"
    ONBOARDING_COMPLETED = "onboarding.completed"
    ONBOARDING_CANCELLED = "onboarding.cancelled"

    # Offboarding
    OFFBOARDING_STARTED = "offboarding.started"
    OFFBOARDING_ITEM_TOGGLED = "offboarding.item_toggled"
    OFFBOARDING_COMPLETED = "offboarding.completed"
    OFFBOARDING_CANCELLED = "offboarding.cancelled"

    # Tasks
    TASK_CREATED = "task.created"
    TASK_UPDATED = "task.updated"
    TASK_COMPLETED = "task.completed"
    TASK_BLOCKED = "task.blocked"
    TASK_DELETED = "task.deleted"

    # Devices
    DEVICE_CREATED = "device.created"
    DEVICE_ASSIGNED = "device.assigned"
    DEVICE_RETURNED = "device.returned"
    DEVICE_RETIRED = "device.retired"

    # Training
    TRAINING_STARTED = "training.started"
    TRAINING_COMPLETED = "training.completed"

    # Auth
    USER_CREATED = "user.created"
    USER_LOGIN = "user.login"
    USER_LOGOUT = "user.logout"

    # M365 Integrations
    M365_ACCOUNT_CREATED = "m365.account_created"
    M365_ACCOUNT_CREATION_FAILED = "m365.account_creation_failed"
    M365_ACCOUNT_DISABLED = "m365.account_disabled"
    M365_LICENSE_ASSIGNED = "m365.license_assigned"
    M365_LICENSE_FAILED = "m365.license_failed"
    M365_LICENSES_REMOVED = "m365.licenses_removed"
    M365_SESSIONS_REVOKED = "m365.sessions_revoked"
    M365_GROUPS_REMOVED = "m365.groups_removed"
    M365_SYNC_COMPLETED = "m365.sync_completed"
    M365_SYNC_BATCH_COMPLETED = "m365.sync_batch_completed"

    # Email
    EMAIL_SENT = "email.sent"
    EMAIL_FAILED = "email.failed"

    # Slack
    SLACK_NOTIFICATION_SENT = "integration.slack.notification_sent"

    # Webhooks
    WEBHOOK_DELIVERED = "webhook.delivered"
    WEBHOOK_FAILED = "webhook.failed"


class EventBus:
    """Async in-process event bus with glob pattern matching."""

    _instance: "EventBus | None" = None

    def __new__(cls) -> "EventBus":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._handlers: dict[str, list[EventHandler]] = {}
        return cls._instance

    def on(self, pattern: str, handler: EventHandler) -> None:
        """Register handler for event pattern. Supports glob: employee.*, *.completed, *"""
        if pattern not in self._handlers:
            self._handlers[pattern] = []
        if handler not in self._handlers[pattern]:
            self._handlers[pattern].append(handler)
            logger.debug(f"EventBus: registered {handler.__qualname__} for '{pattern}'")

    def off(self, pattern: str, handler: EventHandler) -> None:
        if pattern in self._handlers:
            self._handlers[pattern] = [h for h in self._handlers[pattern] if h != handler]

    async def emit(
        self,
        event_name: str,
        data: dict[str, Any] | None = None,
        *,
        actor_id: str | None = None,
        actor_role: str | None = None,
    ) -> None:
        """
        Emit event to all matching handlers concurrently.
        Handlers receive (event_name, payload) where payload = {event, timestamp, data, actor}.
        """
        payload: dict[str, Any] = {
            "event": event_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data or {},
            "actor": {"user_id": actor_id, "role": actor_role},
        }

        matching: list[EventHandler] = []
        for pattern, handlers in self._handlers.items():
            if fnmatch.fnmatch(event_name, pattern):
                matching.extend(handlers)

        if not matching:
            logger.debug(f"EventBus: no handlers for '{event_name}'")
            return

        logger.info(f"EventBus: '{event_name}' → {len(matching)} handler(s)")
        tasks = [self._safe_call(h, event_name, payload) for h in matching]
        await asyncio.gather(*tasks)

    async def _safe_call(self, handler: EventHandler, event_name: str, payload: dict) -> None:
        try:
            await handler(event_name, payload)
        except Exception as e:
            logger.error(
                f"EventBus: {handler.__qualname__} failed for '{event_name}': {e}",
                exc_info=True,
            )

    def clear(self) -> None:
        self._handlers.clear()

    @property
    def handler_count(self) -> int:
        return sum(len(h) for h in self._handlers.values())

    def list_patterns(self) -> list[str]:
        return list(self._handlers.keys())


# Singleton
event_bus = EventBus()
