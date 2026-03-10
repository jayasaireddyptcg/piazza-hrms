"""
M365 Routes — Live Fetch on Every Load.

Zero background sync. Every API call is an opportunity to:
  - Fetch fresh data from Microsoft Graph
  - Detect manual Azure changes
  - Auto-resume stalled provisioning pipelines

Endpoints:
  GET  /m365/status             - Integration health check + license availability
  GET  /m365/employees/{id}     - Live M365 data for employee (triggers self-heal)
  POST /m365/employees/{id}/provision   - Start or retry provisioning
  POST /m365/employees/{id}/deprovision - Start deprovisioning
  GET  /m365/stalled            - Dashboard: all stalled pipelines
  GET  /m365/summary            - Dashboard: provisioning stats
  POST /m365/employees/{id}/retry       - Manual retry of failed pipeline
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.integrations import m365_graph as graph
from app.integrations.m365_graph import GraphAPIError
from app.models.employee import Employee
from app.services.m365_service import (
    deprovision,
    get_provision_summary,
    get_stalled_pipelines,
    live_fetch,
    provision,
)

router = APIRouter(prefix="/m365", tags=["Microsoft 365"])
settings = get_settings()


# ── Schemas ───────────────────────────────────────────────

class M365StatusResponse(BaseModel):
    m365_enabled: bool
    email_enabled: bool
    tenant_id: str | None = None
    domain: str | None = None
    license_sku_id: str | None = None
    license_availability: dict | None = None
    token_status: str = "unknown"


class ProvisionRequest(BaseModel):
    retry: bool = False


# ── Health + Status ───────────────────────────────────────

@router.get("/status", response_model=M365StatusResponse)
async def m365_status(
    user: CurrentUser = Depends(require_permission("m365.admin")),
):
    """
    M365 integration health check.
    Verifies token acquisition and license availability.
    """
    resp = M365StatusResponse(
        m365_enabled=settings.m365_enabled,
        email_enabled=settings.email_enabled,
        tenant_id=settings.M365_TENANT_ID[:8] + "..." if settings.M365_TENANT_ID else None,
        domain=settings.M365_DOMAIN or None,
        license_sku_id=settings.M365_LICENSE_SKU_ID or None,
    )

    if settings.m365_enabled:
        try:
            await graph.GraphClient._ensure_token()
            resp.token_status = "valid"
        except GraphAPIError as e:
            resp.token_status = f"failed: {e.code}"

        if settings.M365_LICENSE_SKU_ID:
            try:
                resp.license_availability = await graph.check_license_availability()
            except GraphAPIError as e:
                resp.license_availability = {"error": f"{e.code}: {e.message}"}

    return resp


# ── Employee M365 Data (Live Fetch + Self-Heal) ──────────

@router.get("/employees/{employee_id}")
async def get_employee_m365(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("employees.read")),
    session: AsyncSession = Depends(get_db),
):
    """
    Fetch fresh M365 data for an employee from Graph API.

    This is the self-healing endpoint. On every call it:
    1. Fetches live data from Microsoft Graph (profile, licenses, groups, devices, sign-in)
    2. Auto-detects manual Azure changes (license added/removed, account disabled/deleted)
    3. Auto-resumes stalled provisioning pipelines when blocking conditions resolve
    4. Falls back to cached data on API failure (never crashes)
    """
    emp = (await session.execute(
        select(Employee).where(Employee.id == employee_id)
    )).scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    # Live fetch (this is where the magic happens)
    m365_data = await live_fetch(session, emp)

    return {
        "employee_id": emp.id,
        "employee_name": emp.full_name,
        "email": emp.email,

        # Entra identity
        "entra_user_id": emp.entra_user_id,
        "entra_upn": emp.entra_upn,
        "account_enabled": emp.entra_account_enabled,

        # License
        "license_status": emp.m365_license_status.value,
        "license_sku": emp.m365_license_sku,

        # Pipeline state machine
        "provision_status": emp.m365_provision_status.value,
        "provision_steps": emp.m365_provision_steps,
        "provision_error": emp.m365_provision_error,
        "provision_retries": emp.m365_provision_retries,

        # Live Graph data
        "m365": m365_data,

        # Last sync
        "last_synced_at": emp.entra_last_synced_at.isoformat() if emp.entra_last_synced_at else None,
    }


# ── Provisioning ─────────────────────────────────────────

@router.post("/employees/{employee_id}/provision")
async def provision_employee(
    employee_id: str,
    body: ProvisionRequest | None = None,
    user: CurrentUser = Depends(require_permission("m365.admin")),
):
    """
    Start M365 provisioning for an employee.

    Creates Entra ID account, assigns license, adds to groups,
    sends welcome email, notifies IT.

    With retry=true, only re-runs FAILED/PENDING steps (safe to call multiple times).
    """
    retry = body.retry if body else False
    result = await provision(employee_id, retry=retry)

    status_code = 200 if result.get("complete") or result.get("status") == "skipped" else 202
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("reason"))
    if result.get("status") == "locked":
        raise HTTPException(status_code=409, detail=result.get("reason"))

    return result


@router.post("/employees/{employee_id}/retry")
async def retry_provision(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("m365.admin")),
):
    """
    Retry a stalled provisioning pipeline.
    Only re-runs FAILED and PENDING steps — successful steps are never re-executed.
    """
    result = await provision(employee_id, retry=True)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("reason"))
    return result


# ── Deprovisioning ───────────────────────────────────────

@router.post("/employees/{employee_id}/deprovision")
async def deprovision_employee(
    employee_id: str,
    user: CurrentUser = Depends(require_permission("m365.admin")),
):
    """
    Deprovision M365 account: disable, revoke sessions, remove licenses, remove groups.

    Handles:
    - Account already deleted in Azure → graceful skip
    - Partial deprovisioning → resume from last failure
    - Never-provisioned employee → skip with reason
    """
    result = await deprovision(employee_id)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("reason"))
    return result


# ── Dashboard Endpoints ──────────────────────────────────

@router.get("/stalled")
async def stalled_pipelines(
    user: CurrentUser = Depends(require_permission("m365.admin")),
    session: AsyncSession = Depends(get_db),
):
    """
    Get all employees with stalled provisioning pipelines.
    Shows exactly which step failed and whether it's recoverable.
    Used by the M365 dashboard to show actionable items.
    """
    return {"stalled": await get_stalled_pipelines(session)}


@router.get("/summary")
async def provision_summary(
    user: CurrentUser = Depends(require_permission("m365.admin")),
    session: AsyncSession = Depends(get_db),
):
    """
    M365 provisioning dashboard summary.
    Counts by status: completed, stalled, provisioning, idle, deprovisioned.
    """
    return await get_provision_summary(session)


# ── Bulk Operations ──────────────────────────────────────

@router.post("/stalled/retry-all")
async def retry_all_stalled(
    user: CurrentUser = Depends(require_permission("m365.admin")),
    session: AsyncSession = Depends(get_db),
):
    """
    Retry ALL stalled provisioning pipelines.
    Useful after purchasing new licenses or fixing configuration.
    """
    stalled = await get_stalled_pipelines(session)
    results = []
    for item in stalled:
        try:
            result = await provision(item["employee_id"], retry=True)
            results.append({
                "employee_id": item["employee_id"],
                "employee_name": item["employee_name"],
                "result": "complete" if result.get("complete") else "partial",
                "summary": result.get("summary"),
            })
        except Exception as e:
            results.append({
                "employee_id": item["employee_id"],
                "employee_name": item["employee_name"],
                "result": "error",
                "error": str(e),
            })
    return {"retried": len(results), "results": results}


@router.get("/license-availability")
async def license_availability(
    user: CurrentUser = Depends(require_permission("m365.admin")),
):
    """Check current M365 license availability from Azure."""
    if not settings.m365_enabled:
        raise HTTPException(status_code=400, detail="M365 not configured")
    try:
        return await graph.check_license_availability()
    except GraphAPIError as e:
        raise HTTPException(status_code=502, detail=f"Graph API error: {e.code}: {e.message}")
