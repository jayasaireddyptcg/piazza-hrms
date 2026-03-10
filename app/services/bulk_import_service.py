"""
Bulk Import Service — Enterprise Data Migration Engine.

Handles Day 1 migration from legacy systems:
  - Employee import with Entra ID auto-matching and license detection
  - Device import with employee assignment linking
  - Two-pass manager resolution (handles any CSV row order)
  - Department auto-creation
  - Row-level error tracking (one bad row never kills the batch)
  - Dry-run validation mode
  - CSV template generation

Import Order (handled automatically):
  1. Departments (auto-created from employee CSV)
  2. Employees (with dedup, validation, Entra matching)
  3. Manager linking (second pass after all employees exist)
  4. Devices (with employee assignment linking)
"""
import csv
import io
import logging
from datetime import date, datetime, timezone

from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.events import Events, event_bus
from app.models.department import Department
from app.models.device import Device, DeviceAssignment, DeviceCondition, DeviceStatus
from app.models.employee import Employee, EmployeeStatus, M365LicenseStatus, M365ProvisionStatus

logger = logging.getLogger(__name__)
settings = get_settings()


# ══════════════════════════════════════════════════════════
# CSV TEMPLATES
# ══════════════════════════════════════════════════════════

EMPLOYEE_CSV_HEADERS = [
    "first_name", "last_name", "email", "phone", "job_title",
    "department", "hire_date", "start_date", "status",
    "manager_email", "address", "city", "state", "zip_code", "country",
    "emergency_name", "emergency_phone",
    # Optional M365 fields — for linking existing Azure accounts
    "entra_upn", "entra_user_id",
]

DEVICE_CSV_HEADERS = [
    "name", "category", "serial_number", "asset_tag",
    "manufacturer", "model", "condition", "cost",
    "purchase_date", "warranty_expiry", "status", "notes",
    # Assignment — link to employee by email or employee code
    "assigned_to_email", "assigned_to_code",
]

EMPLOYEE_CSV_SAMPLE = """first_name,last_name,email,phone,job_title,department,hire_date,start_date,status,manager_email,address,city,state,zip_code,country,emergency_name,emergency_phone,entra_upn,entra_user_id
John,Doe,john.doe@company.com,555-0101,Software Engineer,Engineering,2023-01-15,2023-01-20,ACTIVE,jane.smith@company.com,123 Main St,New York,NY,10001,US,Mary Doe,555-0199,john.doe@company.onmicrosoft.com,
Jane,Smith,jane.smith@company.com,555-0102,VP Engineering,Engineering,2020-06-01,2020-06-15,ACTIVE,,456 Oak Ave,New York,NY,10002,US,Bob Smith,555-0198,,
Alice,Johnson,alice.johnson@company.com,555-0103,Product Manager,Product,2022-03-10,2022-03-15,ACTIVE,jane.smith@company.com,789 Elm St,Brooklyn,NY,11201,US,Tom Johnson,555-0197,,
"""

DEVICE_CSV_SAMPLE = """name,category,serial_number,asset_tag,manufacturer,model,condition,cost,purchase_date,warranty_expiry,status,notes,assigned_to_email,assigned_to_code
MacBook Pro 16,Laptop,SN-MBP-001,AT-001,Apple,MacBook Pro 16-inch,GOOD,2499.99,2023-06-15,2026-06-15,IN_USE,,john.doe@company.com,
ThinkPad X1 Carbon,Laptop,SN-TP-002,AT-002,Lenovo,X1 Carbon Gen 11,NEW,1899.00,2024-01-10,2027-01-10,IN_USE,,alice.johnson@company.com,
Dell U2723QE,Monitor,SN-MON-003,AT-003,Dell,U2723QE 27-inch,GOOD,519.99,2023-03-01,2026-03-01,AVAILABLE,,,,
iPhone 15 Pro,Phone,SN-IP-004,AT-004,Apple,iPhone 15 Pro,NEW,999.00,2024-02-01,2025-02-01,IN_USE,Company phone,,EMP-10001
"""


