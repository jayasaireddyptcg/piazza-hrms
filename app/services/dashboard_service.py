"""Dashboard Service — aggregate stats and activity feed."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

from app.models.audit import AuditLog
from app.models.device import Device, DeviceStatus
from app.models.employee import Employee, EmployeeStatus
from app.models.offboarding import Offboarding, OffboardingStatus
from app.models.onboarding import Onboarding, OnboardingStatus
from app.models.task import Task, TaskStatus
from app.schemas.dashboard import ActivityItem, DashboardResponse, DashboardStats, StatusCount


class DashboardService:

    @staticmethod
    async def get_stats(session: AsyncSession) -> DashboardResponse:
        try:
            # Employee counts by status
            emp_result = await session.execute(
                select(Employee.status, func.count(Employee.id))
                .group_by(Employee.status)
            )
            emp_by_status = [StatusCount(status=s.value, count=c) for s, c in emp_result.all()]
            total_emp = sum(sc.count for sc in emp_by_status)

            # Onboarding / offboarding counts
            active_ob = await session.execute(
                select(func.count()).select_from(Onboarding).where(
                    Onboarding.status == OnboardingStatus.IN_PROGRESS
                )
            )
            active_off = await session.execute(
                select(func.count()).select_from(Offboarding).where(
                    Offboarding.status == OffboardingStatus.IN_PROGRESS
                )
            )

            # Task counts
            task_result = await session.execute(
                select(Task.status, func.count(Task.id)).group_by(Task.status)
            )
            task_counts = {s.value: c for s, c in task_result.all()}

            # Tasks completed this month
            month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            completed_month = await session.execute(
                select(func.count()).select_from(Task).where(
                    Task.status == TaskStatus.DONE,
                    Task.completed_at >= month_start,
                )
            )

            # Device counts
            device_result = await session.execute(
                select(Device.status, func.count(Device.id)).group_by(Device.status)
            )
            device_counts = {s.value: c for s, c in device_result.all()}

            stats = DashboardStats(
                total_employees=total_emp,
                employees_by_status=emp_by_status,
                active_onboardings=active_ob.scalar_one(),
                active_offboardings=active_off.scalar_one(),
                tasks_pending=task_counts.get("PENDING", 0),
                tasks_in_progress=task_counts.get("IN_PROGRESS", 0),
                tasks_blocked=task_counts.get("BLOCKED", 0),
                tasks_completed_this_month=completed_month.scalar_one(),
                devices_total=sum(device_counts.values()),
                devices_available=device_counts.get("AVAILABLE", 0),
                devices_in_use=device_counts.get("IN_USE", 0),
            )

            # Recent activity
            activity_result = await session.execute(
                select(AuditLog).order_by(AuditLog.created_at.desc()).limit(15)
            )
            recent = [
                ActivityItem(
                    id=a.id,
                    action=a.action,
                    entity=a.entity,
                    entity_id=a.entity_id,
                    details=a.details,
                    user_id=a.user_id,
                    created_at=a.created_at,
                )
                for a in activity_result.scalars().all()
            ]

            return DashboardResponse(stats=stats, recent_activity=recent)
        except Exception as exc:
            logger.error(f"DashboardService: failed to get stats: {exc}")
            raise
