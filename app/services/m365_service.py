"""
M365 Pipeline Service — Self-Healing Enterprise Orchestrator.

Zero background jobs. Zero Redis. Zero Celery.
Every API call is an opportunity to heal.

Architecture:
  - Provisioning runs as a state machine with individually-tracked steps
  - Each step is IDEMPOTENT — safe to re-run
  - Pipeline auto-resumes on every page load / API call
  - Concurrency lock prevents double-execution from simultaneous requests
  - Email failures NEVER block provisioning
  - License failures create CRITICAL tasks + email alerts
  - Manual Azure changes auto-detected on next fetch

Provisioning Steps:
  create_account → set_manager → add_groups → assign_license → send_welcome → notify_it

Deprovisioning Steps:
  disable_account → revoke_sessions → remove_licenses → remove_groups → notify_offboard

Self-Healing Triggers (on every live_fetch):
  1. License was FAILED but now assigned manually in Azure → mark SUCCESS → resume remaining
  2. License was FAILED "no available" but now licenses exist → retry assignment → resume
  3. Welcome email FAILED but mailbox now ready → retry send
  4. Account deleted externally → mark for re-provision, create alert task
  5. Account disabled externally → update local state, create alert task
  6. License removed externally → update local state, create alert task
"""
import logging
from datetime import datetime, timezone, timedelta

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.events import Events, event_bus
from app.database import async_session_factory
from app.integrations import m365_graph as graph
from app.integrations.m365_graph import GraphAPIError, GraphNotFoundError
from app.integrations.m365_email import EmailService
from app.models.department import Department
from app.models.employee import (
    Employee, M365LicenseStatus, M365ProvisionStatus, EmployeeStatus,
)
from app.models.m365_audit import M365Action, M365AuditLog, M365AuditStatus
from app.models.task import Task, TaskCategory, TaskPriority, TaskStatus, TaskContext

logger = logging.getLogger(__name__)
settings = get_settings()

# ── Step Status Constants ─────────────────────────────────
S_PENDING = "PENDING"
S_SUCCESS = "SUCCESS"
S_FAILED = "FAILED"
S_SKIPPED = "SKIPPED"

# ── Pipeline Step Names ───────────────────────────────────
PROVISION_STEPS = ["create_account", "set_manager", "add_groups", "assign_license", "send_welcome", "notify_it"]
DEPROV_STEPS = ["disable_account", "revoke_sessions", "remove_licenses", "remove_groups", "notify_offboard"]

# ── Concurrency Lock TTL ─────────────────────────────────
LOCK_TTL_SECONDS = 60


# ══════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)

def _step(status: str, **kwargs) -> dict:
    return {"status": status, "at": _now(), **kwargs}

def _summary(steps: dict) -> dict:
    return {k: v.get("status", "?") for k, v in steps.items()}

def _should_run(steps: dict, name: str, is_retry: bool) -> bool:
    """Determine if a step should execute."""
    s = steps.get(name, {}).get("status")
    if s in (S_SUCCESS, S_SKIPPED):
        return False
    if is_retry:
        return s in (S_FAILED, S_PENDING, None)
    return True

async def _audit(session, employee_id, action, status, details=None, error=None):
    session.add(M365AuditLog(
        employee_id=employee_id, action=action, status=status,
        details=details, error_message=error,
    ))

async def _load_emp(session, employee_id):
    return (await session.execute(
        select(Employee).where(Employee.id == employee_id)
    )).scalar_one_or_none()

async def _get_dept(session, dept_id):
    if not dept_id:
        return None
    dept = (await session.execute(
        select(Department).where(Department.id == dept_id)
    )).scalar_one_or_none()
    return dept.name if dept else None

def _acquire_lock(emp: Employee) -> bool:
    """Try to acquire the provisioning lock. Returns True if acquired."""
    now = _utcnow()
    if emp.m365_provision_locked_at:
        lock_age = (now - emp.m365_provision_locked_at.replace(tzinfo=timezone.utc)
                    if emp.m365_provision_locked_at.tzinfo is None
                    else now - emp.m365_provision_locked_at)
        if lock_age < timedelta(seconds=LOCK_TTL_SECONDS):
            return False  # Another request is handling it
    emp.m365_provision_locked_at = now
    return True

def _release_lock(emp: Employee):
    emp.m365_provision_locked_at = None

async def _create_alert_task(session, emp, title, description, category=TaskCategory.LICENSE,
                              priority=TaskPriority.CRITICAL, context=TaskContext.ONBOARDING):
    """Create a follow-up task. Idempotent — won't duplicate if same title exists and is still PENDING."""
    existing = (await session.execute(
        select(Task).where(
            and_(
                Task.employee_id == emp.id,
                Task.title == title,
                Task.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]),
            )
        )
    )).scalar_one_or_none()
    if existing:
        return existing

    task = Task(
        title=title, description=description,
        category=category, priority=priority,
        status=TaskStatus.PENDING, context=context,
        employee_id=emp.id,
    )
    session.add(task)
    return task