def generate_employee_csv_template() -> str:
    return EMPLOYEE_CSV_SAMPLE.strip()

def generate_device_csv_template() -> str:
    return DEVICE_CSV_SAMPLE.strip()


# ══════════════════════════════════════════════════════════
# CSV PARSING
# ══════════════════════════════════════════════════════════

def _parse_csv(content: str) -> tuple[list[str], list[dict]]:
    """Parse CSV content into headers and rows. Returns (headers, rows)."""
    reader = csv.DictReader(io.StringIO(content.strip()))
    headers = reader.fieldnames or []
    rows = []
    for i, row in enumerate(reader):
        row["_row_num"] = i + 2  # +2 because row 1 is header, data starts at 2
        rows.append(row)
    return headers, rows


def _clean(val: str | None) -> str | None:
    """Strip whitespace, return None for empty."""
    if val is None:
        return None
    val = val.strip()
    return val if val else None


def _parse_date(val: str | None) -> date | None:
    """Parse date from common formats."""
    val = _clean(val)
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def _parse_float(val: str | None) -> float | None:
    val = _clean(val)
    if not val:
        return None
    try:
        return float(val.replace(",", "").replace("$", ""))
    except ValueError:
        return None


# ══════════════════════════════════════════════════════════
# EMPLOYEE IMPORT
# ══════════════════════════════════════════════════════════

