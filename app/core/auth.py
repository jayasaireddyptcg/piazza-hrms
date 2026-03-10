"""
AssetCore HRMS - Authentication
JWT tokens, password hashing, FastAPI dependencies for current user.
"""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import AuthenticationError, TokenExpiredError
from app.database import get_db

settings = get_settings()

# ── Password Hashing ────────────────────────────────────

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=12)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def generate_secure_password(length: int = 16) -> str:
    """Cryptographically secure password for provisioned accounts."""
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%&*"
    while True:
        password = "".join(secrets.choice(alphabet) for _ in range(length))
        has_upper = any(c.isupper() for c in password)
        has_lower = any(c.islower() for c in password)
        has_digit = any(c.isdigit() for c in password)
        has_special = any(c in "!@#$%&*" for c in password)
        if has_upper and has_lower and has_digit and has_special:
            return password


# ── JWT Tokens ───────────────────────────────────────────

def create_access_token(user_id: str, role: str, employee_id: str | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "role": role,
        "employee_id": str(employee_id) if employee_id else None,
        "type": "access",
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "exp": expire,
        "iat": datetime.now(timezone.utc),
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as e:
        if "expired" in str(e).lower():
            raise TokenExpiredError()
        raise AuthenticationError("Invalid token")


# ── FastAPI Dependencies ─────────────────────────────────

security = HTTPBearer(auto_error=False)


class CurrentUser:
    """Decoded JWT payload attached to request."""
    def __init__(self, user_id: str, role: str, employee_id: str | None = None):
        self.user_id = user_id
        self.role = role
        self.employee_id = employee_id


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser:
    """Extract and validate JWT from Authorization header."""
    if not credentials:
        raise AuthenticationError("Authorization header required")

    payload = decode_token(credentials.credentials)
    if payload.get("type") != "access":
        raise AuthenticationError("Invalid token type")

    return CurrentUser(
        user_id=payload["sub"],
        role=payload["role"],
        employee_id=payload.get("employee_id"),
    )


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser | None:
    """Same as get_current_user but returns None if no token."""
    if not credentials:
        return None
    try:
        return await get_current_user(credentials)
    except AuthenticationError:
        return None
