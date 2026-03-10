"""
Auth Service — login, token management, user CRUD.
"""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import AuthenticationError, ConflictError, NotFoundError, ValidationError
from app.core.auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.events import Events, event_bus
from app.models.user import User, UserRole
from app.schemas.auth import (
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
    UserUpdate,
)
from app.config import get_settings

settings = get_settings()


class AuthService:

    @staticmethod
    async def login(session: AsyncSession, data: LoginRequest) -> TokenResponse:
        result = await session.execute(select(User).where(User.email == data.email))
        user = result.scalar_one_or_none()

        if not user or not user.password_hash:
            raise AuthenticationError("Invalid email or password")
        if not verify_password(data.password, user.password_hash):
            raise AuthenticationError("Invalid email or password")
        if not user.is_active:
            raise AuthenticationError("Account is disabled")

        access = create_access_token(user.id, user.role.value, user.employee_id)
        refresh = create_refresh_token(user.id)

        await event_bus.emit(Events.USER_LOGIN, {
            "user_id": user.id,
            "email": user.email,
            "role": user.role.value,
        })

        return TokenResponse(
            access_token=access,
            refresh_token=refresh,
            expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    @staticmethod
    async def refresh_token(session: AsyncSession, refresh: str) -> TokenResponse:
        payload = decode_token(refresh)
        if payload.get("type") != "refresh":
            raise AuthenticationError("Invalid refresh token")

        result = await session.execute(select(User).where(User.id == payload["sub"]))
        user = result.scalar_one_or_none()
        if not user or not user.is_active:
            raise AuthenticationError("User not found or disabled")

        access = create_access_token(user.id, user.role.value, user.employee_id)
        new_refresh = create_refresh_token(user.id)

        return TokenResponse(
            access_token=access,
            refresh_token=new_refresh,
            expires_in=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    @staticmethod
    async def create_user(session: AsyncSession, data: UserCreate, actor_id: str | None = None) -> UserResponse:
        # Check uniqueness
        existing = await session.execute(select(User).where(User.email == data.email))
        if existing.scalar_one_or_none():
            raise ConflictError(f"User with email '{data.email}' already exists")

        # Validate role
        try:
            role = UserRole(data.role)
        except ValueError:
            raise ValidationError(f"Invalid role: {data.role}")

        user = User(
            email=data.email,
            name=data.name,
            password_hash=hash_password(data.password),
            role=role,
        )
        session.add(user)
        await session.flush()

        await event_bus.emit(Events.USER_CREATED, {
            "id": user.id,
            "email": user.email,
            "role": user.role.value,
        }, actor_id=actor_id)

        return UserResponse.model_validate(user)

    @staticmethod
    async def get_user(session: AsyncSession, user_id: str) -> UserResponse:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User", user_id)
        return UserResponse.model_validate(user)

    @staticmethod
    async def list_users(session: AsyncSession) -> list[UserResponse]:
        result = await session.execute(select(User).order_by(User.created_at.desc()))
        return [UserResponse.model_validate(u) for u in result.scalars().all()]

    @staticmethod
    async def update_user(session: AsyncSession, user_id: str, data: UserUpdate, actor_id: str | None = None) -> UserResponse:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User", user_id)

        if data.name is not None:
            user.name = data.name
        if data.role is not None:
            try:
                user.role = UserRole(data.role)
            except ValueError:
                raise ValidationError(f"Invalid role: {data.role}")
        if data.is_active is not None:
            user.is_active = data.is_active

        await session.flush()
        return UserResponse.model_validate(user)

    @staticmethod
    async def delete_user(session: AsyncSession, user_id: str) -> None:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise NotFoundError("User", user_id)
        await session.delete(user)
