"""Training routes — module management and completion tracking."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas.training import (
    TrainingCompletionCreate,
    TrainingCompletionResponse,
    TrainingCompletionUpdate,
    TrainingModuleCreate,
    TrainingModuleResponse,
)
from app.services.training_service import TrainingService

router = APIRouter(prefix="/training", tags=["Training"])


@router.get("/modules", response_model=list[TrainingModuleResponse])
async def list_modules(
    user: CurrentUser = Depends(require_permission("training.list")),
    db: AsyncSession = Depends(get_db),
):
    return await TrainingService.list_modules(db)


@router.post("/modules", response_model=TrainingModuleResponse, status_code=201)
async def create_module(
    data: TrainingModuleCreate,
    user: CurrentUser = Depends(require_permission("training.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await TrainingService.create_module(db, data)


@router.post("/enroll", response_model=TrainingCompletionResponse, status_code=201)
async def start_training(
    data: TrainingCompletionCreate,
    user: CurrentUser = Depends(require_permission("training.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await TrainingService.start_training(db, data, actor_id=user.user_id)


@router.patch("/completions/{completion_id}", response_model=TrainingCompletionResponse)
async def update_completion(
    completion_id: str,
    data: TrainingCompletionUpdate,
    user: CurrentUser = Depends(require_permission("training.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await TrainingService.complete_training(db, completion_id, data, actor_id=user.user_id)


@router.get("/employees/{employee_id}", response_model=list[TrainingCompletionResponse])
async def get_employee_training(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("training.list")),
    db: AsyncSession = Depends(get_db),
):
    return await TrainingService.get_employee_training(db, employee_id)
