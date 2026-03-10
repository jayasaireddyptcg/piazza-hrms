"""
Employee Service — CRUD, employee code generation, status management.
All mutations wrapped in transactions and emit events.
"""
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import ConflictError, NotFoundError, ValidationError
from app.core.auth import hash_password
from app.core.events import Events, event_bus
from app.core.pagination import encode_cursor
from app.models.department import Department
from app.models.employee import Employee, EmployeeStatus
from app.models.user import User, UserRole
from app.schemas.employee import (
    DepartmentCreate,
    DepartmentResponse,
    EmployeeCreate,
    EmployeeListFilters,
    EmployeeResponse,
    EmployeeUpdate,
)
from app.schemas import PaginatedResponse, PageInfo


class EmployeeService:

    @staticmethod
    async def _next_employee_code(session: AsyncSession) -> str:
        """Generate sequential employee code: EMP-10001, EMP-10002, ..."""
        result = await session.execute(
            select(func.max(Employee.employee_code))
        )
        last_code = result.scalar_one_or_none()
        if last_code:
            num = int(last_code.split("-")[1]) + 1
        else:
            num = 10001
        return f"EMP-{num}"

    @staticmethod
    async def create(
        session: AsyncSession,
        data: EmployeeCreate,
        actor_id: str | None = None,
    ) -> EmployeeResponse:
        """
        Create employee with optional user account.
        All DB writes happen in a single transaction.
        """
        # Validate email uniqueness
        existing = await session.execute(
            select(Employee).where(Employee.email == data.email)
        )
        if existing.scalar_one_or_none():
            raise ConflictError(f"Employee with email '{data.email}' already exists")

        # Validate department exists
        if data.department_id:
            dept = await session.execute(
                select(Department).where(Department.id == data.department_id)
            )
            if not dept.scalar_one_or_none():
                raise NotFoundError("Department", data.department_id)

        # Validate manager exists
        if data.manager_id:
            mgr = await session.execute(
                select(Employee).where(Employee.id == data.manager_id)
            )
            if not mgr.scalar_one_or_none():
                raise NotFoundError("Manager", data.manager_id)

        code = await EmployeeService._next_employee_code(session)

        employee = Employee(
            employee_code=code,
            first_name=data.first_name,
            last_name=data.last_name,
            email=data.email,
            phone=data.phone,
            date_of_birth=data.date_of_birth,
            hire_date=data.hire_date,
            start_date=data.start_date,
            job_title=data.job_title,
            department_id=data.department_id,
            manager_id=data.manager_id,
            address=data.address,
            city=data.city,
            state=data.state,
            zip_code=data.zip_code,
            country=data.country,
            emergency_name=data.emergency_name,
            emergency_phone=data.emergency_phone,
        )
        session.add(employee)
        await session.flush()

        # Optional: create linked user account
        if data.create_user_account and data.password:
            user = User(
                email=data.email,
                name=f"{data.first_name} {data.last_name}",
                password_hash=hash_password(data.password),
                role=UserRole.EMPLOYEE,
                employee_id=employee.id,
            )
            session.add(user)
            await session.flush()

        await event_bus.emit(
            Events.EMPLOYEE_CREATED,
            {
                "id": employee.id,
                "employee_code": code,
                "email": data.email,
                "first_name": data.first_name,
                "last_name": data.last_name,
                "department_id": data.department_id,
                "job_title": data.job_title,
            },
            actor_id=actor_id,
        )

        # Reload with relations
        return await EmployeeService.get(session, employee.id)

    @staticmethod
    async def get(session: AsyncSession, employee_id: str) -> EmployeeResponse:
        result = await session.execute(
            select(Employee)
            .options(selectinload(Employee.department), selectinload(Employee.manager))
            .where(Employee.id == employee_id)
        )
        emp = result.scalar_one_or_none()
        if not emp:
            raise NotFoundError("Employee", employee_id)
        return EmployeeResponse.model_validate(emp)

    @staticmethod
    async def list(
        session: AsyncSession,
        filters: EmployeeListFilters,
    ) -> PaginatedResponse[EmployeeResponse]:
        query = select(Employee).options(
            selectinload(Employee.department),
            selectinload(Employee.manager),
        )

        # Filters
        if filters.status:
            query = query.where(Employee.status == EmployeeStatus(filters.status))
        if filters.department_id:
            query = query.where(Employee.department_id == filters.department_id)
        if filters.manager_id:
            query = query.where(Employee.manager_id == filters.manager_id)
        if filters.search:
            term = f"%{filters.search}%"
            query = query.where(
                or_(
                    Employee.first_name.ilike(term),
                    Employee.last_name.ilike(term),
                    Employee.email.ilike(term),
                    Employee.employee_code.ilike(term),
                )
            )

        # Cursor pagination
        if filters.cursor:
            from app.core.pagination import decode_cursor
            cursor_id = decode_cursor(filters.cursor)
            query = query.where(Employee.id > cursor_id)

        # Count total (for first page only, skip if cursor provided)
        total = None
        if not filters.cursor:
            count_result = await session.execute(
                select(func.count()).select_from(query.subquery())
            )
            total = count_result.scalar_one()

        query = query.order_by(Employee.created_at.desc()).limit(filters.limit + 1)
        result = await session.execute(query)
        rows = list(result.scalars().all())

        has_next = len(rows) > filters.limit
        items = rows[:filters.limit]

        return PaginatedResponse(
            items=[EmployeeResponse.model_validate(e) for e in items],
            page_info=PageInfo(
                has_next=has_next,
                has_prev=filters.cursor is not None,
                next_cursor=encode_cursor(items[-1].id) if has_next and items else None,
                total=total,
            ),
        )

    @staticmethod
    async def update(
        session: AsyncSession,
        employee_id: str,
        data: EmployeeUpdate,
        actor_id: str | None = None,
    ) -> EmployeeResponse:
        result = await session.execute(
            select(Employee).where(Employee.id == employee_id)
        )
        emp = result.scalar_one_or_none()
        if not emp:
            raise NotFoundError("Employee", employee_id)

        old_status = emp.status
        changes = {}

        for field, value in data.model_dump(exclude_unset=True).items():
            if field == "status" and value:
                value = EmployeeStatus(value)
            old_val = getattr(emp, field)
            if old_val != value:
                changes[field] = {"old": str(old_val), "new": str(value)}
                setattr(emp, field, value)

        await session.flush()

        if changes:
            await event_bus.emit(
                Events.EMPLOYEE_UPDATED,
                {"id": employee_id, "changes": changes},
                actor_id=actor_id,
            )

        # Status change event
        if data.status and EmployeeStatus(data.status) != old_status:
            await event_bus.emit(
                Events.EMPLOYEE_STATUS_CHANGED,
                {
                    "id": employee_id,
                    "old_status": old_status.value,
                    "new_status": data.status,
                },
                actor_id=actor_id,
            )

        return await EmployeeService.get(session, employee_id)

    @staticmethod
    async def delete(
        session: AsyncSession,
        employee_id: str,
        actor_id: str | None = None,
    ) -> None:
        result = await session.execute(
            select(Employee).where(Employee.id == employee_id)
        )
        emp = result.scalar_one_or_none()
        if not emp:
            raise NotFoundError("Employee", employee_id)

        await event_bus.emit(
            Events.EMPLOYEE_DELETED,
            {"id": employee_id, "email": emp.email, "employee_code": emp.employee_code},
            actor_id=actor_id,
        )
        await session.delete(emp)


class DepartmentService:

    @staticmethod
    async def create(session: AsyncSession, data: DepartmentCreate) -> DepartmentResponse:
        existing = await session.execute(
            select(Department).where(Department.name == data.name)
        )
        if existing.scalar_one_or_none():
            raise ConflictError(f"Department '{data.name}' already exists")

        dept = Department(name=data.name, description=data.description)
        session.add(dept)
        await session.flush()
        return DepartmentResponse(
            id=dept.id, name=dept.name, description=dept.description,
            employee_count=0, created_at=dept.created_at,
        )

    @staticmethod
    async def list(session: AsyncSession) -> list[DepartmentResponse]:
        result = await session.execute(
            select(Department, func.count(Employee.id).label("emp_count"))
            .outerjoin(Employee, Employee.department_id == Department.id)
            .group_by(Department.id)
            .order_by(Department.name)
        )
        items = []
        for dept, count in result.all():
            items.append(DepartmentResponse(
                id=dept.id, name=dept.name, description=dept.description,
                employee_count=count, created_at=dept.created_at,
            ))
        return items
