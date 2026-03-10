"""
Task Assignment Engine — Auto-routes tasks to the right person.

Resolution chain (first match wins):
  1. Template-level direct assignee (specific person baked into task definition)
  2. Template-level assign_to_manager (employee's direct manager)
  3. Template-level assign_to_role (e.g., "IT" → least-loaded IT person)
  4. Global assignment rules (category/context → strategy)
  5. Fallback: unassigned (goes to task board)

Workload balancing:
  When multiple people share a role, picks the one with fewest
  open tasks (PENDING + IN_PROGRESS). Tie-breaks by name.

Edge case handling:
  - Assignee on leave/offboarded → skipped, next candidate picked
  - No one with role → unassigned + warning in result
  - Employee has no manager → rule skipped, falls through
  - All candidates overloaded → still picks least-loaded
"""
import logging
from datetime import date, timedelta, datetime, timezone
from typing import Optional

from sqlalchemy import func, select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.assignment_rule import (
    AssignmentStrategy,
    OnboardingTaskDefinition,
    TaskAssignmentRule,
)
from app.models.employee import Employee, EmployeeStatus
from app.models.task import Task, TaskCategory, TaskContext, TaskPriority, TaskStatus
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)


class AssignmentResult:
    """Result of resolving a task assignment."""
    def __init__(
        self,
        assignee_id: str | None = None,
        assignee_name: str | None = None,
        source: str = "unassigned",
        due_date: date | None = None,
        warning: str | None = None,
    ):
        self.assignee_id = assignee_id
        self.assignee_name = assignee_name
        self.source = source        # "template", "rule:<name>", "manager", "unassigned"
        self.due_date = due_date
        self.warning = warning


async def resolve_assignment(
    session: AsyncSession,
    *,
    category: str,
    context: str = "ONBOARDING",
    employee: Employee,
    task_def: OnboardingTaskDefinition | None = None,
) -> AssignmentResult:
    """
    Resolve who should be assigned a task.

    Args:
        session: DB session
        category: Task category (ACCESS, EQUIPMENT, LICENSE, etc.)
        context: Task context (ONBOARDING, OFFBOARDING, etc.)
        employee: The employee being onboarded (the task is FOR them)
        task_def: Optional template-level task definition with overrides
    """
    result = AssignmentResult()

    # Calculate due date from employee start_date
    offset_days = None

    # ── Step 1: Template-level overrides ──────────────────
    if task_def:
        offset_days = task_def.due_date_offset_days

        # Direct assignee
        if task_def.assignee_id:
            assignee = await _get_active_employee(session, task_def.assignee_id)
            if assignee:
                result.assignee_id = assignee.id
                result.assignee_name = assignee.full_name
                result.source = "template:direct"
                result.due_date = _calc_due_date(employee.start_date, offset_days)
                return result
            else:
                result.warning = f"Template assignee not active, falling through"
                logger.warning(f"Template assignee {task_def.assignee_id} not active")

        # Manager
        if task_def.assign_to_manager:
            mgr = await _resolve_manager(session, employee)
            if mgr:
                result.assignee_id = mgr.id
                result.assignee_name = mgr.full_name
                result.source = "template:manager"
                result.due_date = _calc_due_date(employee.start_date, offset_days)
                return result

        # Role
        if task_def.assign_to_role:
            assignee = await _resolve_by_role(session, task_def.assign_to_role)
            if assignee:
                result.assignee_id = assignee.id
                result.assignee_name = assignee.full_name
                result.source = f"template:role:{task_def.assign_to_role}"
                result.due_date = _calc_due_date(employee.start_date, offset_days)
                return result
            else:
                result.warning = f"No active employee with role '{task_def.assign_to_role}'"

    # ── Step 2: Global assignment rules ───────────────────
    rules = await _get_matching_rules(session, category, context)

    for rule in rules:
        offset_days = offset_days or rule.due_date_offset_days

        if rule.strategy == AssignmentStrategy.SPECIFIC_EMPLOYEE:
            if rule.target_employee_id:
                assignee = await _get_active_employee(session, rule.target_employee_id)
                if assignee:
                    result.assignee_id = assignee.id
                    result.assignee_name = assignee.full_name
                    result.source = f"rule:{rule.name}"
                    result.due_date = _calc_due_date(employee.start_date, offset_days)
                    return result

        elif rule.strategy == AssignmentStrategy.ROLE:
            if rule.target_role:
                assignee = await _resolve_by_role(session, rule.target_role)
                if assignee:
                    result.assignee_id = assignee.id
                    result.assignee_name = assignee.full_name
                    result.source = f"rule:{rule.name}"
                    result.due_date = _calc_due_date(employee.start_date, offset_days)
                    return result

        elif rule.strategy == AssignmentStrategy.MANAGER:
            mgr = await _resolve_manager(session, employee)
            if mgr:
                result.assignee_id = mgr.id
                result.assignee_name = mgr.full_name
                result.source = f"rule:{rule.name}"
                result.due_date = _calc_due_date(employee.start_date, offset_days)
                return result

        elif rule.strategy == AssignmentStrategy.UNASSIGNED:
            result.source = f"rule:{rule.name}:unassigned"
            result.due_date = _calc_due_date(employee.start_date, offset_days)
            return result

    # ── Step 3: Fallback — manager ────────────────────────
    mgr = await _resolve_manager(session, employee)
    if mgr:
        result.assignee_id = mgr.id
        result.assignee_name = mgr.full_name
        result.source = "fallback:manager"
        result.due_date = _calc_due_date(employee.start_date, offset_days)
        return result

    # ── Step 4: Unassigned ────────────────────────────────
    result.source = "unassigned"
    result.due_date = _calc_due_date(employee.start_date, offset_days)
    if not result.warning:
        result.warning = f"No assignment rule matched for category '{category}'"
    return result


