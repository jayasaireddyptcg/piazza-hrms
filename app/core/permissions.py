"""
AssetCore HRMS - Role-Based Access Control
Role hierarchy, permission checks, and FastAPI dependency factories.
"""
from enum import IntEnum
from functools import wraps
from typing import Any

from fastapi import Depends

from app.core import AuthorizationError
from app.core.auth import CurrentUser, get_current_user


# ── Role Hierarchy (higher number = more privilege) ──────

class RoleLevel(IntEnum):
    EMPLOYEE = 10
    MANAGER = 20
    IT = 30
    HR = 40
    ADMIN = 50


ROLE_HIERARCHY: dict[str, int] = {
    "EMPLOYEE": RoleLevel.EMPLOYEE,
    "MANAGER": RoleLevel.MANAGER,
    "IT": RoleLevel.IT,
    "HR": RoleLevel.HR,
    "ADMIN": RoleLevel.ADMIN,
}


# ── Permission Definitions ───────────────────────────────

PERMISSIONS: dict[str, list[str]] = {
    # Employees
    "employees.list":        ["ADMIN", "HR", "MANAGER", "IT"],
    "employees.read":        ["ADMIN", "HR", "MANAGER", "IT", "EMPLOYEE"],
    "employees.create":      ["ADMIN", "HR"],
    "employees.update":      ["ADMIN", "HR"],
    "employees.delete":      ["ADMIN"],
    # Onboarding
    "onboarding.list":       ["ADMIN", "HR", "IT", "MANAGER"],
    "onboarding.start":      ["ADMIN", "HR"],
    "onboarding.update":     ["ADMIN", "HR", "IT", "MANAGER"],
    # Offboarding
    "offboarding.list":      ["ADMIN", "HR", "IT"],
    "offboarding.start":     ["ADMIN", "HR"],
    "offboarding.update":    ["ADMIN", "HR", "IT"],
    # Tasks
    "tasks.list":            ["ADMIN", "HR", "IT", "MANAGER"],
    "tasks.create":          ["ADMIN", "HR", "IT", "MANAGER"],
    "tasks.update":          ["ADMIN", "HR", "IT", "MANAGER"],
    "tasks.delete":          ["ADMIN", "HR"],
    # Devices
    "devices.list":          ["ADMIN", "IT", "HR"],
    "devices.create":        ["ADMIN", "IT"],
    "devices.update":        ["ADMIN", "IT"],
    "devices.assign":        ["ADMIN", "IT"],
    "devices.delete":        ["ADMIN"],
    # Training
    "training.list":         ["ADMIN", "HR", "MANAGER", "IT", "EMPLOYEE"],
    "training.manage":       ["ADMIN", "HR"],
    # Departments
    "departments.list":      ["ADMIN", "HR", "MANAGER", "IT", "EMPLOYEE"],
    "departments.manage":    ["ADMIN", "HR"],
    # Webhooks & Integrations
    "webhooks.list":         ["ADMIN"],
    "webhooks.manage":       ["ADMIN"],
    "integrations.manage":   ["ADMIN"],
    # Users & Settings
    "users.list":            ["ADMIN"],
    "users.manage":          ["ADMIN"],
    "settings.manage":       ["ADMIN"],
    # Audit
    "audit.read":            ["ADMIN", "HR"],
    # Notifications
    "notifications.read":    ["ADMIN", "HR", "MANAGER", "IT", "EMPLOYEE"],
    # Dashboard
    "dashboard.read":        ["ADMIN", "HR", "MANAGER", "IT", "EMPLOYEE"],
}


# ── Check Functions ──────────────────────────────────────

def has_permission(role: str, permission: str) -> bool:
    """Check if a role has a specific permission."""
    allowed = PERMISSIONS.get(permission, [])
    return role in allowed


def has_role_level(role: str, minimum: str) -> bool:
    """Check if role meets minimum level in hierarchy."""
    user_level = ROLE_HIERARCHY.get(role, 0)
    min_level = ROLE_HIERARCHY.get(minimum, 100)
    return user_level >= min_level


# ── FastAPI Dependencies ─────────────────────────────────

def require_permission(permission: str):
    """Dependency factory: raises 403 if user lacks permission."""
    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not has_permission(user.role, permission):
            raise AuthorizationError(f"Permission '{permission}' required")
        return user
    return _check


def require_roles(*roles: str):
    """Dependency factory: raises 403 if user's role not in list."""
    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise AuthorizationError(f"Role must be one of: {', '.join(roles)}")
        return user
    return _check


def require_min_role(minimum: str):
    """Dependency factory: raises 403 if user below minimum role level."""
    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not has_role_level(user.role, minimum):
            raise AuthorizationError(f"Minimum role '{minimum}' required")
        return user
    return _check
