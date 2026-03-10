"""Task Service — CRUD with status transitions and cascading logic."""
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import NotFoundError
from app.core.events import Events, event_bus
from app.core.pagination import encode_cursor
from app.models.task import Task, TaskCategory, TaskContext, TaskPriority, TaskStatus
from app.schemas import PaginatedResponse, PageInfo
from app.schemas.task import TaskCreate, TaskListFilters, TaskResponse, TaskUpdate


class TaskService:

    @staticmethod
    async def create(
        session: AsyncSession,
        data: TaskCreate,
        actor_id: str | None = None,
    ) -> TaskResponse:
        task = Task(
            title=data.title,
            description=data.description,
            category=TaskCategory(data.category),
            priority=TaskPriority(data.priority),
            context=TaskContext(data.context),
            due_date=data.due_date,
            employee_id=data.employee_id,
            assignee_id=data.assignee_id,
        )
        session.add(task)
        await session.flush()

        # Load assignee for email notification
        assignee = None
        if data.assignee_id:
            from app.models.employee import Employee
            aresult = await session.execute(select(Employee).where(Employee.id == data.assignee_id))
            assignee = aresult.scalar_one_or_none()

        await event_bus.emit(
            Events.TASK_CREATED,
            {
                "id": task.id,
                "task_title": data.title,
                "title": data.title,
                "description": data.description or "",
                "category": data.category,
                "priority": data.priority,
                "context": data.context,
                "employee_id": data.employee_id,
                "assignee_id": data.assignee_id,
                "assignee_email": assignee.email if data.assignee_id and assignee else None,
                "assignee_name": assignee.full_name if data.assignee_id and assignee else None,
                "due_date": str(data.due_date) if hasattr(data, "due_date") and data.due_date else None,
            },
            actor_id=actor_id,
        )

        return await TaskService.get(session, task.id)

    @staticmethod
    async def get(session: AsyncSession, task_id: str) -> TaskResponse:
        result = await session.execute(
            select(Task)
            .options(selectinload(Task.employee), selectinload(Task.assignee))
            .where(Task.id == task_id)
        )
        task = result.scalar_one_or_none()
        if not task:
            raise NotFoundError("Task", task_id)
        return TaskResponse.model_validate(task)

    @staticmethod
    async def update(
        session: AsyncSession,
        task_id: str,
        data: TaskUpdate,
        actor_id: str | None = None,
    ) -> TaskResponse:
        result = await session.execute(select(Task).where(Task.id == task_id))
        task = result.scalar_one_or_none()
        if not task:
            raise NotFoundError("Task", task_id)

        old_status = task.status
        now = datetime.now(timezone.utc)

        for field, value in data.model_dump(exclude_unset=True).items():
            if field == "status" and value:
                value = TaskStatus(value)
            if field == "category" and value:
                value = TaskCategory(value)
            if field == "priority" and value:
                value = TaskPriority(value)
            if field == "context" and value:
                value = TaskContext(value)
            setattr(task, field, value)

        # Auto-set completed_at
        if data.status:
            new_status = TaskStatus(data.status)
            if new_status == TaskStatus.DONE and old_status != TaskStatus.DONE:
                task.completed_at = now
            elif new_status != TaskStatus.DONE:
                task.completed_at = None

        await session.flush()

        # Emit appropriate events
        if data.status:
            new_status = TaskStatus(data.status)
            if new_status == TaskStatus.DONE and old_status != TaskStatus.DONE:
                await event_bus.emit(
                    Events.TASK_COMPLETED,
                    {"id": task_id, "title": task.title, "employee_id": task.employee_id},
                    actor_id=actor_id,
                )
            elif new_status == TaskStatus.BLOCKED:
                await event_bus.emit(
                    Events.TASK_BLOCKED,
                    {"id": task_id, "title": task.title, "reason": task.blocked_reason},
                    actor_id=actor_id,
                )
            else:
                await event_bus.emit(
                    Events.TASK_UPDATED,
                    {"id": task_id, "old_status": old_status.value, "new_status": new_status.value},
                    actor_id=actor_id,
                )
        else:
            await event_bus.emit(
                Events.TASK_UPDATED, {"id": task_id}, actor_id=actor_id
            )

        return await TaskService.get(session, task_id)

    @staticmethod
    async def delete(session: AsyncSession, task_id: str, actor_id: str | None = None) -> None:
        result = await session.execute(select(Task).where(Task.id == task_id))
        task = result.scalar_one_or_none()
        if not task:
            raise NotFoundError("Task", task_id)
        await event_bus.emit(
            Events.TASK_DELETED, {"id": task_id, "title": task.title}, actor_id=actor_id
        )
        await session.delete(task)

    @staticmethod
    async def list(
        session: AsyncSession,
        filters: TaskListFilters,
    ) -> PaginatedResponse[TaskResponse]:
        query = select(Task).options(
            selectinload(Task.employee), selectinload(Task.assignee)
        )

        if filters.status:
            query = query.where(Task.status == TaskStatus(filters.status))
        if filters.context:
            query = query.where(Task.context == TaskContext(filters.context))
        if filters.priority:
            query = query.where(Task.priority == TaskPriority(filters.priority))
        if filters.category:
            query = query.where(Task.category == TaskCategory(filters.category))
        if filters.assignee_id:
            query = query.where(Task.assignee_id == filters.assignee_id)
        if filters.employee_id:
            query = query.where(Task.employee_id == filters.employee_id)
        if filters.search:
            term = f"%{filters.search}%"
            query = query.where(or_(Task.title.ilike(term), Task.description.ilike(term)))

        if filters.cursor:
            from app.core.pagination import decode_cursor
            query = query.where(Task.id > decode_cursor(filters.cursor))

        total = None
        if not filters.cursor:
            count_result = await session.execute(
                select(func.count()).select_from(query.subquery())
            )
            total = count_result.scalar_one()

        query = query.order_by(Task.created_at.desc()).limit(filters.limit + 1)
        result = await session.execute(query)
        rows = list(result.scalars().all())
        has_next = len(rows) > filters.limit
        items = rows[:filters.limit]

        return PaginatedResponse(
            items=[TaskResponse.model_validate(t) for t in items],
            page_info=PageInfo(
                has_next=has_next,
                has_prev=filters.cursor is not None,
                next_cursor=encode_cursor(items[-1].id) if has_next and items else None,
                total=total,
            ),
        )
