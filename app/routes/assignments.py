"""
Task Assignment Routes — configure auto-assignment rules, reassign tasks, transfer workloads.

Endpoints:
  # Assignment Rules (global config)
  GET    /assignments/rules              → List all rules
  POST   /assignments/rules              → Create rule
  PUT    /assignments/rules/{id}         → Update rule
  DELETE /assignments/rules/{id}         → Delete rule

  # Eligible Assignees (for dropdown)
  GET    /assignments/eligible           → List eligible employees + workload

  # Task Reassignment
  PUT    /tasks/{id}/assign              → Reassign task to a different person
  PUT    /tasks/{id}/unassign            → Unassign (back to task board)

  # Bulk Transfer
  POST   /assignments/transfer           → Transfer all open tasks between employees

  # Template Task Definitions
  GET    /onboarding/templates/{id}/tasks     → List task definitions
  POST   /onboarding/templates/{id}/tasks     → Add task definition
  PUT    /onboarding/templates/{id}/tasks/{tid} → Update task definition
  DELETE /onboarding/templates/{id}/tasks/{tid} → Delete task definition
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import NotFoundError
from app.core.auth import CurrentUser
from app.core.events import event_bus
from app.core.permissions import require_permission
from app.database import get_db
from app.models.assignment_rule import (
    AssignmentStrategy,
    OnboardingTaskDefinition,
    TaskAssignmentRule,
)
from app.models.onboarding import OnboardingTemplate
from app.models.task import Task, TaskStatus
from app.services.assignment_engine import get_eligible_assignees, transfer_tasks

router = APIRouter(tags=["Task Assignment"])


# ══════════════════════════════════════════════════════════
# SCHEMAS
# ══════════════════════════════════════════════════════════

class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    is_active: bool = True
    priority: int = 0
    task_category: str | None = None
    task_context: str | None = None
    strategy: str = "ROLE"
    target_employee_id: str | None = None
    target_role: str | None = None
    due_date_offset_days: int | None = None

class RuleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    priority: int | None = None
    task_category: str | None = None
    task_context: str | None = None
    strategy: str | None = None
    target_employee_id: str | None = None
    target_role: str | None = None
    due_date_offset_days: int | None = None

class TaskDefCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str | None = None
    category: str = "CUSTOM"
    priority: str = "MEDIUM"
    sort_order: int = 0
    assignee_id: str | None = None
    assign_to_role: str | None = None
    assign_to_manager: bool = False
    due_date_offset_days: int | None = None

class TaskDefUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    category: str | None = None
    priority: str | None = None
    sort_order: int | None = None
    assignee_id: str | None = None
    assign_to_role: str | None = None
    assign_to_manager: bool | None = None
    due_date_offset_days: int | None = None

class TaskAssign(BaseModel):
    assignee_id: str

class BulkTransfer(BaseModel):
    from_employee_id: str
    to_employee_id: str


# ══════════════════════════════════════════════════════════
# ASSIGNMENT RULES (global config)
# ══════════════════════════════════════════════════════════

@router.get("/assignments/rules")
async def list_rules(
    user: CurrentUser = Depends(require_permission("settings.view")),
    session: AsyncSession = Depends(get_db),
):
    """List all assignment rules, ordered by priority descending."""
    result = await session.execute(
        select(TaskAssignmentRule)
        .options(selectinload(TaskAssignmentRule.target_employee))
        .order_by(TaskAssignmentRule.priority.desc())
    )
    rules = result.scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "is_active": r.is_active,
            "priority": r.priority,
            "task_category": r.task_category,
            "task_context": r.task_context,
            "strategy": r.strategy.value,
            "target_employee_id": r.target_employee_id,
            "target_employee_name": r.target_employee.full_name if r.target_employee else None,
            "target_role": r.target_role,
            "due_date_offset_days": r.due_date_offset_days,
            "created_at": r.created_at,
        }
        for r in rules
    ]


@router.post("/assignments/rules", status_code=201)
async def create_rule(
    data: RuleCreate,
    user: CurrentUser = Depends(require_permission("settings.edit")),
    session: AsyncSession = Depends(get_db),
):
    """Create a new assignment rule."""
    rule = TaskAssignmentRule(
        name=data.name,
        description=data.description,
        is_active=data.is_active,
        priority=data.priority,
        task_category=data.task_category,
        task_context=data.task_context,
        strategy=AssignmentStrategy(data.strategy),
        target_employee_id=data.target_employee_id,
        target_role=data.target_role,
        due_date_offset_days=data.due_date_offset_days,
    )
    session.add(rule)
    await session.flush()
    return {"id": rule.id, "name": rule.name, "status": "created"}


@router.put("/assignments/rules/{rule_id}")
async def update_rule(
    rule_id: str,
    data: RuleUpdate,
    user: CurrentUser = Depends(require_permission("settings.edit")),
    session: AsyncSession = Depends(get_db),
):
    """Update an assignment rule."""
    result = await session.execute(
        select(TaskAssignmentRule).where(TaskAssignmentRule.id == rule_id)
    )
    rule = result.scalar_one_or_none()
    if not rule:
        raise NotFoundError("TaskAssignmentRule", rule_id)

    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "strategy" and value:
            value = AssignmentStrategy(value)
        setattr(rule, field, value)

    await session.flush()
    return {"id": rule.id, "name": rule.name, "status": "updated"}


@router.delete("/assignments/rules/{rule_id}", status_code=204)
async def delete_rule(
    rule_id: str,
    user: CurrentUser = Depends(require_permission("settings.edit")),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(
        select(TaskAssignmentRule).where(TaskAssignmentRule.id == rule_id)
    )
    rule = result.scalar_one_or_none()
    if not rule:
        raise NotFoundError("TaskAssignmentRule", rule_id)
    await session.delete(rule)


# ══════════════════════════════════════════════════════════
# ELIGIBLE ASSIGNEES (for dropdown)
# ══════════════════════════════════════════════════════════

@router.get("/assignments/eligible")
async def list_eligible(
    role: str | None = None,
    search: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    user: CurrentUser = Depends(require_permission("tasks.list")),
    session: AsyncSession = Depends(get_db),
):
    """
    Get employees eligible for task assignment with workload counts.
    Used by the assignee dropdown in the UI.

    Returns employees sorted by workload (least-loaded first).
    Each entry includes open_tasks count for workload awareness.
    """
    return await get_eligible_assignees(
        session, role_filter=role, search=search, limit=limit
    )


# ══════════════════════════════════════════════════════════
# TASK REASSIGNMENT
# ══════════════════════════════════════════════════════════

@router.put("/tasks/{task_id}/assign")
async def assign_task(
    task_id: str,
    data: TaskAssign,
    user: CurrentUser = Depends(require_permission("tasks.update")),
    session: AsyncSession = Depends(get_db),
):
    """
    Reassign a task to a different employee.
    Emits task.reassigned event for notifications.
    """
    result = await session.execute(
        select(Task).options(
            selectinload(Task.assignee), selectinload(Task.employee)
        ).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()
    if not task:
        raise NotFoundError("Task", task_id)

    old_assignee_id = task.assignee_id
    old_assignee_name = task.assignee.full_name if task.assignee else None

    # Verify new assignee exists and is active
    from app.models.employee import Employee, EmployeeStatus
    new_result = await session.execute(
        select(Employee).where(
            Employee.id == data.assignee_id,
            Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ONBOARDING]),
        )
    )
    new_assignee = new_result.scalar_one_or_none()
    if not new_assignee:
        raise NotFoundError("Employee (active)", data.assignee_id)

    task.assignee_id = data.assignee_id
    await session.flush()

    await event_bus.emit("task.reassigned", {
        "task_id": task_id,
        "task_title": task.title,
        "old_assignee_id": old_assignee_id,
        "old_assignee_name": old_assignee_name,
        "new_assignee_id": new_assignee.id,
        "new_assignee_name": new_assignee.full_name,
        "employee_id": task.employee_id,
    }, actor_id=user.user_id)

    return {
        "task_id": task_id,
        "assignee_id": new_assignee.id,
        "assignee_name": new_assignee.full_name,
        "status": "reassigned",
    }


@router.put("/tasks/{task_id}/unassign")
async def unassign_task(
    task_id: str,
    user: CurrentUser = Depends(require_permission("tasks.update")),
    session: AsyncSession = Depends(get_db),
):
    """Unassign a task — puts it back on the task board for manual pickup."""
    result = await session.execute(select(Task).where(Task.id == task_id))
    task = result.scalar_one_or_none()
    if not task:
        raise NotFoundError("Task", task_id)

    task.assignee_id = None
    await session.flush()

    return {"task_id": task_id, "assignee_id": None, "status": "unassigned"}


# ══════════════════════════════════════════════════════════
# BULK TRANSFER
# ══════════════════════════════════════════════════════════

@router.post("/assignments/transfer")
async def bulk_transfer(
    data: BulkTransfer,
    user: CurrentUser = Depends(require_permission("tasks.update")),
    session: AsyncSession = Depends(get_db),
):
    """
    Transfer all open tasks from one employee to another.
    Use when someone goes on leave, transfers teams, or is offboarded.
    """
    return await transfer_tasks(
        session,
        data.from_employee_id,
        data.to_employee_id,
        actor_id=user.user_id,
    )


# ══════════════════════════════════════════════════════════
# TEMPLATE TASK DEFINITIONS
# ══════════════════════════════════════════════════════════

@router.get("/onboarding/templates/{template_id}/tasks")
async def list_template_tasks(
    template_id: str,
    user: CurrentUser = Depends(require_permission("onboarding.list")),
    session: AsyncSession = Depends(get_db),
):
    """List task definitions for an onboarding template."""
    result = await session.execute(
        select(OnboardingTaskDefinition)
        .options(selectinload(OnboardingTaskDefinition.assignee))
        .where(OnboardingTaskDefinition.template_id == template_id)
        .order_by(OnboardingTaskDefinition.sort_order)
    )
    defs = result.scalars().all()
    return [
        {
            "id": d.id,
            "title": d.title,
            "description": d.description,
            "category": d.category,
            "priority": d.priority,
            "sort_order": d.sort_order,
            "assignee_id": d.assignee_id,
            "assignee_name": d.assignee.full_name if d.assignee else None,
            "assign_to_role": d.assign_to_role,
            "assign_to_manager": d.assign_to_manager,
            "due_date_offset_days": d.due_date_offset_days,
        }
        for d in defs
    ]


@router.post("/onboarding/templates/{template_id}/tasks", status_code=201)
async def create_template_task(
    template_id: str,
    data: TaskDefCreate,
    user: CurrentUser = Depends(require_permission("onboarding.update")),
    session: AsyncSession = Depends(get_db),
):
    """Add a task definition to an onboarding template."""
    tmpl = await session.execute(
        select(OnboardingTemplate).where(OnboardingTemplate.id == template_id)
    )
    if not tmpl.scalar_one_or_none():
        raise NotFoundError("OnboardingTemplate", template_id)

    task_def = OnboardingTaskDefinition(
        template_id=template_id,
        title=data.title,
        description=data.description,
        category=data.category,
        priority=data.priority,
        sort_order=data.sort_order,
        assignee_id=data.assignee_id,
        assign_to_role=data.assign_to_role,
        assign_to_manager=data.assign_to_manager,
        due_date_offset_days=data.due_date_offset_days,
    )
    session.add(task_def)
    await session.flush()
    return {"id": task_def.id, "title": task_def.title, "status": "created"}


@router.put("/onboarding/templates/{template_id}/tasks/{task_def_id}")
async def update_template_task(
    template_id: str,
    task_def_id: str,
    data: TaskDefUpdate,
    user: CurrentUser = Depends(require_permission("onboarding.update")),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(
        select(OnboardingTaskDefinition).where(
            OnboardingTaskDefinition.id == task_def_id,
            OnboardingTaskDefinition.template_id == template_id,
        )
    )
    task_def = result.scalar_one_or_none()
    if not task_def:
        raise NotFoundError("OnboardingTaskDefinition", task_def_id)

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(task_def, field, value)

    await session.flush()
    return {"id": task_def.id, "title": task_def.title, "status": "updated"}


@router.delete("/onboarding/templates/{template_id}/tasks/{task_def_id}", status_code=204)
async def delete_template_task(
    template_id: str,
    task_def_id: str,
    user: CurrentUser = Depends(require_permission("onboarding.update")),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(
        select(OnboardingTaskDefinition).where(
            OnboardingTaskDefinition.id == task_def_id,
            OnboardingTaskDefinition.template_id == template_id,
        )
    )
    task_def = result.scalar_one_or_none()
    if not task_def:
        raise NotFoundError("OnboardingTaskDefinition", task_def_id)
    await session.delete(task_def)