async def import_employees(
    session: AsyncSession,
    csv_content: str,
    *,
    dry_run: bool = False,
    auto_create_departments: bool = True,
    match_entra: bool = True,
    default_status: str = "ACTIVE",
    actor_id: str | None = None,
) -> dict:
    """
    Import employees from CSV.

    Features:
    - Validates every field per row
    - Deduplicates by email (skip existing)
    - Auto-creates departments or matches by name
    - Two-pass manager linking (handles any CSV order)
    - Links existing Entra accounts by UPN or email
    - Auto-detects M365 licenses for matched accounts
    - Dry-run mode: validates without inserting

    Args:
        csv_content: Raw CSV string
        dry_run: If True, validate only — no database writes
        auto_create_departments: Create departments that don't exist
        match_entra: Try to match employees to existing Entra accounts
        default_status: Default employee status for rows without one
        actor_id: ID of the user performing the import
    """
    headers, rows = _parse_csv(csv_content)

    # Validate required headers
    required = {"first_name", "last_name", "email"}
    missing_headers = required - set(headers)
    if missing_headers:
        return {
            "status": "error",
            "reason": f"Missing required CSV columns: {', '.join(sorted(missing_headers))}",
            "required_columns": sorted(required),
            "found_columns": headers,
        }

    result = {
        "status": "dry_run" if dry_run else "completed",
        "total_rows": len(rows),
        "imported": 0,
        "skipped": 0,
        "errors": [],
        "departments_created": [],
        "managers_linked": 0,
        "entra_matched": 0,
        "warnings": [],
    }

    # ── Phase 1: Validate all rows ────────────────────────
    valid_rows = []
    existing_emails = set()
    # Load existing employees
    db_employees = (await session.execute(select(Employee))).scalars().all()
    existing_email_map = {e.email.lower(): e for e in db_employees}
    existing_code_map = {e.employee_code: e for e in db_employees}

    seen_emails = set()

    for row in rows:
        row_num = row["_row_num"]
        errors = []

        first_name = _clean(row.get("first_name"))
        last_name = _clean(row.get("last_name"))
        email = _clean(row.get("email"))

        if not first_name:
            errors.append("first_name is required")
        if not last_name:
            errors.append("last_name is required")
        if not email:
            errors.append("email is required")
        elif "@" not in email:
            errors.append(f"invalid email: {email}")

        if email:
            email_lower = email.lower()
            if email_lower in existing_email_map:
                result["skipped"] += 1
                result["warnings"].append({
                    "row": row_num, "email": email,
                    "warning": "Employee already exists — skipped",
                })
                continue
            if email_lower in seen_emails:
                errors.append(f"duplicate email in CSV: {email}")
            seen_emails.add(email_lower)

        # Parse dates
        hire_date = _parse_date(row.get("hire_date"))
        start_date = _parse_date(row.get("start_date"))
        if not hire_date:
            hire_date = date.today()
            result["warnings"].append({
                "row": row_num, "warning": "hire_date missing, using today",
            })

        # Validate status
        status_str = _clean(row.get("status")) or default_status
        try:
            status = EmployeeStatus(status_str)
        except ValueError:
            valid_statuses = [s.value for s in EmployeeStatus]
            errors.append(f"invalid status '{status_str}'. Valid: {', '.join(valid_statuses)}")
            status = EmployeeStatus.ACTIVE

        if errors:
            result["errors"].append({"row": row_num, "errors": errors, "email": email})
            continue

        valid_rows.append({
            "row_num": row_num,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": _clean(row.get("phone")),
            "job_title": _clean(row.get("job_title")),
            "department": _clean(row.get("department")),
            "hire_date": hire_date,
            "start_date": start_date,
            "status": status,
            "manager_email": _clean(row.get("manager_email")),
            "address": _clean(row.get("address")),
            "city": _clean(row.get("city")),
            "state": _clean(row.get("state")),
            "zip_code": _clean(row.get("zip_code")),
            "country": _clean(row.get("country")),
            "emergency_name": _clean(row.get("emergency_name")),
            "emergency_phone": _clean(row.get("emergency_phone")),
            "entra_upn": _clean(row.get("entra_upn")),
            "entra_user_id": _clean(row.get("entra_user_id")),
        })

    if dry_run:
        result["valid_rows"] = len(valid_rows)
        result["would_import"] = len(valid_rows)
        # In dry-run, also resolve departments/managers to show what would happen
        dept_names = {r["department"] for r in valid_rows if r["department"]}
        existing_depts = (await session.execute(select(Department))).scalars().all()
        existing_dept_names = {d.name.lower() for d in existing_depts}
        new_depts = [d for d in dept_names if d.lower() not in existing_dept_names]
        result["departments_would_create"] = new_depts if auto_create_departments else []
        result["departments_missing"] = new_depts if not auto_create_departments else []
        return result

    # ── Phase 2: Resolve departments ──────────────────────
    dept_names = {r["department"] for r in valid_rows if r["department"]}
    existing_depts = (await session.execute(select(Department))).scalars().all()
    dept_map = {d.name.lower(): d for d in existing_depts}

    for dept_name in dept_names:
        if dept_name.lower() not in dept_map:
            if auto_create_departments:
                dept = Department(name=dept_name)
                session.add(dept)
                await session.flush()
                dept_map[dept_name.lower()] = dept
                result["departments_created"].append(dept_name)
                logger.info(f"Import: auto-created department '{dept_name}'")
            else:
                result["warnings"].append({
                    "warning": f"Department '{dept_name}' not found and auto_create_departments=false",
                })

    # ── Phase 3: Generate employee codes ──────────────────
    code_result = await session.execute(select(func.max(Employee.employee_code)))
    last_code = code_result.scalar_one_or_none()
    next_num = int(last_code.split("-")[1]) + 1 if last_code else 10001

    # ── Phase 4: Insert employees ─────────────────────────
    imported_employees = {}  # email -> Employee

    for row in valid_rows:
        try:
            code = f"EMP-{next_num}"
            next_num += 1

            dept_id = None
            if row["department"]:
                dept = dept_map.get(row["department"].lower())
                if dept:
                    dept_id = dept.id

            emp = Employee(
                employee_code=code,
                first_name=row["first_name"],
                last_name=row["last_name"],
                email=row["email"],
                phone=row["phone"],
                job_title=row["job_title"],
                department_id=dept_id,
                hire_date=row["hire_date"],
                start_date=row["start_date"],
                status=row["status"],
                address=row["address"],
                city=row["city"],
                state=row["state"],
                zip_code=row["zip_code"],
                country=row["country"],
                emergency_name=row["emergency_name"],
                emergency_phone=row["emergency_phone"],
            )

            # Pre-link Entra account if provided in CSV
            if row.get("entra_user_id"):
                emp.entra_user_id = row["entra_user_id"]
                emp.entra_upn = row.get("entra_upn") or row["email"]
                emp.m365_provision_status = M365ProvisionStatus.COMPLETED
                emp.m365_provision_steps = {
                    "create_account": {"status": "SUCCESS", "note": "pre-linked via import"},
                    "set_manager": {"status": "SKIPPED", "note": "import"},
                    "add_groups": {"status": "SKIPPED", "note": "import"},
                    "assign_license": {"status": "SKIPPED", "note": "import — verify via live fetch"},
                    "send_welcome": {"status": "SKIPPED", "note": "existing employee"},
                    "notify_it": {"status": "SKIPPED", "note": "import"},
                }
            elif row.get("entra_upn"):
                emp.entra_upn = row["entra_upn"]
                # Will be matched in Phase 5

            session.add(emp)
            await session.flush()
            imported_employees[row["email"].lower()] = emp
            result["imported"] += 1

        except Exception as e:
            result["errors"].append({
                "row": row["row_num"], "email": row["email"],
                "errors": [f"Insert failed: {str(e)}"],
            })
            logger.error(f"Import: failed to insert {row['email']}: {e}")

    # ── Phase 5: Two-pass manager linking ─────────────────
    # Now all employees exist (both imported and pre-existing)
    all_emp_result = await session.execute(select(Employee))
    all_employees = {e.email.lower(): e for e in all_emp_result.scalars().all()}

    for row in valid_rows:
        mgr_email = row.get("manager_email")
        if not mgr_email:
            continue

        emp = all_employees.get(row["email"].lower())
        mgr = all_employees.get(mgr_email.lower())

        if emp and mgr:
            emp.manager_id = mgr.id
            result["managers_linked"] += 1
        elif not mgr:
            result["warnings"].append({
                "row": row["row_num"],
                "warning": f"Manager '{mgr_email}' not found for {row['email']}",
            })

    # ── Phase 6: Entra ID matching (optional) ─────────────
    if match_entra and settings.m365_enabled:
        result["entra_matched"] = await _match_entra_accounts(session, imported_employees, result)

    await session.flush()

    await event_bus.emit("import.employees_completed", {
        "imported": result["imported"],
        "skipped": result["skipped"],
        "errors": len(result["errors"]),
    }, actor_id=actor_id)

    logger.info(
        f"Employee import complete: {result['imported']} imported, "
        f"{result['skipped']} skipped, {len(result['errors'])} errors"
    )
    return result


