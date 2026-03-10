"""Employee and Department routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import PaginatedResponse
from app.schemas.employee import (
    DepartmentCreate,
    DepartmentResponse,
    EmployeeCreate,
    EmployeeListFilters,
    EmployeeResponse,
    EmployeeUpdate,
)
from app.services.employee_service import DepartmentService, EmployeeService

router = APIRouter(prefix="/employees", tags=["Employees"])


@router.get("", response_model=PaginatedResponse[EmployeeResponse])
async def list_employees(
    status: str | None = None,
    department_id: str | None = None,
    manager_id: str | None = None,
    search: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = None,
    user: CurrentUser = Depends(require_permission("employees.list")),
    db: AsyncSession = Depends(get_db),
):
    filters = EmployeeListFilters(
        status=status, department_id=department_id, manager_id=manager_id,
        search=search, limit=limit, cursor=cursor,
    )
    return await EmployeeService.list(db, filters)


@router.post("", response_model=EmployeeResponse, status_code=201)
async def create_employee(
    data: EmployeeCreate,
    user: CurrentUser = Depends(require_permission("employees.create")),
    db: AsyncSession = Depends(get_db),
):
    return await EmployeeService.create(db, data, actor_id=user.user_id)


@router.get("/{employee_id}", response_model=EmployeeResponse)
async def get_employee(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("employees.read")),
    db: AsyncSession = Depends(get_db),
):
    return await EmployeeService.get(db, employee_id)


@router.put("/{employee_id}", response_model=EmployeeResponse)
async def update_employee(
    employee_id: str,
    data: EmployeeUpdate,
    user: CurrentUser = Depends(require_permission("employees.update")),
    db: AsyncSession = Depends(get_db),
):
    return await EmployeeService.update(db, employee_id, data, actor_id=user.user_id)


@router.delete("/{employee_id}", status_code=204)
async def delete_employee(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("employees.delete")),
    db: AsyncSession = Depends(get_db),
):
    await EmployeeService.delete(db, employee_id, actor_id=user.user_id)


# ── Departments ──────────────────────────────────────────

dept_router = APIRouter(prefix="/departments", tags=["Departments"])


@dept_router.get("", response_model=list[DepartmentResponse])
async def list_departments(
    user: CurrentUser = Depends(require_permission("departments.list")),
    db: AsyncSession = Depends(get_db),
):
    return await DepartmentService.list(db)


@dept_router.post("", response_model=DepartmentResponse, status_code=201)
async def create_department(
    data: DepartmentCreate,
    user: CurrentUser = Depends(require_permission("departments.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await DepartmentService.create(db, data)
