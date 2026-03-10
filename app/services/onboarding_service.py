"""
Onboarding Service — start from template, track progress, auto-complete.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import BusinessRuleError, NotFoundError
from app.core.events import Events, event_bus
from app.models.employee import Employee, EmployeeStatus
from app.models.onboarding import (
    Onboarding,
    OnboardingItem,
    OnboardingPhase,
    OnboardingStatus,
    OnboardingTemplate,
)
from app.models.task import Task, TaskCategory, TaskContext, TaskPriority, TaskStatus
from app.schemas.onboarding import (
    OnboardingItemToggle,
    OnboardingListFilters,
    OnboardingResponse,
    OnboardingStart,
)
from app.schemas import PaginatedResponse, PageInfo
from app.core.pagination import encode_cursor


from app.models.assignment_rule import OnboardingTaskDefinition
from app.services.assignment_engine import resolve_assignment


# Default task definitions (used only if template has none)
DEFAULT_ONBOARDING_TASKS = [
    {"title": "Create Azure AD / Entra ID account", "category": "ACCESS", "priority": "HIGH"},
    {"title": "Assign Microsoft 365 license", "category": "LICENSE", "priority": "HIGH"},
    {"title": "Provision laptop and ship to employee", "category": "EQUIPMENT", "priority": "CRITICAL"},
    {"title": "Create shipping label and track delivery", "category": "EQUIPMENT", "priority": "HIGH"},
    {"title": "Set up VPN and remote access", "category": "ACCESS", "priority": "MEDIUM"},
    {"title": "Enroll in benefits portal", "category": "CUSTOM", "priority": "MEDIUM"},
]


class OnboardingService:

    @staticmethod
    async def start(
        session: AsyncSession,
        data: OnboardingStart,
        actor_id: str | None = None,
    ) -> OnboardingResponse:
        """Start onboarding from a template — atomic operation."""
        # Verify employee
        emp_result = await session.execute(
            select(Employee).where(Employee.id == data.employee_id)
        )
        employee = emp_result.scalar_one_or_none()
        if not employee:
            raise NotFoundError("Employee", data.employee_id)
        if employee.status not in (EmployeeStatus.PRE_BOARDING,):
            raise BusinessRuleError(
                f"Cannot start onboarding for employee in '{employee.status.value}' status"
            )

        # Check for existing onboarding
        existing = await session.execute(
            select(Onboarding).where(Onboarding.employee_id == data.employee_id)
        )
        if existing.scalar_one_or_none():
            raise BusinessRuleError("Employee already has an onboarding record")

        # Load template
        if data.template_id:
            tmpl_result = await session.execute(
                select(OnboardingTemplate)
                .options(
                    selectinload(OnboardingTemplate.phases).selectinload(
                        __import__("app.models.onboarding", fromlist=["OnboardingTemplatePhase"]).OnboardingTemplatePhase.items
                    ),
                    selectinload(OnboardingTemplate.task_definitions),
                )
                .where(OnboardingTemplate.id == data.template_id)
            )
        else:
            tmpl_result = await session.execute(
                select(OnboardingTemplate)
                .options(
                    selectinload(OnboardingTemplate.phases).selectinload(
                        __import__("app.models.onboarding", fromlist=["OnboardingTemplatePhase"]).OnboardingTemplatePhase.items
                    ),
                    selectinload(OnboardingTemplate.task_definitions),
                )
                .where(OnboardingTemplate.is_default == True)
            )
        template = tmpl_result.scalar_one_or_none()
        if not template:
            raise NotFoundError("OnboardingTemplate", data.template_id or "default")

        now = datetime.now(timezone.utc)

        # Create onboarding
        onboarding = Onboarding(
            employee_id=data.employee_id,
            status=OnboardingStatus.IN_PROGRESS,
            start_date=now,
        )
        session.add(onboarding)
        await session.flush()

        # Create phases + items from template
        for tmpl_phase in sorted(template.phases, key=lambda p: p.sort_order):
            phase = OnboardingPhase(
                onboarding_id=onboarding.id,
                phase_num=tmpl_phase.phase_num,
                title=tmpl_phase.title,
                icon=tmpl_phase.icon,
                color=tmpl_phase.color,
            )
            session.add(phase)
            await session.flush()

            for tmpl_item in tmpl_phase.items:
                item = OnboardingItem(
                    phase_id=phase.id,
                    label=tmpl_item.label,
                )
                session.add(item)

        # Create provisioning tasks (template-defined or defaults)
        task_defs = list(template.task_definitions) if hasattr(template, 'task_definitions') and template.task_definitions else []
        assignment_warnings = []

        if task_defs:
            # Use template-defined tasks with assignment overrides
            for task_def in sorted(task_defs, key=lambda d: d.sort_order):
                assignment = await resolve_assignment(
                    session,
                    category=task_def.category,
                    context="ONBOARDING",
                    employee=employee,
                    task_def=task_def,
                )
                task = Task(
                    title=task_def.title,
                    description=task_def.description,
                    category=TaskCategory(task_def.category),
                    priority=TaskPriority(task_def.priority),
                    status=TaskStatus.PENDING,
                    context=TaskContext.ONBOARDING,
                    employee_id=data.employee_id,
                    assignee_id=assignment.assignee_id,
                    due_date=datetime(
                        assignment.due_date.year, assignment.due_date.month,
                        assignment.due_date.day, tzinfo=timezone.utc
                    ) if assignment.due_date else None,
                )
                session.add(task)
                if assignment.warning:
                    assignment_warnings.append(
                        f"{task_def.title}: {assignment.warning}"
                    )
        else:
            # Fallback: use default tasks with global rule-based assignment
            for task_def_dict in DEFAULT_ONBOARDING_TASKS:
                assignment = await resolve_assignment(
                    session,
                    category=task_def_dict["category"],
                    context="ONBOARDING",
                    employee=employee,
                    task_def=None,
                )
                task = Task(
                    title=task_def_dict["title"],
                    category=TaskCategory(task_def_dict["category"]),
                    priority=TaskPriority(task_def_dict["priority"]),
                    status=TaskStatus.PENDING,
                    context=TaskContext.ONBOARDING,
                    employee_id=data.employee_id,
                    assignee_id=assignment.assignee_id,
                    due_date=datetime(
                        assignment.due_date.year, assignment.due_date.month,
                        assignment.due_date.day, tzinfo=timezone.utc
                    ) if assignment.due_date else None,
                )
                session.add(task)

        # Update employee status
        employee.status = EmployeeStatus.ONBOARDING
        await session.flush()

        await event_bus.emit(
            Events.ONBOARDING_STARTED,
            {
                "id": onboarding.id,
                "employee_id": data.employee_id,
                "employee_code": employee.employee_code,
                "employee_name": employee.full_name,
                "template_id": template.id,
                "template_name": template.name,
            },
            actor_id=actor_id,
        )

        return await OnboardingService.get(session, onboarding.id)

    @staticmethod
    async def get(session: AsyncSession, onboarding_id: str) -> OnboardingResponse:
        result = await session.execute(
            select(Onboarding)
            .options(
                selectinload(Onboarding.employee),
                selectinload(Onboarding.phases).selectinload(OnboardingPhase.items),
            )
            .where(Onboarding.id == onboarding_id)
        )
        ob = result.scalar_one_or_none()
        if not ob:
            raise NotFoundError("Onboarding", onboarding_id)

        # Calculate progress
        total_items = sum(len(p.items) for p in ob.phases)
        done_items = sum(1 for p in ob.phases for i in p.items if i.is_done)
        progress = (done_items / total_items * 100) if total_items > 0 else 0

        resp = OnboardingResponse.model_validate(ob)
        resp.progress_percent = round(progress, 1)
        return resp

    @staticmethod
    async def toggle_item(
        session: AsyncSession,
        item_id: str,
        data: OnboardingItemToggle,
        actor_id: str | None = None,
    ) -> OnboardingResponse:
        """Toggle an onboarding checklist item, then check for phase/full completion."""
        result = await session.execute(
            select(OnboardingItem)
            .options(
                selectinload(OnboardingItem.phase).selectinload(OnboardingPhase.onboarding)
            )
            .where(OnboardingItem.id == item_id)
        )
        item = result.scalar_one_or_none()
        if not item:
            raise NotFoundError("OnboardingItem", item_id)

        now = datetime.now(timezone.utc)
        item.is_done = data.is_done
        item.completed_at = now if data.is_done else None
        item.completed_by = uuid.UUID(actor_id) if actor_id else None

        await event_bus.emit(
            Events.ONBOARDING_ITEM_TOGGLED,
            {
                "item_id": item_id,
                "label": item.label,
                "is_done": data.is_done,
                "onboarding_id": item.phase.onboarding_id,
            },
            actor_id=actor_id,
        )

        # Check if phase is complete
        phase = item.phase
        phase_items = await session.execute(
            select(OnboardingItem).where(OnboardingItem.phase_id == phase.id)
        )
        all_phase_items = list(phase_items.scalars().all())
        phase_complete = all(i.is_done for i in all_phase_items)

        if phase_complete and not phase.is_complete:
            phase.is_complete = True
            phase.completed_at = now
            await event_bus.emit(
                Events.ONBOARDING_PHASE_COMPLETED,
                {"phase_id": phase.id, "title": phase.title, "onboarding_id": phase.onboarding_id},
                actor_id=actor_id,
            )

        elif not phase_complete and phase.is_complete:
            phase.is_complete = False
            phase.completed_at = None

        # Check if entire onboarding is complete
        onboarding_id = phase.onboarding_id
        all_phases = await session.execute(
            select(OnboardingPhase).where(OnboardingPhase.onboarding_id == onboarding_id)
        )
        phases_list = list(all_phases.scalars().all())
        all_complete = all(p.is_complete for p in phases_list)

        if all_complete:
            ob_result = await session.execute(
                select(Onboarding).where(Onboarding.id == onboarding_id)
            )
            onboarding = ob_result.scalar_one()
            onboarding.status = OnboardingStatus.COMPLETED
            onboarding.end_date = now

            # Update employee status to ACTIVE
            emp_result = await session.execute(
                select(Employee).where(Employee.id == onboarding.employee_id)
            )
            employee = emp_result.scalar_one()
            employee.status = EmployeeStatus.ACTIVE

            await event_bus.emit(
                Events.ONBOARDING_COMPLETED,
                {"id": onboarding_id, "employee_id": onboarding.employee_id},
                actor_id=actor_id,
            )

        await session.flush()
        return await OnboardingService.get(session, onboarding_id)

    @staticmethod
    async def list(
        session: AsyncSession,
        filters: OnboardingListFilters,
    ) -> PaginatedResponse[OnboardingResponse]:
        query = select(Onboarding).options(
            selectinload(Onboarding.employee),
            selectinload(Onboarding.phases).selectinload(OnboardingPhase.items),
        )

        if filters.status:
            query = query.where(Onboarding.status == OnboardingStatus(filters.status))

        if filters.cursor:
            from app.core.pagination import decode_cursor
            query = query.where(Onboarding.id > decode_cursor(filters.cursor))

        query = query.order_by(Onboarding.created_at.desc()).limit(filters.limit + 1)
        result = await session.execute(query)
        rows = list(result.scalars().all())

        has_next = len(rows) > filters.limit
        items = rows[:filters.limit]

        responses = []
        for ob in items:
            total = sum(len(p.items) for p in ob.phases)
            done = sum(1 for p in ob.phases for i in p.items if i.is_done)
            resp = OnboardingResponse.model_validate(ob)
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