async def _resolve_task(session, emp, title_prefix):
    """Auto-complete tasks when the issue self-heals."""
    result = await session.execute(
        select(Task).where(
            and_(
                Task.employee_id == emp.id,
                Task.title.like(f"{title_prefix}%"),
                Task.status.in_([TaskStatus.PENDING, TaskStatus.IN_PROGRESS]),
            )
        )
    )
    for task in result.scalars():
        task.status = TaskStatus.DONE
        task.completed_at = _utcnow()


# ══════════════════════════════════════════════════════════
# PROVISIONING PIPELINE
# ══════════════════════════════════════════════════════════

async def provision(employee_id: str, retry: bool = False) -> dict:
    """
    Run the full provisioning pipeline. Idempotent — safe to call multiple times.
    On retry=True, only re-runs FAILED/PENDING steps.
    """
    if not settings.m365_enabled:
        return {"status": "skipped", "reason": "M365 not configured — set credentials in .env"}

    async with async_session_factory() as session:
        emp = await _load_emp(session, employee_id)
        if not emp:
            return {"status": "error", "reason": f"Employee {employee_id} not found"}

        # Guard: don't provision if offboarding/archived
        if emp.status in (EmployeeStatus.OFFBOARDING, EmployeeStatus.OFFBOARDED, EmployeeStatus.ARCHIVED):
            return {"status": "skipped", "reason": f"Employee is {emp.status.value}, skipping provisioning"}

        # Concurrency lock
        if not _acquire_lock(emp):
            return {"status": "locked", "reason": "Another request is processing this pipeline"}

        try:
            steps = dict(emp.m365_provision_steps or {})
            emp.m365_provision_status = M365ProvisionStatus.RESUMING if retry else M365ProvisionStatus.PROVISIONING
            emp.m365_provision_retries += (1 if retry else 0)

            # ── Step 1: Create Account ────────────────────
            if _should_run(steps, "create_account", retry):
                steps["create_account"] = await _prov_create(session, emp)

            # GATE: Can't continue without account
            if steps.get("create_account", {}).get("status") != S_SUCCESS:
                emp.m365_provision_status = M365ProvisionStatus.STALLED
                emp.m365_provision_error = steps.get("create_account", {}).get("error", "Account creation failed")
                emp.m365_provision_steps = steps
                await session.commit()
                return _result(employee_id, "provision", steps, complete=False)

            # ── Step 2: Set Manager ───────────────────────
            if _should_run(steps, "set_manager", retry):
                steps["set_manager"] = await _prov_manager(session, emp)

            # ── Step 3: Add Groups ────────────────────────
            if _should_run(steps, "add_groups", retry):
                steps["add_groups"] = await _prov_groups(session, emp)

            # ── Step 4: Assign License ────────────────────
            if _should_run(steps, "assign_license", retry):
                steps["assign_license"] = await _prov_license(session, emp)

            # ── Step 5: Welcome Email ─────────────────────
            # Only if license succeeded (mailbox needs license)
            if _should_run(steps, "send_welcome", retry):
                license_ok = steps.get("assign_license", {}).get("status") in (S_SUCCESS, S_SKIPPED)
                if license_ok:
                    steps["send_welcome"] = await _prov_welcome(session, emp, steps)
                else:
                    steps["send_welcome"] = _step(S_PENDING, reason="Waiting for license assignment")

            # ── Step 6: IT Notification ───────────────────
            if _should_run(steps, "notify_it", retry):
                steps["notify_it"] = await _prov_notify_it(session, emp, steps)

            # ── Determine overall status ──────────────────
            complete = all(
                steps.get(s, {}).get("status") in (S_SUCCESS, S_SKIPPED)
                for s in PROVISION_STEPS
            )
            has_failures = any(
                steps.get(s, {}).get("status") == S_FAILED
                for s in PROVISION_STEPS
            )
            has_pending = any(
                steps.get(s, {}).get("status") == S_PENDING
                for s in PROVISION_STEPS
            )

            if complete:
                emp.m365_provision_status = M365ProvisionStatus.COMPLETED
                emp.m365_provision_error = None
            elif has_failures:
                emp.m365_provision_status = M365ProvisionStatus.STALLED
                failed_steps = [s for s in PROVISION_STEPS if steps.get(s, {}).get("status") == S_FAILED]
                emp.m365_provision_error = f"Failed steps: {', '.join(failed_steps)}"
            elif has_pending:
                emp.m365_provision_status = M365ProvisionStatus.STALLED
                emp.m365_provision_error = "Waiting for prerequisite steps"

            emp.m365_provision_steps = steps
            _release_lock(emp)
            await session.commit()

            event = Events.M365_ACCOUNT_CREATED if complete else "m365.provision_partial"
            await event_bus.emit(event, {
                "employee_id": employee_id, "complete": complete, "steps": _summary(steps),
            })
            logger.info(f"Provision {'COMPLETE' if complete else 'PARTIAL'} for {emp.full_name}: {_summary(steps)}")
            return _result(employee_id, "provision", steps, complete=complete)

        except Exception as e:
            _release_lock(emp)
            emp.m365_provision_status = M365ProvisionStatus.STALLED
            emp.m365_provision_error = f"Unexpected error: {str(e)}"
            await session.commit()
            logger.error(f"Provision pipeline error for {employee_id}: {e}", exc_info=True)
            return {"status": "error", "reason": str(e)}