# ══════════════════════════════════════════════════════════
# RESOLUTION HELPERS
# ══════════════════════════════════════════════════════════

async def _get_active_employee(session: AsyncSession, employee_id: str) -> Employee | None:
    """Get employee if they're ACTIVE (not on leave, not offboarded)."""
    result = await session.execute(
        select(Employee).where(
            Employee.id == employee_id,
            Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ONBOARDING]),
        )
    )
    return result.scalar_one_or_none()


async def _resolve_manager(session: AsyncSession, employee: Employee) -> Employee | None:
    """Get the employee's manager if they're active."""
    if not employee.manager_id:
        return None
    return await _get_active_employee(session, employee.manager_id)


async def _resolve_by_role(session: AsyncSession, role_name: str) -> Employee | None:
    """
    Find the least-loaded active employee with the given role.
    Joins Employee → User to check role. Counts open tasks.
    """
    try:
        role = UserRole(role_name)
    except ValueError:
        logger.warning(f"Unknown role '{role_name}' in assignment rule")
        return None

    # Subquery: count open tasks per assignee
    open_task_count = (
        select(
            Task.assignee_id,
            func.count(Task.id).label("open_count"),
        )
        .where(Task.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]))
        .group_by(Task.assignee_id)
        .subquery()
    )

    # Find active employees with the role, ordered by workload
    query = (
        select(Employee)
        .join(User, User.employee_id == Employee.id)
        .outerjoin(open_task_count, open_task_count.c.assignee_id == Employee.id)
        .where(
            User.role == role,
            User.is_active == True,
            Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ONBOARDING]),
        )
        .order_by(
            func.coalesce(open_task_count.c.open_count, 0).asc(),
            Employee.first_name.asc(),
        )
        .limit(1)
    )

    result = await session.execute(query)
    return result.scalar_one_or_none()


async def _get_matching_rules(
    session: AsyncSession, category: str, context: str
) -> list[TaskAssignmentRule]:
    """Get all active rules that match the category/context, ordered by priority desc."""
    result = await session.execute(
        select(TaskAssignmentRule)
        .where(
            TaskAssignmentRule.is_active == True,
            or_(
                TaskAssignmentRule.task_category == None,
                TaskAssignmentRule.task_category == category,
            ),
            or_(
                TaskAssignmentRule.task_context == None,
                TaskAssignmentRule.task_context == context,
            ),
        )
        .order_by(TaskAssignmentRule.priority.desc())
    )
    return list(result.scalars().all())


