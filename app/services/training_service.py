"""Training Service — module management and employee completion tracking."""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ConflictError, NotFoundError
from app.core.events import Events, event_bus
from app.models.training import TrainingCompletion, TrainingModule
from app.schemas.training import (
    TrainingCompletionCreate,
    TrainingCompletionResponse,
    TrainingCompletionUpdate,
    TrainingModuleCreate,
    TrainingModuleResponse,
)


class TrainingService:

    @staticmethod
    async def create_module(
        session: AsyncSession, data: TrainingModuleCreate
    ) -> TrainingModuleResponse:
        module = TrainingModule(
            title=data.title,
            description=data.description,
            type=data.type,
            duration=data.duration,
            is_required=data.is_required,
        )
        session.add(module)
        await session.flush()
        resp = TrainingModuleResponse.model_validate(module)
        resp.completion_count = 0
        return resp

    @staticmethod
    async def list_modules(session: AsyncSession) -> list[TrainingModuleResponse]:
        result = await session.execute(
            select(TrainingModule, func.count(TrainingCompletion.id).label("completions"))
            .outerjoin(TrainingCompletion, TrainingCompletion.module_id == TrainingModule.id)
            .group_by(TrainingModule.id)
            .order_by(TrainingModule.sort_order)
        )
        items = []
        for module, count in result.all():
            resp = TrainingModuleResponse.model_validate(module)
            resp.completion_count = count
            items.append(resp)
        return items

    @staticmethod
    async def start_training(
        session: AsyncSession,
        data: TrainingCompletionCreate,
        actor_id: str | None = None,
    ) -> TrainingCompletionResponse:
        # Check for existing enrollment
        existing = await session.execute(
            select(TrainingCompletion).where(
                TrainingCompletion.module_id == data.module_id,
                TrainingCompletion.employee_id == data.employee_id,
            )
        )
        if existing.scalar_one_or_none():
            raise ConflictError("Employee is already enrolled in this training module")

        # Verify module exists
        mod = await session.execute(
            select(TrainingModule).where(TrainingModule.id == data.module_id)
        )
        if not mod.scalar_one_or_none():
            raise NotFoundError("TrainingModule", data.module_id)

        completion = TrainingCompletion(
            module_id=data.module_id,
            employee_id=data.employee_id,
            started_at=datetime.now(timezone.utc),
        )
        session.add(completion)
        await session.flush()

        await event_bus.emit(
            Events.TRAINING_STARTED,
            {"module_id": data.module_id, "employee_id": data.employee_id},
            actor_id=actor_id,
        )

        return TrainingCompletionResponse.model_validate(completion)

    @staticmethod
    async def complete_training(
        session: AsyncSession,
        completion_id: str,
        data: TrainingCompletionUpdate,
        actor_id: str | None = None,
    ) -> TrainingCompletionResponse:
        result = await session.execute(
            select(TrainingCompletion).where(TrainingCompletion.id == completion_id)
        )
        completion = result.scalar_one_or_none()
        if not completion:
            raise NotFoundError("TrainingCompletion", completion_id)

        if data.completed:
            completion.completed_at = datetime.now(timezone.utc)
        if data.score is not None:
            completion.score = data.score

        await session.flush()

        if data.completed:
            await event_bus.emit(
                Events.TRAINING_COMPLETED,
                {
                    "module_id": completion.module_id,
                    "employee_id": completion.employee_id,
                    "score": data.score,
                },
                actor_id=actor_id,
            )

        return TrainingCompletionResponse.model_validate(completion)

    @staticmethod
    async def get_employee_training(
        session: AsyncSession, employee_id: str
    ) -> list[TrainingCompletionResponse]:
        result = await session.execute(
            select(TrainingCompletion)
            .where(TrainingCompletion.employee_id == employee_id)
            .order_by(TrainingCompletion.started_at.desc())
        )
        return [TrainingCompletionResponse.model_validate(c) for c in result.scalars().all()]