# ── Provisioning Step Implementations ─────────────────────

async def _prov_create(session, emp):
    """Step 1: Create Entra ID account. Handles re-hires, UPN conflicts, external deletion."""
    # Idempotent: if we already have an entra_user_id, verify it still exists
    if emp.entra_user_id:
        try:
            if await graph.user_exists(emp.entra_user_id):
                return _step(S_SUCCESS, upn=emp.entra_upn, note="already provisioned")
            else:
                logger.warning(f"Entra account {emp.entra_user_id} deleted externally — recreating")
                emp.entra_user_id = None
                emp.entra_upn = None
        except GraphAPIError:
            pass

    try:
        dept_name = await _get_dept(session, emp.department_id)
        result = await graph.create_user_with_conflict_resolution(
            first_name=emp.first_name, last_name=emp.last_name,
            job_title=emp.job_title, department=dept_name,
        )
        emp.entra_user_id = result["id"]
        emp.entra_upn = result["userPrincipalName"]
        emp.entra_account_enabled = True

        if result.get("was_rehire"):
            note = "re-hire: account re-enabled"
        elif result.get("already_active"):
            note = "existing active account linked"
        else:
            note = "created"

        await _audit(session, emp.id, M365Action.ACCOUNT_CREATED, M365AuditStatus.SUCCESS,
                     {"upn": result["userPrincipalName"], "was_rehire": result.get("was_rehire", False)})
        return _step(S_SUCCESS, upn=result["userPrincipalName"],
                     temp_password=result.get("temp_password"), note=note)

    except GraphAPIError as e:
        await _audit(session, emp.id, M365Action.ACCOUNT_CREATED, M365AuditStatus.FAILED, error=str(e))
        # Specific remediation hints
        if "Directory_QuotaExceeded" in str(e.code):
            hint = "Azure AD directory quota exceeded. Contact Microsoft support."
        elif "Permission" in str(e.code) or "Authorization" in str(e.code):
            hint = "Missing Graph API permissions. Ensure User.ReadWrite.All is granted."
        else:
            hint = f"{e.code}: {e.message}"
        return _step(S_FAILED, error=hint, graph_code=e.code)


async def _prov_manager(session, emp):
    """Step 2: Set manager in Entra. Non-blocking — skipped if no manager."""
    if not emp.manager_id:
        return _step(S_SKIPPED, reason="no manager assigned")

    mgr = (await session.execute(
        select(Employee).where(Employee.id == emp.manager_id)
    )).scalar_one_or_none()

    if not mgr or not mgr.entra_user_id:
        return _step(S_SKIPPED, reason="manager has no Entra account")

    try:
        await graph.set_manager(emp.entra_user_id, mgr.entra_user_id)
        await _audit(session, emp.id, M365Action.MANAGER_SET, M365AuditStatus.SUCCESS)
        return _step(S_SUCCESS, manager_upn=mgr.entra_upn)
    except GraphAPIError as e:
        await _audit(session, emp.id, M365Action.MANAGER_SET, M365AuditStatus.FAILED, error=str(e))
        return _step(S_FAILED, error=f"{e.code}: {e.message}")


async def _prov_groups(session, emp):
    """Step 3: Add to default security/distribution groups. Non-blocking."""
    try:
        results = await graph.add_to_groups(emp.entra_user_id)
        if not results:
            return _step(S_SKIPPED, reason="no default groups configured")

        all_ok = all(r["status"] in ("ADDED", "ALREADY_MEMBER") for r in results)
        await _audit(session, emp.id, M365Action.GROUPS_ADDED,
                     M365AuditStatus.SUCCESS if all_ok else M365AuditStatus.FAILED,
                     {"groups": results})
        return _step(S_SUCCESS if all_ok else S_FAILED, groups=results)
    except GraphAPIError as e:
        return _step(S_FAILED, error=f"{e.code}: {e.message}")


