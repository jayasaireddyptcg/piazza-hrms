"""Auth routes — login, refresh, user CRUD."""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser, get_current_user
from app.core.permissions import require_permission
from app.database import get_db
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
    UserUpdate,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await AuthService.login(db, data)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(data: RefreshRequest, db: AsyncSession = Depends(get_db)):
    return await AuthService.refresh_token(db, data.refresh_token)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await AuthService.get_user(db, user.user_id)


# ── User Management (Admin only) ─────────────────────────

user_router = APIRouter(prefix="/users", tags=["Users"])


@user_router.get("", response_model=list[UserResponse])
async def list_users(
    user: CurrentUser = Depends(require_permission("users.list")),
    db: AsyncSession = Depends(get_db),
):
    return await AuthService.list_users(db)


@user_router.post("", response_model=UserResponse, status_code=201)
async def create_user(
    data: UserCreate,
    user: CurrentUser = Depends(require_permission("users.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await AuthService.create_user(db, data, actor_id=user.user_id)


@user_router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: str,
    user: CurrentUser = Depends(require_permission("users.list")),
    db: AsyncSession = Depends(get_db),
):
    return await AuthService.get_user(db, user_id)


@user_router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    data: UserUpdate,
    user: CurrentUser = Depends(require_permission("users.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await AuthService.update_user(db, user_id, data, actor_id=user.user_id)


@user_router.delete("/{user_id}", status_code=204)
async def delete_user(
    user_id: str,
    user: CurrentUser = Depends(require_permission("users.manage")),
    db: AsyncSession = Depends(get_db),
):
    await AuthService.delete_user(db, user_id)
