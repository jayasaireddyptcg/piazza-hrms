"""Device Service — inventory management, assignment, and return tracking."""
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import BusinessRuleError, NotFoundError
from app.core.events import Events, event_bus
from app.core.pagination import encode_cursor
from app.models.device import Device, DeviceAssignment, DeviceCondition, DeviceStatus
from app.models.employee import Employee
from app.schemas import PaginatedResponse, PageInfo
from app.schemas.device import (
    DeviceAssign,
    DeviceCreate,
    DeviceListFilters,
    DeviceResponse,
    DeviceReturn,
    DeviceUpdate,
    AssignmentBrief,
)


class DeviceService:

    @staticmethod
    async def create(
        session: AsyncSession, data: DeviceCreate, actor_id: str | None = None
    ) -> DeviceResponse:
        device = Device(
            name=data.name,
            category=data.category,
            serial_number=data.serial_number,
            asset_tag=data.asset_tag,
            manufacturer=data.manufacturer,
            model=data.model,
            condition=DeviceCondition(data.condition),
            cost=data.cost,
            purchase_date=data.purchase_date,
            warranty_expiry=data.warranty_expiry,
            notes=data.notes,
        )
        session.add(device)
        await session.flush()

        await event_bus.emit(
            Events.DEVICE_CREATED,
            {"id": device.id, "name": data.name, "category": data.category, "asset_tag": data.asset_tag},
            actor_id=actor_id,
        )
        return await DeviceService.get(session, device.id)

    @staticmethod
    async def get(session: AsyncSession, device_id: str) -> DeviceResponse:
        result = await session.execute(
            select(Device)
            .options(selectinload(Device.assignments).selectinload(DeviceAssignment.employee))
            .where(Device.id == device_id)
        )
        device = result.scalar_one_or_none()
        if not device:
            raise NotFoundError("Device", device_id)

        active = device.active_assignment
        active_brief = None
        if active:
            active_brief = AssignmentBrief(
                id=active.id,
                employee_id=active.employee_id,
                employee_name=active.employee.full_name if active.employee else None,
                assigned_date=active.assigned_date,
                is_active=True,
            )

        resp = DeviceResponse.model_validate(device)
        resp.active_assignment = active_brief
        return resp

    @staticmethod
    async def assign(
        session: AsyncSession,
        device_id: str,
        data: DeviceAssign,
        actor_id: str | None = None,
    ) -> DeviceResponse:
        device_result = await session.execute(
            select(Device).options(selectinload(Device.assignments)).where(Device.id == device_id)
        )
        device = device_result.scalar_one_or_none()
        if not device:
            raise NotFoundError("Device", device_id)

        emp_result = await session.execute(
            select(Employee).where(Employee.id == data.employee_id)
        )
        if not emp_result.scalar_one_or_none():
            raise NotFoundError("Employee", data.employee_id)

        if device.status == DeviceStatus.RETIRED:
            raise BusinessRuleError("Cannot assign a retired device")

        now = datetime.now(timezone.utc)

        # End any active assignment
        for a in device.assignments:
            if a.is_active:
                a.is_active = False
                a.returned_date = now

        assignment = DeviceAssignment(
            device_id=device_id,
            employee_id=data.employee_id,
            assigned_date=now,
            is_active=True,
            notes=data.notes,
        )
        session.add(assignment)
        device.status = DeviceStatus.IN_USE
        await session.flush()

        await event_bus.emit(
            Events.DEVICE_ASSIGNED,
            {
                "device_id": device_id,
                "device_name": device.name,
                "employee_id": data.employee_id,
                "assignment_id": assignment.id,
            },
            actor_id=actor_id,
        )
        return await DeviceService.get(session, device_id)

    @staticmethod
    async def return_device(
        session: AsyncSession,
        device_id: str,
        data: DeviceReturn,
        actor_id: str | None = None,
    ) -> DeviceResponse:
        device_result = await session.execute(
            select(Device).options(selectinload(Device.assignments)).where(Device.id == device_id)
        )
        device = device_result.scalar_one_or_none()
        if not device:
            raise NotFoundError("Device", device_id)

        now = datetime.now(timezone.utc)
        returned = False
        for a in device.assignments:
            if a.is_active:
                a.is_active = False
                a.returned_date = now
                a.return_label = data.return_label
                a.tracking_number = data.tracking_number
                if data.notes:
                    a.notes = data.notes
                returned = True

        if not returned:
            raise BusinessRuleError("No active assignment found for this device")

        device.status = DeviceStatus.AVAILABLE
        await session.flush()

        await event_bus.emit(
            Events.DEVICE_RETURNED,
            {"device_id": device_id, "device_name": device.name},
            actor_id=actor_id,
        )
        return await DeviceService.get(session, device_id)

    @staticmethod
    async def update(
        session: AsyncSession, device_id: str, data: DeviceUpdate, actor_id: str | None = None
    ) -> DeviceResponse:
        result = await session.execute(select(Device).where(Device.id == device_id))
        device = result.scalar_one_or_none()
        if not device:
            raise NotFoundError("Device", device_id)

        for field, value in data.model_dump(exclude_unset=True).items():
            if field == "condition" and value:
                value = DeviceCondition(value)
            if field == "status" and value:
                value = DeviceStatus(value)
            setattr(device, field, value)

        await session.flush()
        return await DeviceService.get(session, device_id)

    @staticmethod
    async def list(
        session: AsyncSession, filters: DeviceListFilters
    ) -> PaginatedResponse[DeviceResponse]:
        query = select(Device).options(
            selectinload(Device.assignments).selectinload(DeviceAssignment.employee)
        )

        if filters.status:
            query = query.where(Device.status == DeviceStatus(filters.status))
        if filters.category:
            query = query.where(Device.category == filters.category)
        if filters.search:
            term = f"%{filters.search}%"
            query = query.where(
                or_(Device.name.ilike(term), Device.serial_number.ilike(term), Device.asset_tag.ilike(term))
            )

        if filters.cursor:
            from app.core.pagination import decode_cursor
            query = query.where(Device.id > decode_cursor(filters.cursor))

        total = None
        if not filters.cursor:
            count_result = await session.execute(select(func.count()).select_from(query.subquery()))
            total = count_result.scalar_one()

        query = query.order_by(Device.created_at.desc()).limit(filters.limit + 1)
        result = await session.execute(query)
        rows = list(result.scalars().all())
        has_next = len(rows) > filters.limit
        items = rows[:filters.limit]

        responses = []
        for d in items:
            active = d.active_assignment
            active_brief = None
            if active:
                active_brief = AssignmentBrief(
                    id=active.id, employee_id=active.employee_id,
                    employee_name=active.employee.full_name if active.employee else None,
                    assigned_date=active.assigned_date, is_active=True,
                )
            resp = DeviceResponse.model_validate(d)
            resp.active_assignment = active_brief
            responses.append(resp)

        return PaginatedResponse(
            items=responses,
            page_info=PageInfo(
                has_next=has_next, has_prev=filters.cursor is not None,
                next_cursor=encode_cursor(items[-1].id) if has_next and items else None,
                total=total,
            ),
        )