async def _prov_license(session, emp):
    """
    Step 4: Assign M365 license. The most failure-prone step.

    Edge cases handled:
    - No SKU configured → SKIPPED
    - License already assigned (manual Azure action or previous attempt) → SUCCESS (idempotent)
    - No licenses available → FAILED + creates CRITICAL task + emails IT/HR
    - Wrong SKU ID → FAILED with specific error
    - Graph API permission error → FAILED with remediation hint
    """
    if not settings.M365_LICENSE_SKU_ID:
        emp.m365_license_status = M365LicenseStatus.NONE
        return _step(S_SKIPPED, reason="no license SKU configured in .env")

    try:
        # ── Idempotent check: already has the license? ────
        existing = await graph.get_user_licenses(emp.entra_user_id)
        target = settings.M365_LICENSE_SKU_ID
        if any(lic["skuId"] == target for lic in existing):
            emp.m365_license_status = M365LicenseStatus.ASSIGNED
            emp.m365_license_sku = next(
                (lic["skuPartNumber"] for lic in existing if lic["skuId"] == target), target
            )
            await _audit(session, emp.id, M365Action.LICENSE_ASSIGNED, M365AuditStatus.SUCCESS,
                         {"note": "already assigned (detected)"})
            # Auto-resolve any pending license tasks
            await _resolve_task(session, emp, "Assign M365 license")
            return _step(S_SUCCESS, note="already assigned (manual Azure action or previous attempt)")

        # ── Check availability ────────────────────────────
        avail = await graph.check_license_availability()
        if avail["available"] <= 0:
            emp.m365_license_status = M365LicenseStatus.FAILED
            await _audit(session, emp.id, M365Action.LICENSE_FAILED, M365AuditStatus.FAILED,
                         {"available": 0, "total": avail["total"], "consumed": avail["consumed"]})

            # Create follow-up task (idempotent — won't duplicate)
            await _create_alert_task(session, emp,
                title=f"Assign M365 license to {emp.full_name}",
                description=(
                    f"Auto-assignment failed: {avail['consumed']}/{avail['total']} licenses consumed (0 available).\n\n"
                    f"Resolution:\n"
                    f"1. Purchase additional licenses from Microsoft 365 admin center\n"
                    f"   OR assign a license manually in Azure Portal > Users > {emp.entra_upn} > Licenses\n"
                    f"2. AssetCore will auto-detect the license on next page load and resume provisioning\n\n"
                    f"No manual retry needed — the system self-heals."
                ),
            )

            # Email notification (never blocks pipeline)
            await EmailService.send(session, "license_failure", {
                "employee": {"full_name": emp.full_name, "email": emp.email, "upn": emp.entra_upn},
                "license": avail, "company_name": settings.APP_NAME,
            }, employee_id=emp.id, triggered_by="m365.license_failed")

            await event_bus.emit(Events.M365_LICENSE_FAILED, {
                "employee_id": emp.id, "employee_name": emp.full_name,
                "available": 0, "total": avail["total"],
            })
            return _step(S_FAILED, error="No licenses available",
                         available=avail["available"], total=avail["total"],
                         consumed=avail["consumed"], recoverable=True)

        # ── Assign the license ────────────────────────────
        await graph.assign_license(emp.entra_user_id)
        emp.m365_license_status = M365LicenseStatus.ASSIGNED
        emp.m365_license_sku = avail["sku_name"]
        await _audit(session, emp.id, M365Action.LICENSE_ASSIGNED, M365AuditStatus.SUCCESS,
                     {"sku": avail["sku_name"]})
        await event_bus.emit(Events.M365_LICENSE_ASSIGNED, {"employee_id": emp.id, "sku": avail["sku_name"]})
        # Auto-resolve any pending license tasks
        await _resolve_task(session, emp, "Assign M365 license")
        return _step(S_SUCCESS, sku=avail["sku_name"])

    except GraphAPIError as e:
        emp.m365_license_status = M365LicenseStatus.FAILED
        await _audit(session, emp.id, M365Action.LICENSE_FAILED, M365AuditStatus.FAILED, error=str(e))

        # Specific error hints
        if "SubscriptionNotFound" in str(e.message) or "does not have a" in str(e.message):
            hint = f"Invalid SKU ID '{settings.M365_LICENSE_SKU_ID}'. Check M365_LICENSE_SKU_ID in .env."
        elif "MutuallyExclusiveViolation" in str(e.code):
            hint = "Conflicting license already assigned. Remove the conflicting license first."
        else:
            hint = f"{e.code}: {e.message}"

        return _step(S_FAILED, error=hint, graph_code=e.code, recoverable=True)


async def _prov_welcome(session, emp, steps):
    """Step 5: Send welcome email with credentials. Depends on account creation."""
    cs = steps.get("create_account", {})
    if cs.get("status") != S_SUCCESS:
        return _step(S_SKIPPED, reason="account not created")

    tp = cs.get("temp_password")
    if not tp:
        return _step(S_SKIPPED, reason="no temp password (existing active account)")

    try:
        r = await EmailService.send(session, "onboarding_welcome", {
            "employee": {
                "full_name": emp.full_name, "first_name": emp.first_name,
                "email": emp.email, "upn": emp.entra_upn,
            },
            "temp_password": tp, "company_name": settings.APP_NAME,
            "login_url": "https://portal.office.com",
            "license_status": emp.m365_license_status.value,
        }, to=[emp.email], employee_id=emp.id, triggered_by="onboarding.started")
        return _step(S_SUCCESS if r["status"] == "SENT" else S_FAILED, email=r)
    except Exception as e:
        logger.error(f"Welcome email error: {e}")
        return _step(S_FAILED, error=str(e), recoverable=True)


async def _prov_notify_it(session, emp, steps):
    """Step 6: Notify IT team about new account. Never blocks."""
    if not settings.EMAIL_IT_NOTIFY:
        return _step(S_SKIPPED, reason="EMAIL_IT_NOTIFY not configured")

    try:
        ls = steps.get("assign_license", {})
        r = await EmailService.send(session, "account_created", {
            "employee": {"full_name": emp.full_name, "email": emp.email, "upn": emp.entra_upn},
            "license_status": ls.get("status", "UNKNOWN"),
            "license_detail": ls.get("error") or ls.get("sku", ""),
            "company_name": settings.APP_NAME,
        }, to=[settings.EMAIL_IT_NOTIFY], employee_id=emp.id, triggered_by="m365.account_created")
        return _step(S_SUCCESS if r["status"] == "SENT" else S_FAILED, email=r)
    except Exception as e:
        return _step(S_FAILED, error=str(e), recoverable=True)