async def _match_entra_accounts(
    session: AsyncSession, employees: dict[str, Employee], result: dict
) -> int:
    """
    Match imported employees to existing Entra ID accounts.

    For each employee without entra_user_id:
    1. Search Azure by email/UPN
    2. If found, link entra_user_id and UPN
    3. Check if they already have the target license
    4. Set license_status accordingly

    This avoids re-provisioning existing employees.
    """
    from app.integrations import m365_graph as graph
    from app.integrations.m365_graph import GraphAPIError

    matched = 0
    for email, emp in employees.items():
        if emp.entra_user_id:
            continue  # Already linked

        try:
            # Search by email in Azure
            existing = await graph.find_existing_user(emp.email, settings.M365_DOMAIN)
            if existing:
                emp.entra_user_id = existing["id"]
                emp.entra_upn = existing.get("userPrincipalName", emp.email)
                emp.entra_account_enabled = existing.get("accountEnabled", True)
                emp.m365_provision_status = M365ProvisionStatus.COMPLETED
                emp.m365_provision_steps = {
                    "create_account": {"status": "SUCCESS", "note": "matched via import"},
                    "set_manager": {"status": "SKIPPED", "note": "import"},
                    "add_groups": {"status": "SKIPPED", "note": "import"},
                    "assign_license": {"status": "SKIPPED", "note": "check via live fetch"},
                    "send_welcome": {"status": "SKIPPED", "note": "existing employee"},
                    "notify_it": {"status": "SKIPPED", "note": "import"},
                }

                # Check license
                if settings.M365_LICENSE_SKU_ID:
                    try:
                        licenses = await graph.get_user_licenses(existing["id"])
                        if any(l["skuId"] == settings.M365_LICENSE_SKU_ID for l in licenses):
                            emp.m365_license_status = M365LicenseStatus.ASSIGNED
                            emp.m365_license_sku = next(
                                (l["skuPartNumber"] for l in licenses
                                 if l["skuId"] == settings.M365_LICENSE_SKU_ID), ""
                            )
                            emp.m365_provision_steps["assign_license"] = {
                                "status": "SUCCESS", "note": "license detected via import"
                            }
                    except GraphAPIError:
                        pass

                matched += 1
                logger.info(f"Import: Matched {emp.email} → Entra {emp.entra_upn}")
            else:
                result["warnings"].append({
                    "email": emp.email,
                    "warning": "No matching Entra account found — will need provisioning",
                })

        except GraphAPIError as e:
            result["warnings"].append({
                "email": emp.email,
                "warning": f"Entra lookup failed: {e.code}",
            })
        except Exception as e:
            logger.error(f"Entra matching failed for {emp.email}: {e}")

    return matched


