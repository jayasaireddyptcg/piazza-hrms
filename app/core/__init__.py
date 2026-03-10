"""
AssetCore HRMS - Exception Hierarchy
Structured exceptions that map to HTTP status codes.
"""
from typing import Any


class AssetCoreError(Exception):
    """Base exception for all AssetCore errors."""
    status_code: int = 500
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str = "An internal error occurred", details: Any = None):
        self.message = message
        self.details = details
        super().__init__(message)

    def to_dict(self) -> dict:
        result = {"error": self.error_code, "message": self.message}
        if self.details:
            result["details"] = self.details
        return result


# ── Auth ─────────────────────────────────────────────────

class AuthenticationError(AssetCoreError):
    status_code = 401
    error_code = "AUTHENTICATION_FAILED"

    def __init__(self, message: str = "Invalid credentials"):
        super().__init__(message)


class AuthorizationError(AssetCoreError):
    status_code = 403
    error_code = "FORBIDDEN"

    def __init__(self, message: str = "Insufficient permissions"):
        super().__init__(message)


class TokenExpiredError(AuthenticationError):
    error_code = "TOKEN_EXPIRED"

    def __init__(self):
        super().__init__("Token has expired")


# ── Resources ────────────────────────────────────────────

class NotFoundError(AssetCoreError):
    status_code = 404
    error_code = "NOT_FOUND"

    def __init__(self, resource: str, identifier: str | None = None):
        msg = f"{resource} not found"
        if identifier:
            msg = f"{resource} '{identifier}' not found"
        super().__init__(msg)


class ConflictError(AssetCoreError):
    status_code = 409
    error_code = "CONFLICT"

    def __init__(self, message: str = "Resource conflict"):
        super().__init__(message)


class ValidationError(AssetCoreError):
    status_code = 422
    error_code = "VALIDATION_ERROR"

    def __init__(self, message: str = "Validation failed", details: Any = None):
        super().__init__(message, details)


# ── Business Logic ───────────────────────────────────────

class BusinessRuleError(AssetCoreError):
    status_code = 400
    error_code = "BUSINESS_RULE_VIOLATION"


class IntegrationError(AssetCoreError):
    status_code = 502
    error_code = "INTEGRATION_ERROR"

    def __init__(self, service: str, message: str = "External service error"):
        super().__init__(f"{service}: {message}")


class RateLimitError(AssetCoreError):
    status_code = 429
    error_code = "RATE_LIMIT_EXCEEDED"

    def __init__(self):
        super().__init__("Rate limit exceeded. Try again later.")