def _calc_due_date(start_date: date | None, offset_days: int | None) -> date | None:
    """Calculate due date from start_date + offset. Negative = before start."""
    if not start_date or offset_days is None:
        return None
    if isinstance(start_date, datetime):
        start_date = start_date.date() if hasattr(start_date, 'date') else start_date
    return start_date + timedelta(days=offset_days)


# ══════════════════════════════════════════════════════════
# ELIGIBLE ASSIGNEES (for dropdown)
# ══════════════════════════════════════════════════════════

async def get_eligible_assignees(
    session: AsyncSession,
    *,
    role_filter: str | None = None,
    search: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """
    Get all active employees eligible for task assignment.
    Returns with workload count for the UI dropdown.
    """
    open_task_count = (
        select(
            Task.assignee_id,
            func.count(Task.id).label("open_count"),
        )
        .where(Task.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]))
        .group_by(Task.assignee_id)
        .subquery()
    )

    query = (
        select(
            Employee.id,
            Employee.first_name,
            Employee.last_name,
            Employee.email,
            Employee.job_title,
            Employee.department_id,
            User.role,
            func.coalesce(open_task_count.c.open_count, 0).label("open_tasks"),
        )
        .join(User, User.employee_id == Employee.id)
        .outerjoin(open_task_count, open_task_count.c.assignee_id == Employee.id)
        .where(
            User.is_active == True,
            Employee.status.in_([EmployeeStatus.ACTIVE, EmployeeStatus.ONBOARDING]),
        )
    )

    if role_filter:
        try:
            query = query.where(User.role == UserRole(role_filter))
        except ValueError:
            pass

    if search:
        term = f"%{search}%"
        query = query.where(
            or_(
                Employee.first_name.ilike(term),
                Employee.last_name.ilike(term),
                Employee.email.ilike(term),
                Employee.job_title.ilike(term),
            )
        )

    query = query.order_by(
        func.coalesce(open_task_count.c.open_count, 0).asc(),
        Employee.first_name.asc(),
    ).limit(limit)

    result = await session.execute(query)
    rows = result.all()

    return [
        {
            "id": r.id,
            "first_name": r.first_name,
            "last_name": r.last_name,
            "name": f"{r.first_name} {r.last_name}",
            "email": r.email,
            "job_title": r.job_title,
            "role": r.role.value if r.role else None,
            "open_tasks": r.open_tasks,
        }
        for r in rows
    ]


# ══════════════════════════════════════════════════════════
# BULK OPERATIONS
# ══════════════════════════════════════════════════════════

async def transfer_tasks(
    session: AsyncSession,
    from_employee_id: str,
    to_employee_id: str,
    *,
    actor_id: str | None = None,
) -> dict:
    """
    Transfer all open tasks from one assignee to another.
    Used when someone leaves or goes on extended leave.
    """
    from app.core.events import event_bus

    # Verify both employees exist and target is active
    target = await _get_active_employee(session, to_employee_id)
    if not target:
        from app.core import NotFoundError
        raise NotFoundError("Target employee", to_employee_id)

    # Find all open tasks assigned to source
    result = await session.execute(
        select(Task).where(
            Task.assignee_id == from_employee_id,
            Task.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED]),
        )
    )
    tasks = list(result.scalars().all())

    now = datetime.now(timezone.utc)
    for task in tasks:
        task.assignee_id = to_employee_id

    await session.flush()

    await event_bus.emit("tasks.bulk_transferred", {
        "from_employee_id": from_employee_id,
        "to_employee_id": to_employee_id,
        "to_employee_name": target.full_name,
        "count": len(tasks),
    }, actor_id=actor_id)

    logger.info(f"Transferred {len(tasks)} tasks from {from_employee_id} → {target.full_name}")

    return {
        "transferred": len(tasks),
        "from_employee_id": from_employee_id,
        "to_employee_id": to_employee_id,
        "to_employee_name": target.full_name,
    }