# ══════════════════════════════════════════════════════════
# DEPROVISIONING PIPELINE
# ══════════════════════════════════════════════════════════

async def deprovision(employee_id: str, retry: bool = False) -> dict:
    """
    Deprovision M365 account. Handles:
    - Account already deleted externally → graceful skip
    - Partial deprovisioning → resume from failed step
    - Employee was never provisioned → skip
    """
    if not settings.m365_enabled:
        return {"status": "skipped", "reason": "M365 not configured"}

    async with async_session_factory() as session:
        emp = await _load_emp(session, employee_id)
        if not emp:
            return {"status": "error", "reason": "Employee not found"}
        if not emp.entra_user_id:
            return {"status": "skipped", "reason": "No Entra account to deprovision"}

        if not _acquire_lock(emp):
            return {"status": "locked", "reason": "Another request is processing this pipeline"}

        try:
            # Check if account still exists in Azure
            try:
                if not await graph.user_exists(emp.entra_user_id):
                    emp.entra_account_enabled = False
                    emp.m365_license_status = M365LicenseStatus.NONE
                    emp.m365_provision_status = M365ProvisionStatus.DEPROVISIONED
                    _release_lock(emp)
                    await session.commit()
                    return {"status": "skipped", "reason": "Entra account already deleted in Azure"}
            except GraphAPIError:
                pass

            steps = dict(emp.m365_provision_steps or {})
            emp.m365_provision_status = M365ProvisionStatus.DEPROVISIONING

            # ── Step 1: Disable Account ───────────────────
            if _should_run(steps, "disable_account", retry):
                try:
                    await graph.disable_user(emp.entra_user_id)
                    emp.entra_account_enabled = False
                    await _audit(session, emp.id, M365Action.ACCOUNT_DISABLED, M365AuditStatus.SUCCESS)
                    steps["disable_account"] = _step(S_SUCCESS)
                except GraphAPIError as e:
                    steps["disable_account"] = _step(S_FAILED, error=f"{e.code}: {e.message}")

            # ── Step 2: Revoke Sessions ───────────────────
            if _should_run(steps, "revoke_sessions", retry):
                try:
                    await graph.revoke_sessions(emp.entra_user_id)
                    await _audit(session, emp.id, M365Action.SESSIONS_REVOKED, M365AuditStatus.SUCCESS)
                    steps["revoke_sessions"] = _step(S_SUCCESS)
                except GraphAPIError as e:
                    steps["revoke_sessions"] = _step(S_FAILED, error=f"{e.code}: {e.message}")

            # ── Step 3: Remove Licenses ───────────────────
            if _should_run(steps, "remove_licenses", retry):
                try:
                    removed = await graph.remove_all_licenses(emp.entra_user_id)
                    emp.m365_license_status = M365LicenseStatus.NONE
                    emp.m365_license_sku = None
                    await _audit(session, emp.id, M365Action.LICENSE_REMOVED, M365AuditStatus.SUCCESS,
                                 {"removed_count": len(removed)})
                    steps["remove_licenses"] = _step(S_SUCCESS, removed_count=len(removed))
                except GraphAPIError as e:
                    steps["remove_licenses"] = _step(S_FAILED, error=f"{e.code}: {e.message}")

            # ── Step 4: Remove Groups ─────────────────────
            if _should_run(steps, "remove_groups", retry):
                try:
                    results = await graph.remove_from_all_groups(emp.entra_user_id)
                    await _audit(session, emp.id, M365Action.GROUPS_REMOVED, M365AuditStatus.SUCCESS,
                                 {"groups": results})
                    steps["remove_groups"] = _step(S_SUCCESS, groups=results)
                except GraphAPIError as e:
                    steps["remove_groups"] = _step(S_FAILED, error=f"{e.code}: {e.message}")

            # ── Step 5: Notify Offboard ───────────────────
            if _should_run(steps, "notify_offboard", retry):
                notify_to = [a for a in [settings.EMAIL_IT_NOTIFY, settings.EMAIL_HR_NOTIFY] if a]
                if not notify_to:
                    steps["notify_offboard"] = _step(S_SKIPPED, reason="no recipients configured")
                else:
                    r = await EmailService.send(session, "offboarding_notice", {
                        "employee": {"full_name": emp.full_name, "email": emp.email, "upn": emp.entra_upn},
                        "company_name": settings.APP_NAME,
                    }, to=notify_to, employee_id=emp.id, triggered_by="offboarding.started")
                    steps["notify_offboard"] = _step(S_SUCCESS if r["status"] == "SENT" else S_FAILED, email=r)

            # ── Final status ──────────────────────────────
            complete = all(
                steps.get(s, {}).get("status") in (S_SUCCESS, S_SKIPPED)
                for s in DEPROV_STEPS
            )
            emp.m365_provision_status = (
                M365ProvisionStatus.DEPROVISIONED if complete else M365ProvisionStatus.STALLED
            )
            emp.m365_provision_steps = steps
            _release_lock(emp)
            await session.commit()

            await event_bus.emit(Events.M365_ACCOUNT_DISABLED, {
                "employee_id": employee_id, "complete": complete,
            })
            logger.info(f"Deprovision {'COMPLETE' if complete else 'PARTIAL'} for {emp.full_name}")
            return _result(employee_id, "deprovision", steps, complete=complete)

        except Exception as e:
            _release_lock(emp)
            await session.commit()
            logger.error(f"Deprovision error for {employee_id}: {e}", exc_info=True)
            return {"status": "error", "reason": str(e)}