# ══════════════════════════════════════════════════════════
# DEVICE IMPORT
# ══════════════════════════════════════════════════════════

async def import_devices(
    session: AsyncSession,
    csv_content: str,
    *,
    dry_run: bool = False,
    actor_id: str | None = None,
) -> dict:
    """
    Import devices from CSV with employee assignment linking.

    Features:
    - Validates every field per row
    - Deduplicates by serial_number and asset_tag (skip existing)
    - Links to employees by email OR employee code
    - Creates active assignment records for assigned devices
    - Dry-run mode: validates without inserting

    Assignment columns (use one or both):
    - assigned_to_email: employee email address
    - assigned_to_code: employee code (e.g., EMP-10001)
    """
    headers, rows = _parse_csv(csv_content)

    required = {"name", "category"}
    missing_headers = required - set(headers)
    if missing_headers:
        return {
            "status": "error",
            "reason": f"Missing required CSV columns: {', '.join(sorted(missing_headers))}",
            "required_columns": sorted(required),
            "found_columns": headers,
        }

    result = {
        "status": "dry_run" if dry_run else "completed",
        "total_rows": len(rows),
        "imported": 0,
        "skipped": 0,
        "assigned": 0,
        "errors": [],
        "warnings": [],
    }

    # Load existing devices for dedup
    db_devices = (await session.execute(select(Device))).scalars().all()
    existing_serials = {d.serial_number.lower(): d for d in db_devices if d.serial_number}
    existing_tags = {d.asset_tag.lower(): d for d in db_devices if d.asset_tag}

    # Load employees for assignment
    db_employees = (await session.execute(select(Employee))).scalars().all()
    emp_by_email = {e.email.lower(): e for e in db_employees}
    emp_by_code = {e.employee_code: e for e in db_employees}

    valid_rows = []
    seen_serials = set()
    seen_tags = set()

    # ── Validate ──────────────────────────────────────────
    for row in rows:
        row_num = row["_row_num"]
        errors = []

        name = _clean(row.get("name"))
        category = _clean(row.get("category"))
        serial = _clean(row.get("serial_number"))
        tag = _clean(row.get("asset_tag"))

        if not name:
            errors.append("name is required")
        if not category:
            errors.append("category is required")

        # Dedup by serial
        if serial:
            serial_lower = serial.lower()
            if serial_lower in existing_serials:
                result["skipped"] += 1
                result["warnings"].append({
                    "row": row_num, "serial_number": serial,
                    "warning": "Device with this serial number already exists — skipped",
                })
                continue
            if serial_lower in seen_serials:
                errors.append(f"duplicate serial_number in CSV: {serial}")
            seen_serials.add(serial_lower)

        # Dedup by asset tag
        if tag:
            tag_lower = tag.lower()
            if tag_lower in existing_tags:
                result["skipped"] += 1
                result["warnings"].append({
                    "row": row_num, "asset_tag": tag,
                    "warning": "Device with this asset tag already exists — skipped",
                })
                continue
            if tag_lower in seen_tags:
                errors.append(f"duplicate asset_tag in CSV: {tag}")
            seen_tags.add(tag_lower)

        # Validate condition
        condition_str = _clean(row.get("condition")) or "GOOD"
        try:
            condition = DeviceCondition(condition_str)
        except ValueError:
            valid_conditions = [c.value for c in DeviceCondition]
            errors.append(f"invalid condition '{condition_str}'. Valid: {', '.join(valid_conditions)}")
            condition = DeviceCondition.GOOD

        # Validate status
        status_str = _clean(row.get("status")) or "AVAILABLE"
        try:
            device_status = DeviceStatus(status_str)
        except ValueError:
            valid_statuses = [s.value for s in DeviceStatus]
            errors.append(f"invalid status '{status_str}'. Valid: {', '.join(valid_statuses)}")
            device_status = DeviceStatus.AVAILABLE

        # Resolve employee assignment
        assign_email = _clean(row.get("assigned_to_email"))
        assign_code = _clean(row.get("assigned_to_code"))
        assign_employee = None

        if assign_email:
            assign_employee = emp_by_email.get(assign_email.lower())
            if not assign_employee:
                result["warnings"].append({
                    "row": row_num, "warning": f"Employee '{assign_email}' not found — device will be unassigned",
                })
        elif assign_code:
            assign_employee = emp_by_code.get(assign_code)
            if not assign_employee:
                result["warnings"].append({
                    "row": row_num, "warning": f"Employee code '{assign_code}' not found — device will be unassigned",
                })

        if errors:
            result["errors"].append({"row": row_num, "errors": errors, "name": name})
            continue

        valid_rows.append({
            "row_num": row_num,
            "name": name,
            "category": category,
            "serial_number": serial,
            "asset_tag": tag,
            "manufacturer": _clean(row.get("manufacturer")),
            "model": _clean(row.get("model")),
            "condition": condition,
            "cost": _parse_float(row.get("cost")),
            "purchase_date": _parse_date(row.get("purchase_date")),
            "warranty_expiry": _parse_date(row.get("warranty_expiry")),
            "status": device_status,
            "notes": _clean(row.get("notes")),
            "assign_employee": assign_employee,
        })

    if dry_run:
        result["valid_rows"] = len(valid_rows)
        result["would_import"] = len(valid_rows)
        result["would_assign"] = sum(1 for r in valid_rows if r["assign_employee"])
        return result

    # ── Insert devices ────────────────────────────────────
    now = datetime.now(timezone.utc)

    for row in valid_rows:
        try:
            # If assigned, override status to IN_USE
            status = row["status"]
            if row["assign_employee"]:
                status = DeviceStatus.IN_USE

            device = Device(
                name=row["name"],
                category=row["category"],
                serial_number=row["serial_number"],
                asset_tag=row["asset_tag"],
                manufacturer=row["manufacturer"],
                model=row["model"],
                condition=row["condition"],
                cost=row["cost"],
                purchase_date=row["purchase_date"],
                warranty_expiry=row["warranty_expiry"],
                status=status,
                notes=row["notes"],
            )
            session.add(device)
            await session.flush()

            # Create assignment if employee specified
            if row["assign_employee"]:
                assignment = DeviceAssignment(
                    device_id=device.id,
                    employee_id=row["assign_employee"].id,
                    assigned_date=now,
                    is_active=True,
                    notes=f"Assigned via bulk import",
                )
                session.add(assignment)
                result["assigned"] += 1

            result["imported"] += 1

        except Exception as e:
            result["errors"].append({
                "row": row["row_num"], "name": row["name"],
                "errors": [f"Insert failed: {str(e)}"],
            })
            logger.error(f"Import: device insert failed for {row['name']}: {e}")

    await session.flush()

    await event_bus.emit("import.devices_completed", {
        "imported": result["imported"],
        "assigned": result["assigned"],
        "errors": len(result["errors"]),
    }, actor_id=actor_id)

    logger.info(
        f"Device import complete: {result['imported']} imported, "
        f"{result['assigned']} assigned, {len(result['errors'])} errors"
    )
    return result


