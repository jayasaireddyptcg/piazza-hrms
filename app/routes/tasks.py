"""Task routes."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas import PaginatedResponse
from app.schemas.task import TaskCreate, TaskListFilters, TaskResponse, TaskUpdate
from app.services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.get("", response_model=PaginatedResponse[TaskResponse])
async def list_tasks(
    status: str | None = None,
    context: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    assignee_id: str | None = None,
    employee_id: str | None = None,
    search: str | None = None,
    limit: int = Query(25, ge=1, le=100),
    cursor: str | None = None,
    user: CurrentUser = Depends(require_permission("tasks.list")),
    db: AsyncSession = Depends(get_db),
):
    filters = TaskListFilters(
        status=status, context=context, priority=priority, category=category,
        assignee_id=assignee_id, employee_id=employee_id, search=search,
        limit=limit, cursor=cursor,
    )
    return await TaskService.list(db, filters)


@router.post("", response_model=TaskResponse, status_code=201)
async def create_task(
    data: TaskCreate,
    user: CurrentUser = Depends(require_permission("tasks.create")),
    db: AsyncSession = Depends(get_db),
):
    return await TaskService.create(db, data, actor_id=user.user_id)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    user: CurrentUser = Depends(require_permission("tasks.list")),
    db: AsyncSession = Depends(get_db),
):
    return await TaskService.get(db, task_id)


@router.put("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str,
    data: TaskUpdate,
    user: CurrentUser = Depends(require_permission("tasks.update")),
    db: AsyncSession = Depends(get_db),
):
    return await TaskService.update(db, task_id, data, actor_id=user.user_id)


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: str,
    user: CurrentUser = Depends(require_permission("tasks.delete")),
    db: AsyncSession = Depends(get_db),
):
    await TaskService.delete(db, task_id, actor_id=user.user_id)
