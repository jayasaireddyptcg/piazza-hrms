"""
AssetCore HRMS - Model Registry
Import all models here so SQLAlchemy's mapper configuration
and Alembic autogenerate can discover them.
"""
from app.models.base import Base

from app.models.user import User, UserRole, RefreshToken
from app.models.department import Department
from app.models.employee import Employee, EmployeeStatus, M365LicenseStatus, M365ProvisionStatus
from app.models.onboarding import (
    Onboarding, OnboardingStatus, OnboardingPhase, OnboardingItem,
    OnboardingTemplate, OnboardingTemplatePhase, OnboardingTemplateItem,
)
from app.models.offboarding import (
    Offboarding, OffboardingStatus, OffboardingLane, OffboardingItem,
)
from app.models.task import Task, TaskCategory, TaskPriority, TaskStatus, TaskContext
from app.models.device import Device, DeviceStatus, DeviceCondition, DeviceAssignment
from app.models.training import TrainingModule, TrainingCompletion
from app.models.notification import Notification
from app.models.audit import AuditLog
from app.models.webhook import WebhookEndpoint, WebhookDelivery, DeliveryStatus
from app.models.integration import Integration, IntegrationType, IntegrationStatus
from app.models.email import EmailTemplate, EmailLog, EmailStatus
from app.models.m365_audit import M365AuditLog, M365Action, M365AuditStatus
from app.models.assignment_rule import (
    TaskAssignmentRule, AssignmentStrategy, OnboardingTaskDefinition,
)

__all__ = [
    "Base",
    # Auth
    "User", "UserRole", "RefreshToken",
    # Core HR
    "Department",
    "Employee", "EmployeeStatus", "M365LicenseStatus", "M365ProvisionStatus",
    # Onboarding
    "Onboarding", "OnboardingStatus", "OnboardingPhase", "OnboardingItem",
    "OnboardingTemplate", "OnboardingTemplatePhase", "OnboardingTemplateItem",
    # Offboarding
    "Offboarding", "OffboardingStatus", "OffboardingLane", "OffboardingItem",
    # Tasks
    "Task", "TaskCategory", "TaskPriority", "TaskStatus", "TaskContext",
    # Assignment Rules
    "TaskAssignmentRule", "AssignmentStrategy", "OnboardingTaskDefinition",
    # Devices
    "Device", "DeviceStatus", "DeviceCondition", "DeviceAssignment",
    # Training
    "TrainingModule", "TrainingCompletion",
    # Notifications
    "Notification",
    # Audit
    "AuditLog",
    # Webhooks
    "WebhookEndpoint", "WebhookDelivery", "DeliveryStatus",
    # Integrations
    "Integration", "IntegrationType", "IntegrationStatus",
    # Email
    "EmailTemplate", "EmailLog", "EmailStatus",
    # M365 Audit
    "M365AuditLog", "M365Action", "M365AuditStatus",
]