# ══════════════════════════════════════════════════════════
# SELF-HEALING LIVE FETCH
# ══════════════════════════════════════════════════════════

async def live_fetch(session: AsyncSession, employee: Employee) -> dict:
    """
    Real-time Graph API fetch — called on EVERY employee detail page load.

    This is the self-healing engine. It:
    1. Fetches fresh data from Graph API (profile, licenses, groups, devices, sign-in)
    2. Auto-detects changes made outside AssetCore (manual license assignment, external deletion)
    3. Auto-resumes stalled pipelines when the blocking condition is resolved
    4. Falls back to cached data on API failure (never crashes the page)

    Self-healing scenarios:
    - License was FAILED → now assigned in Azure → mark SUCCESS → resume pipeline
    - License was FAILED "no available" → licenses now available → retry assignment
    - Account disabled externally → update local state + alert
    - Account deleted externally → mark deleted + alert
    - License removed externally → update local state + alert
    """
    if not employee.entra_user_id:
        return {"_live": False, "reason": "no Entra account"}
    if not settings.m365_enabled:
        return {"_live": False, "reason": "M365 not configured"}

    result = {"_live": True, "_fetched_at": _now(), "_stale": False, "_healed": []}

    # ── Fetch Profile ─────────────────────────────────────
    try:
        profile = await graph.fetch_user_profile(employee.entra_user_id)
        employee.entra_profile = profile

        # Detect external disable
        was_enabled = employee.entra_account_enabled
        employee.entra_account_enabled = profile.get("accountEnabled")
        if was_enabled and not profile.get("accountEnabled"):
            result["_healed"].append("account_disabled_externally")
            await _create_alert_task(session, employee,
                title=f"M365 account disabled externally: {employee.full_name}",
                description=(
                    f"The Entra ID account for {employee.full_name} ({employee.entra_upn}) was disabled "
                    f"outside of AssetCore. If this was intentional, no action needed. "
                    f"If unexpected, re-enable in Azure Portal or AssetCore."
                ),
                category=TaskCategory.ACCESS, priority=TaskPriority.HIGH,
            )

        result["profile"] = profile

    except GraphNotFoundError:
        # Account deleted externally
        result["_account_deleted"] = True
        result["_stale"] = True
        result["_healed"].append("account_deleted_externally")
        employee.entra_account_enabled = None
        employee.entra_last_synced_at = _utcnow()
        await _create_alert_task(session, employee,
            title=f"M365 account deleted externally: {employee.full_name}",
            description=(
                f"The Entra ID account ({employee.entra_upn}) for {employee.full_name} no longer exists in Azure. "
                f"It was deleted outside of AssetCore. You can re-provision from the employee detail page."
            ),
            category=TaskCategory.ACCESS, priority=TaskPriority.CRITICAL,
        )
        return result

    except GraphAPIError as e:
        result["profile"] = employee.entra_profile
        result["_stale"] = True
        result["_profile_error"] = f"{e.code}: {e.message}"

    # ── Fetch Licenses + Self-Heal ────────────────────────
    license_healed = False
    try:
        licenses = await graph.get_user_licenses(employee.entra_user_id)
        result["licenses"] = licenses
        target = settings.M365_LICENSE_SKU_ID

        if target:
            has_target_license = any(lic["skuId"] == target for lic in licenses)

            if has_target_license and employee.m365_license_status != M365LicenseStatus.ASSIGNED:
                # ✅ SELF-HEAL: License was manually assigned in Azure!
                logger.info(f"SELF-HEAL: License auto-detected for {employee.full_name}")
                employee.m365_license_status = M365LicenseStatus.ASSIGNED
                employee.m365_license_sku = next(
                    (lic["skuPartNumber"] for lic in licenses if lic["skuId"] == target), ""
                )
                result["_healed"].append("license_auto_detected")
                license_healed = True

                # Auto-resolve pending license tasks
                await _resolve_task(session, employee, "Assign M365 license")
                await _audit(session, employee.id, M365Action.LICENSE_ASSIGNED,
                             M365AuditStatus.SUCCESS, {"note": "auto-detected via live fetch"})

            elif not has_target_license and employee.m365_license_status == M365LicenseStatus.ASSIGNED:
                # ⚠️ License removed externally
                logger.warning(f"ALERT: License removed externally for {employee.full_name}")
                employee.m365_license_status = M365LicenseStatus.NONE
                employee.m365_license_sku = None
                result["_healed"].append("license_removed_externally")

                await _create_alert_task(session, employee,
                    title=f"M365 license removed externally: {employee.full_name}",
                    description=(
                        f"The M365 license for {employee.full_name} ({employee.entra_upn}) was removed "
                        f"outside of AssetCore. Their mailbox and Office apps may stop working."
                    ),
                    priority=TaskPriority.HIGH,
                )

    except GraphAPIError as e:
        result["_license_error"] = f"{e.code}: {e.message}"

    # ── Fetch Groups ──────────────────────────────────────
    try:
        groups = await graph.fetch_user_groups(employee.entra_user_id)
        employee.entra_groups = groups
        result["groups"] = groups
    except GraphAPIError as e:
        result["groups"] = employee.entra_groups
        result["_groups_error"] = f"{e.code}: {e.message}"

    # ── Fetch Devices ─────────────────────────────────────
    try:
        devices = await graph.fetch_user_devices(employee.entra_user_id)
        employee.entra_devices = devices
        result["devices"] = devices
    except GraphAPIError as e:
        result["devices"] = employee.entra_devices
        result["_devices_error"] = f"{e.code}: {e.message}"

    # ── Fetch Sign-In Activity ────────────────────────────
    try:
        sign_in = await graph.fetch_user_sign_in(employee.entra_user_id)
        employee.entra_sign_in = sign_in
        result["sign_in"] = sign_in
    except GraphAPIError as e:
        result["sign_in"] = employee.entra_sign_in
        result["_signin_error"] = f"{e.code}: {e.message}"

    employee.entra_last_synced_at = _utcnow()

    # ── AUTO-RESUME STALLED PIPELINE ──────────────────────
    if employee.m365_pipeline_stalled and result["_healed"]:
        resume_result = await _try_auto_resume(session, employee, license_healed)
        if resume_result:
            result["_auto_resumed"] = resume_result

    return result


