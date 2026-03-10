"""
Bulk Import Routes — Enterprise Data Migration.

Endpoints:
  GET  /import/templates/employees    → Download employee CSV template
  GET  /import/templates/devices      → Download device CSV template
  POST /import/employees              → Import employees from CSV
  POST /import/devices                → Import devices from CSV
  GET  /export/employees              → Export employees as CSV
  GET  /export/devices                → Export devices as CSV

All import endpoints support:
  - File upload (multipart) or raw CSV body
  - dry_run=true query param for validation-only mode
  - Row-level error reporting (one bad row never kills the batch)
"""
from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser
from app.core.permissions import require_permission
from app.database import get_db
from app.services.bulk_import_service import (
    export_devices_csv,
    export_employees_csv,
    generate_device_csv_template,
    generate_employee_csv_template,
    import_devices,
    import_employees,
)

router = APIRouter(tags=["Bulk Import / Export"])


# ══════════════════════════════════════════════════════════
# CSV TEMPLATES
# ══════════════════════════════════════════════════════════

@router.get("/import/templates/employees")
async def employee_csv_template():
    """
    Download a sample CSV template for employee import.

    Columns:
    - first_name, last_name, email (required)
    - phone, job_title, department, hire_date, start_date, status
    - manager_email (links manager by email — works regardless of CSV order)
    - address, city, state, zip_code, country
    - emergency_name, emergency_phone
    - entra_upn, entra_user_id (optional — pre-link existing Azure accounts)
    """
    content = generate_employee_csv_template()
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=employee_import_template.csv"},
    )


@router.get("/import/templates/devices")
async def device_csv_template():
    """
    Download a sample CSV template for device import.

    Columns:
    - name, category (required)
    - serial_number, asset_tag (unique — used for dedup)
    - manufacturer, model, condition, cost, purchase_date, warranty_expiry, status, notes
    - assigned_to_email OR assigned_to_code (links device to employee)
    """
    content = generate_device_csv_template()
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=device_import_template.csv"},
    )


# ══════════════════════════════════════════════════════════
# EMPLOYEE IMPORT
# ══════════════════════════════════════════════════════════

@router.post("/import/employees")
async def upload_employees(
    file: UploadFile = File(...),
    dry_run: bool = Query(False, description="Validate only — no database writes"),
    auto_create_departments: bool = Query(True, description="Auto-create departments from CSV"),
    match_entra: bool = Query(True, description="Match employees to existing Entra accounts"),
    default_status: str = Query("ACTIVE", description="Default status for rows without one"),
    user: CurrentUser = Depends(require_permission("employees.create")),
    session: AsyncSession = Depends(get_db),
):
    """
    Import employees from CSV file.

    **Workflow:**
    1. Download the template: GET /import/templates/employees
    2. Fill in your data (existing employees are auto-skipped by email)
    3. Upload with dry_run=true first to validate
    4. Upload with dry_run=false to commit

    **Features:**
    - Deduplicates by email (existing employees skipped, not overwritten)
    - Auto-creates departments or matches by name
    - Two-pass manager linking (handles any CSV row order)
    - Auto-matches to existing Entra ID accounts (searches Azure by email)
    - Auto-detects M365 licenses for matched accounts
    - Row-level error tracking (one bad row never fails the batch)

    **For existing employees with M365 accounts:**
    Include entra_upn and/or entra_user_id columns to pre-link Azure accounts.
    Or leave them empty and set match_entra=true — the system searches Azure by email.
    """
    content = await file.read()

    # Handle BOM
    if content[:3] == b"\xef\xbb\xbf":
        content = content[3:]

    try:
        csv_text = content.decode("utf-8")
    except UnicodeDecodeError:
        csv_text = content.decode("utf-8-sig")

    return await import_employees(
        session, csv_text,
        dry_run=dry_run,
        auto_create_departments=auto_create_departments,
        match_entra=match_entra,
        default_status=default_status,
        actor_id=user.user_id,
    )


# ══════════════════════════════════════════════════════════
# DEVICE IMPORT
# ══════════════════════════════════════════════════════════

@router.post("/import/devices")
async def upload_devices(
    file: UploadFile = File(...),
    dry_run: bool = Query(False, description="Validate only — no database writes"),
    user: CurrentUser = Depends(require_permission("devices.create")),
    session: AsyncSession = Depends(get_db),
):
    """
    Import devices from CSV file.

    **Workflow:**
    1. Download the template: GET /import/templates/devices
    2. Fill in your data (existing devices are auto-skipped by serial_number/asset_tag)
    3. Upload with dry_run=true first to validate
    4. Upload with dry_run=false to commit

    **Employee assignment:**
    Use assigned_to_email OR assigned_to_code column to link devices to employees.
    If the employee isn't found, the device is imported as AVAILABLE (with a warning).

    **Import order matters:** Import employees FIRST, then devices.
    This ensures device assignments can find the employees.
    """
    content = await file.read()

    if content[:3] == b"\xef\xbb\xbf":
        content = content[3:]

    try:
        csv_text = content.decode("utf-8")
    except UnicodeDecodeError:
        csv_text = content.decode("utf-8-sig")

    return await import_devices(
        session, csv_text,
        dry_run=dry_run,
        actor_id=user.user_id,
    )


# ══════════════════════════════════════════════════════════
# EXPORT
# ══════════════════════════════════════════════════════════

@router.get("/export/employees")
async def download_employees(
    user: CurrentUser = Depends(require_permission("employees.list")),
    session: AsyncSession = Depends(get_db),
):
    """
    Export all employees as CSV.
    Includes M365 status, Entra UPN, license info.
    Useful for backup, audit, or migrating to another system.
    """
    csv_content = await export_employees_csv(session)
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=employees_export.csv"},
    )


@router.get("/export/devices")
async def download_devices(
    user: CurrentUser = Depends(require_permission("devices.list")),
    session: AsyncSession = Depends(get_db),
):
    """
    Export all devices as CSV with current assignment info.
    Includes assigned_to_email and assigned_to_code for re-import.
    """
    csv_content = await export_devices_csv(session)
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=devices_export.csv"},
    )
