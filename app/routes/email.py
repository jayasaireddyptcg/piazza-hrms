"""
Email Routes — Template management and delivery log.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.integrations.m365_email import EmailService
from app.models.email import EmailLog, EmailStatus, EmailTemplate

router = APIRouter(prefix="/email", tags=["Email"])


# ── Schemas ───────────────────────────────────────────────

class TemplateCreate(BaseModel):
    name: str
    subject_template: str
    body_template: str
    default_to: str | None = None
    default_cc: str | None = None
    event_trigger: str | None = None
    description: str | None = None

class TemplateUpdate(BaseModel):
    subject_template: str | None = None
    body_template: str | None = None
    default_to: str | None = None
    default_cc: str | None = None
    event_trigger: str | None = None
    is_active: bool | None = None
    description: str | None = None

class SendTestEmail(BaseModel):
    to: list[str]
    template_name: str
    variables: dict = {}


# ── Templates ─────────────────────────────────────────────

@router.get("/templates")
async def list_templates(
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    result = await session.execute(select(EmailTemplate).order_by(EmailTemplate.name))
    templates = result.scalars().all()
    return {"templates": [
        {
            "id": t.id, "name": t.name, "subject_template": t.subject_template,
            "default_to": t.default_to, "default_cc": t.default_cc,
            "event_trigger": t.event_trigger, "is_active": t.is_active,
            "description": t.description,
        }
        for t in templates
    ]}


@router.post("/templates", status_code=201)
async def create_template(
    data: TemplateCreate,
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    existing = (await session.execute(
        select(EmailTemplate).where(EmailTemplate.name == data.name)
    )).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail=f"Template '{data.name}' already exists")

    template = EmailTemplate(**data.model_dump())
    session.add(template)
    await session.flush()
    return {"id": template.id, "name": template.name, "status": "created"}


@router.put("/templates/{template_id}")
async def update_template(
    template_id: str,
    data: TemplateUpdate,
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    template = (await session.execute(
        select(EmailTemplate).where(EmailTemplate.id == template_id)
    )).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(template, field, value)
    return {"id": template.id, "name": template.name, "status": "updated"}


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: str,
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    template = (await session.execute(
        select(EmailTemplate).where(EmailTemplate.id == template_id)
    )).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    await session.delete(template)
    return {"status": "deleted"}


# ── Send Test Email ───────────────────────────────────────

@router.post("/test")
async def send_test_email(
    data: SendTestEmail,
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    """Send a test email using a named template."""
    result = await EmailService.send(
        session, data.template_name, data.variables,
        to=data.to, triggered_by="email.test",
    )
    return result


# ── Delivery Log ──────────────────────────────────────────

@router.get("/log")
async def email_log(
    status: str | None = None,
    template_name: str | None = None,
    employee_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    """Query email delivery log with filters."""
    query = select(EmailLog).order_by(desc(EmailLog.created_at))
    count_query = select(func.count()).select_from(EmailLog)

    if status:
        query = query.where(EmailLog.status == EmailStatus(status))
        count_query = count_query.where(EmailLog.status == EmailStatus(status))
    if template_name:
        query = query.where(EmailLog.template_name == template_name)
        count_query = count_query.where(EmailLog.template_name == template_name)
    if employee_id:
        query = query.where(EmailLog.employee_id == employee_id)
        count_query = count_query.where(EmailLog.employee_id == employee_id)

    total = (await session.execute(count_query)).scalar()
    result = await session.execute(query.limit(limit).offset(offset))
    logs = result.scalars().all()

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "logs": [
            {
                "id": log.id, "template_name": log.template_name,
                "to": log.to_addresses, "cc": log.cc_addresses,
                "subject": log.subject, "status": log.status.value,
                "error": log.error_message, "employee_id": log.employee_id,
                "triggered_by": log.triggered_by_event,
                "sent_at": log.sent_at.isoformat() if log.sent_at else None,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ],
    }


@router.get("/log/stats")
async def email_stats(
    user: CurrentUser = Depends(require_permission("email.admin")),
    session: AsyncSession = Depends(get_db),
):
    """Email delivery statistics."""
    total = (await session.execute(select(func.count()).select_from(EmailLog))).scalar()
    sent = (await session.execute(
        select(func.count()).select_from(EmailLog).where(EmailLog.status == EmailStatus.SENT)
    )).scalar()
    failed = (await session.execute(
        select(func.count()).select_from(EmailLog).where(EmailLog.status == EmailStatus.FAILED)
    )).scalar()

    return {
        "total": total,
        "sent": sent,
        "failed": failed,
        "success_rate": round((sent / total * 100), 1) if total > 0 else 0,
    }