async def _try_auto_resume(session: AsyncSession, emp: Employee, license_healed: bool) -> dict | None:
    """
    Attempt to auto-resume a stalled pipeline.
    Called from live_fetch when self-healing detects a resolved condition.

    Returns resume result or None if nothing to resume.
    """
    steps = dict(emp.m365_provision_steps or {})
    if not steps:
        return None

    # Only resume provision pipeline (not deprovision)
    if emp.m365_provision_status not in (M365ProvisionStatus.STALLED, M365ProvisionStatus.RESUMING):
        return None

    # Check: which steps need resuming?
    resumed_steps = []
    any_change = False

    # If license was healed (manually assigned), mark the step as SUCCESS
    if license_healed and steps.get("assign_license", {}).get("status") == S_FAILED:
        steps["assign_license"] = _step(S_SUCCESS, note="auto-healed: license detected via live fetch")
        resumed_steps.append("assign_license")
        any_change = True
        logger.info(f"AUTO-RESUME: License step healed for {emp.full_name}")

    # If license step was FAILED "no available" but licenses now exist, try assigning
    if (not license_healed
        and steps.get("assign_license", {}).get("status") == S_FAILED
        and steps.get("assign_license", {}).get("recoverable")):
        try:
            avail = await graph.check_license_availability()
            if avail["available"] > 0:
                logger.info(f"AUTO-RESUME: Licenses now available ({avail['available']}), retrying for {emp.full_name}")
                steps["assign_license"] = await _prov_license(session, emp)
                resumed_steps.append("assign_license")
                any_change = True
        except GraphAPIError:
            pass

    # Now try to resume any PENDING/FAILED downstream steps
    if steps.get("assign_license", {}).get("status") in (S_SUCCESS, S_SKIPPED):
        # Welcome email — retry if it was FAILED or PENDING (mailbox should be ready now)
        if steps.get("send_welcome", {}).get("status") in (S_FAILED, S_PENDING):
            steps["send_welcome"] = await _prov_welcome(session, emp, steps)
            resumed_steps.append("send_welcome")
            any_change = True

        # IT notification — retry if FAILED
        if steps.get("notify_it", {}).get("status") == S_FAILED:
            steps["notify_it"] = await _prov_notify_it(session, emp, steps)
            resumed_steps.append("notify_it")
            any_change = True

    if any_change:
        emp.m365_provision_steps = steps
        complete = all(
            steps.get(s, {}).get("status") in (S_SUCCESS, S_SKIPPED)
            for s in PROVISION_STEPS
        )
        if complete:
            emp.m365_provision_status = M365ProvisionStatus.COMPLETED
            emp.m365_provision_error = None
            logger.info(f"AUTO-RESUME: Pipeline now COMPLETE for {emp.full_name}")
        else:
            has_failures = any(
                steps.get(s, {}).get("status") == S_FAILED for s in PROVISION_STEPS
            )
            if has_failures:
                emp.m365_provision_status = M365ProvisionStatus.STALLED
            else:
                emp.m365_provision_status = M365ProvisionStatus.PROVISIONING

        return {
            "resumed_steps": resumed_steps,
            "pipeline_complete": complete,
            "steps": _summary(steps),
        }

    return None


