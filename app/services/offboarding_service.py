"""
Offboarding Service — initiate, track items across 3 lanes, auto-complete.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import BusinessRuleError, NotFoundError
from app.core.events import Events, event_bus
from app.models.employee import Employee, EmployeeStatus
from app.models.offboarding import (
    Offboarding,
    OffboardingItem,
    OffboardingLane,
    OffboardingStatus,
)
from app.models.task import Task, TaskCategory, TaskContext, TaskPriority, TaskStatus
from app.schemas.offboarding import (
    OffboardingItemToggle,
    OffboardingListFilters,
    OffboardingResponse,
    OffboardingStart,
)
from app.schemas import PaginatedResponse, PageInfo
from app.core.pagination import encode_cursor


# Default offboarding checklist items by lane
DEFAULT_ITEMS: list[dict] = [
    # ACCESS_REVOCATION
    {"lane": "ACCESS_REVOCATION", "title": "Disable Azure AD / Entra account", "sort": 1},
    {"lane": "ACCESS_REVOCATION", "title": "Revoke Microsoft 365 licenses", "sort": 2},
    {"lane": "ACCESS_REVOCATION", "title": "Remove from all security groups", "sort": 3},
    {"lane": "ACCESS_REVOCATION", "title": "Disable VPN access", "sort": 4},
    {"lane": "ACCESS_REVOCATION", "title": "Revoke SSO application access", "sort": 5},
    {"lane": "ACCESS_REVOCATION", "title": "Transfer mailbox and OneDrive data", "sort": 6},
    {"lane": "ACCESS_REVOCATION", "title": "Remove from distribution lists", "sort": 7},
    # DEVICE_RETURN
    {"lane": "DEVICE_RETURN", "title": "Generate return shipping label", "sort": 1},
    {"lane": "DEVICE_RETURN", "title": "Ship laptop back to IT", "sort": 2},
    {"lane": "DEVICE_RETURN", "title": "Wipe and reimage returned device", "sort": 3},
    {"lane": "DEVICE_RETURN", "title": "Return all company peripherals", "sort": 4},
    # HR_ADMIN
    {"lane": "HR_ADMIN", "title": "Process final paycheck", "sort": 1},
    {"lane": "HR_ADMIN", "title": "Terminate benefits enrollment", "sort": 2},
    {"lane": "HR_ADMIN", "title": "Send COBRA notification", "sort": 3},
    {"lane": "HR_ADMIN", "title": "Collect signed separation agreement", "sort": 4},
    {"lane": "HR_ADMIN", "title": "Conduct exit interview", "sort": 5},
    {"lane": "HR_ADMIN", "title": "Archive employee record", "sort": 6},
]

OFFBOARDING_TASKS = [
    {"title": "Revoke all access and licenses", "category": "ACCESS", "priority": "CRITICAL"},
    {"title": "Generate device return shipping label", "category": "EQUIPMENT", "priority": "HIGH"},
    {"title": "Backup employee data and mailbox", "category": "ACCESS", "priority": "HIGH"},
    {"title": "Process final payroll", "category": "CUSTOM", "priority": "HIGH"},
    {"title": "Conduct exit interview", "category": "CUSTOM", "priority": "MEDIUM"},
]


class OffboardingService:

    @staticmethod
    async def start(
        session: AsyncSession,
        data: OffboardingStart,
        actor_id: str | None = None,
    ) -> OffboardingResponse:
        emp_result = await session.execute(
            select(Employee).where(Employee.id == data.employee_id)
        )
        employee = emp_result.scalar_one_or_none()
        if not employee:
            raise NotFoundError("Employee", data.employee_id)
        if employee.status in (EmployeeStatus.OFFBOARDING, EmployeeStatus.OFFBOARDED):
            raise BusinessRuleError(f"Employee already in '{employee.status.value}' status")

        existing = await session.execute(
            select(Offboarding).where(Offboarding.employee_id == data.employee_id)
        )
        if existing.scalar_one_or_none():
            raise BusinessRuleError("Employee already has an offboarding record")

        now = datetime.now(timezone.utc)

        offboarding = Offboarding(
            employee_id=data.employee_id,
            status=OffboardingStatus.IN_PROGRESS,
            initiated_by=uuid.UUID(actor_id) if actor_id else None,
            last_working_day=data.last_working_day,
            start_date=now,
        )
        session.add(offboarding)
        await session.flush()

        # Create default items
        for item_def in DEFAULT_ITEMS:
            item = OffboardingItem(
                offboarding_id=offboarding.id,
                lane=OffboardingLane(item_def["lane"]),
                title=item_def["title"],
                sort_order=item_def["sort"],
            )
            session.add(item)

        # Create tasks
        for task_def in OFFBOARDING_TASKS:
            task = Task(
                title=task_def["title"],
                category=TaskCategory(task_def["category"]),
                priority=TaskPriority(task_def["priority"]),
                status=TaskStatus.PENDING,
                context=TaskContext.OFFBOARDING,
                employee_id=data.employee_id,
            )
            session.add(task)

        employee.status = EmployeeStatus.OFFBOARDING
        if data.last_working_day:
            employee.last_working_day = data.last_working_day

        await session.flush()

        await event_bus.emit(
            Events.OFFBOARDING_STARTED,
            {
                "id": offboarding.id,
                "employee_id": data.employee_id,
                "employee_code": employee.employee_code,
                "employee_name": employee.full_name,
                "last_working_day": str(data.last_working_day) if data.last_working_day else None,
            },
            actor_id=actor_id,
        )

        return await OffboardingService.get(session, offboarding.id)

    @staticmethod
    async def get(session: AsyncSession, offboarding_id: str) -> OffboardingResponse:
        result = await session.execute(
            select(Offboarding)
            .options(selectinload(Offboarding.items), selectinload(Offboarding.employee))
            .where(Offboarding.id == offboarding_id)
        )
        ob = result.scalar_one_or_none()
        if not ob:
            raise NotFoundError("Offboarding", offboarding_id)

        total = len(ob.items)
        done = sum(1 for i in ob.items if i.is_done)
        progress = (done / total * 100) if total else 0

        resp = OffboardingResponse.model_validate(ob)
        resp.progress_percent = round(progress, 1)
        return resp

    @staticmethod
    async def toggle_item(
        session: AsyncSession,
        item_id: str,
        data: OffboardingItemToggle,
        actor_id: str | None = None,
    ) -> OffboardingResponse:
        result = await session.execute(
            select(OffboardingItem)
            .options(selectinload(OffboardingItem.offboarding))
            .where(OffboardingItem.id == item_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            raise NotFoundError("OffboardingItem", item_id)

        now = datetime.now(timezone.utc)
        item.is_done = data.is_done
        item.completed_at = now if data.is_done else None
        item.completed_by = uuid.UUID(actor_id) if actor_id else None

        await event_bus.emit(
            Events.OFFBOARDING_ITEM_TOGGLED,
            {
                "item_id": item_id,
                "title": item.title,
                "lane": item.lane.value,
                "is_done": data.is_done,
                "offboarding_id": item.offboarding_id,
            },
            actor_id=actor_id,
        )

        # Check full completion
        offboarding_id = item.offboarding_id
        all_items = await session.execute(
            select(OffboardingItem).where(OffboardingItem.offboarding_id == offboarding_id)
        )
        all_done = all(i.is_done for i in all_items.scalars().all())

        if all_done:
            ob_result = await session.execute(
                select(Offboarding).where(Offboarding.id == offboarding_id)
            )
            offboarding = ob_result.scalar_one()
            offboarding.status = OffboardingStatus.COMPLETED
            offboarding.end_date = now

            emp_result = await session.execute(
                select(Employee).where(Employee.id == offboarding.employee_id)
            )
            employee = emp_result.scalar_one()
            employee.status = EmployeeStatus.OFFBOARDED

            await event_bus.emit(
                Events.OFFBOARDING_COMPLETED,
                {"id": offboarding_id, "employee_id": offboarding.employee_id},
                actor_id=actor_id,
            )

        await session.flush()
        return await OffboardingService.get(session, offboarding_id)

    @staticmethod
    async def list(
        session: AsyncSession,
        filters: OffboardingListFilters,
    ) -> PaginatedResponse[OffboardingResponse]:
        query = select(Offboarding).options(
            selectinload(Offboarding.items),
            selectinload(Offboarding.employee),
        )
        if filters.status:
            query = query.where(Offboarding.status == OffboardingStatus(filters.status))
        if filters.cursor:
            from app.core.pagination import decode_cursor
            query = query.where(Offboarding.id > decode_cursor(filters.cursor))

        query = query.order_by(Offboarding.created_at.desc()).limit(filters.limit + 1)
        result = await session.execute(query)
        rows = list(result.scalars().all())
        has_next = len(rows) > filters.limit
        items = rows[:filters.limit]

        responses = []
        for ob in items:
            total = len(ob.items)
            done = sum(1 for i in ob.items if i.is_done)
            resp = OffboardingResponse.model_validate(ob)
            resp.progress_percent = round((done / total * 100) if total else 0, 1)
            responses.append(resp)

        return PaginatedResponse(
            items=responses,
            page_info=PageInfo(
                has_next=has_next,
                has_prev=filters.cursor is not None,
                next_cursor=encode_cursor(items[-1].id) if has_next and items else None,
            ),
        )