# ══════════════════════════════════════════════════════════
# EXPORT (for backup / migration out)
# ══════════════════════════════════════════════════════════

async def export_employees_csv(session: AsyncSession) -> str:
    """Export all employees as CSV for backup or migration."""
    from sqlalchemy.orm import selectinload

    result = await session.execute(
        select(Employee)
        .options(
            selectinload(Employee.department),
            selectinload(Employee.manager),
        )
        .order_by(Employee.employee_code)
    )
    employees = result.scalars().all()

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        "employee_code", *EMPLOYEE_CSV_HEADERS, "entra_user_id",
        "m365_license_status", "m365_provision_status",
    ])
    writer.writeheader()

    for emp in employees:
        writer.writerow({
            "employee_code": emp.employee_code,
            "first_name": emp.first_name,
            "last_name": emp.last_name,
            "email": emp.email,
            "phone": emp.phone or "",
            "job_title": emp.job_title or "",
            "department": emp.department.name if emp.department else "",
            "hire_date": emp.hire_date.isoformat() if emp.hire_date else "",
            "start_date": emp.start_date.isoformat() if emp.start_date else "",
            "status": emp.status.value,
            "manager_email": emp.manager.email if emp.manager else "",
            "address": emp.address or "",
            "city": emp.city or "",
            "state": emp.state or "",
            "zip_code": emp.zip_code or "",
            "country": emp.country or "",
            "emergency_name": emp.emergency_name or "",
            "emergency_phone": emp.emergency_phone or "",
            "entra_upn": emp.entra_upn or "",
            "entra_user_id": emp.entra_user_id or "",
            "m365_license_status": emp.m365_license_status.value if emp.m365_license_status else "",
            "m365_provision_status": emp.m365_provision_status.value if emp.m365_provision_status else "",
        })

    return output.getvalue()


async def export_devices_csv(session: AsyncSession) -> str:
    """Export all devices as CSV for backup or migration."""
    from sqlalchemy.orm import selectinload

    result = await session.execute(
        select(Device)
        .options(selectinload(Device.assignments).selectinload(DeviceAssignment.employee))
        .order_by(Device.created_at)
    )
    devices = result.scalars().all()

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=DEVICE_CSV_HEADERS)
    writer.writeheader()

    for dev in devices:
        active = dev.active_assignment
        writer.writerow({
            "name": dev.name,
            "category": dev.category,
            "serial_number": dev.serial_number or "",
            "asset_tag": dev.asset_tag or "",
            "manufacturer": dev.manufacturer or "",
            "model": dev.model or "",
            "condition": dev.condition.value,
            "cost": str(dev.cost) if dev.cost else "",
            "purchase_date": dev.purchase_date.isoformat() if dev.purchase_date else "",
            "warranty_expiry": dev.warranty_expiry.isoformat() if dev.warranty_expiry else "",
            "status": dev.status.value,
            "notes": dev.notes or "",
            "assigned_to_email": active.employee.email if active and active.employee else "",
            "assigned_to_code": active.employee.employee_code if active and active.employee else "",
        })

    return output.getvalue()