# ══════════════════════════════════════════════════════════
# DASHBOARD: STALLED PIPELINES
# ══════════════════════════════════════════════════════════

async def get_stalled_pipelines(session: AsyncSession) -> list[dict]:
    """
    Get all employees with stalled provisioning pipelines.
    Called by dashboard to show actionable items.
    Also attempts auto-resume for each stalled employee (batch heal).
    """
    result = await session.execute(
        select(Employee).where(
            Employee.m365_provision_status == M365ProvisionStatus.STALLED
        ).order_by(Employee.updated_at.desc())
    )
    employees = result.scalars().all()

    stalled = []
    for emp in employees:
        steps = emp.m365_provision_steps or {}
        failed_steps = [
            {"step": s, "error": steps.get(s, {}).get("error", "Unknown"),
             "recoverable": steps.get(s, {}).get("recoverable", False)}
            for s in PROVISION_STEPS + DEPROV_STEPS
            if steps.get(s, {}).get("status") == S_FAILED
        ]
        stalled.append({
            "employee_id": emp.id,
            "employee_name": emp.full_name,
            "email": emp.email,
            "entra_upn": emp.entra_upn,
            "provision_status": emp.m365_provision_status.value,
            "retries": emp.m365_provision_retries,
            "failed_steps": failed_steps,
            "last_attempt": emp.updated_at.isoformat() if emp.updated_at else None,
        })

    return stalled


async def get_provision_summary(session: AsyncSession) -> dict:
    """Dashboard summary of all M365 provisioning states."""
    result = await session.execute(select(Employee))
    employees = result.scalars().all()

    summary = {
        "total_employees": len(employees),
        "m365_completed": 0,
        "m365_stalled": 0,
        "m365_provisioning": 0,
        "m365_idle": 0,
        "m365_deprovisioned": 0,
        "license_assigned": 0,
        "license_failed": 0,
        "license_none": 0,
    }
    for emp in employees:
        status = emp.m365_provision_status
        if status == M365ProvisionStatus.COMPLETED:
            summary["m365_completed"] += 1
        elif status == M365ProvisionStatus.STALLED:
            summary["m365_stalled"] += 1
        elif status in (M365ProvisionStatus.PROVISIONING, M365ProvisionStatus.RESUMING):
            summary["m365_provisioning"] += 1
        elif status == M365ProvisionStatus.DEPROVISIONED:
            summary["m365_deprovisioned"] += 1
        else:
            summary["m365_idle"] += 1

        lic = emp.m365_license_status
        if lic == M365LicenseStatus.ASSIGNED:
            summary["license_assigned"] += 1
        elif lic == M365LicenseStatus.FAILED:
            summary["license_failed"] += 1
        else:
            summary["license_none"] += 1

    return summary


# ══════════════════════════════════════════════════════════
# EVENT BUS LISTENERS
# ══════════════════════════════════════════════════════════

async def _on_onboarding_started(event_name, payload):
    """Auto-provision when onboarding starts."""
    eid = payload.get("data", {}).get("employee_id")
    if eid:
        try:
            await provision(eid)
        except Exception as e:
            logger.error(f"Auto-provision failed for {eid}: {e}", exc_info=True)

async def _on_offboarding_started(event_name, payload):
    """Auto-deprovision when offboarding starts."""
    eid = payload.get("data", {}).get("employee_id")
    if eid:
        try:
            await deprovision(eid)
        except Exception as e:
            logger.error(f"Auto-deprovision failed for {eid}: {e}", exc_info=True)

async def _on_task_created(event_name, payload):
    """Send email notification for new task assignments."""
    data = payload.get("data", {})
    email = data.get("assignee_email")
    if not email or not settings.email_enabled:
        return
    try:
        async with async_session_factory() as session:
            await EmailService.send(session, "task_assigned", {
                "task": {
                    "title": data.get("task_title", ""),
                    "priority": data.get("priority", ""),
                    "due_date": data.get("due_date", "Not set"),
                    "description": data.get("description", ""),
                },
                "assignee": {"full_name": data.get("assignee_name", ""), "email": email},
                "company_name": settings.APP_NAME,
            }, to=[email], triggered_by="task.created")
            await session.commit()
    except Exception as e:
        logger.error(f"Task email failed: {e}")


def register_m365_listeners():
    """Register all M365 pipeline event listeners. Called at app startup."""
    event_bus.on(Events.ONBOARDING_STARTED, _on_onboarding_started)
    event_bus.on(Events.OFFBOARDING_STARTED, _on_offboarding_started)
    event_bus.on(Events.TASK_CREATED, _on_task_created)
    logger.info("M365Pipeline: registered event listeners (self-healing, zero background jobs)")


# ══════════════════════════════════════════════════════════
# RESULT BUILDER
# ══════════════════════════════════════════════════════════

def _result(employee_id: str, pipeline: str, steps: dict, complete: bool) -> dict:
    return {
        "employee_id": employee_id,
        "pipeline": pipeline,
        "steps": steps,
        "summary": _summary(steps),
        "complete": complete,
    }
