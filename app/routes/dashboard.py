"""Dashboard and Notification routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser, get_current_user
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import SuccessResponse
from app.schemas.dashboard import DashboardResponse
from app.services.dashboard_service import DashboardService
from app.services.notification_service import NotificationService

dashboard_router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
notification_router = APIRouter(prefix="/notifications", tags=["Notifications"])


@dashboard_router.get("", response_model=DashboardResponse)
async def get_dashboard(
    user: CurrentUser = Depends(require_permission("dashboard.read")),
    db: AsyncSession = Depends(get_db),
):
    return await DashboardService.get_stats(db)


# ── Notifications ────────────────────────────────────────

@notification_router.get("")
async def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not user.employee_id:
        return []
    notifs = await NotificationService.get_for_employee(db, user.employee_id, unread_only, limit)
    return [
        {
            "id": n.id, "title": n.title, "message": n.message,
            "type": n.type, "is_read": n.is_read, "link": n.link,
            "created_at": n.created_at,
        }
        for n in notifs
    ]


@notification_router.patch("/{notification_id}/read", response_model=SuccessResponse)
async def mark_read(
    notification_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await NotificationService.mark_read(db, notification_id)
    return SuccessResponse(message="Marked as read")


@notification_router.post("/read-all", response_model=SuccessResponse)
async def mark_all_read(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.employee_id:
        await NotificationService.mark_all_read(db, user.employee_id)
    return SuccessResponse(message="All notifications marked as read")
