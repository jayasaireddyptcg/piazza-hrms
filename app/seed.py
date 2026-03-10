"""
AssetCore HRMS — Seed Data
Run with: python -m app.seed
Creates realistic demo data for development and testing.
"""
import asyncio
import logging
from datetime import date, datetime, timezone

from sqlalchemy import select

from app.config import get_settings
from app.core.auth import hash_password
from app.database import async_session_factory, engine
from app.models import (
    Base,
    Department,
    Device,
    DeviceCondition,
    DeviceStatus,
    Employee,
    EmployeeStatus,
    Notification,
    OnboardingTemplate,
    OnboardingTemplateItem,
    OnboardingTemplatePhase,
    Task,
    TaskCategory,
    TaskContext,
    TaskPriority,
    TaskStatus,
    TrainingModule,
    User,
    UserRole,
    WebhookEndpoint,
    TaskAssignmentRule,
    AssignmentStrategy,
    OnboardingTaskDefinition,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("seed")
settings = get_settings()


async def seed():
    """Create all tables and insert seed data."""
    # Create tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Tables created")

    async with async_session_factory() as session:
        # Check if already seeded
        existing = await session.execute(select(User).limit(1))
        if existing.scalar_one_or_none():
            logger.info("Database already seeded, skipping")
            return

        # ── Departments ──────────────────────────────────
        departments = {}
        for name, desc in [
            ("Engineering", "Software development and infrastructure"),
            ("Human Resources", "People operations and talent management"),
            ("IT Operations", "IT infrastructure and support"),
            ("Product", "Product management and design"),
            ("Sales", "Revenue and business development"),
            ("Marketing", "Brand, content, and demand generation"),
            ("Finance", "Accounting, FP&A, and treasury"),
            ("Legal", "Legal affairs and compliance"),
        ]:
            dept = Department(name=name, description=desc)
            session.add(dept)
            departments[name] = dept

        await session.flush()
        logger.info(f"Created {len(departments)} departments")

        # ── Employees ────────────────────────────────────
        employees_data = [
            ("Sarah", "Chen", "sarah.chen@assetcore.io", "CTO", "Engineering", EmployeeStatus.ACTIVE, "EMP-10001"),
            ("James", "Wilson", "james.wilson@assetcore.io", "VP Engineering", "Engineering", EmployeeStatus.ACTIVE, "EMP-10002"),
            ("Priya", "Patel", "priya.patel@assetcore.io", "HR Director", "Human Resources", EmployeeStatus.ACTIVE, "EMP-10003"),
            ("Marcus", "Johnson", "marcus.johnson@assetcore.io", "IT Manager", "IT Operations", EmployeeStatus.ACTIVE, "EMP-10004"),
            ("Elena", "Rodriguez", "elena.rodriguez@assetcore.io", "Product Manager", "Product", EmployeeStatus.ACTIVE, "EMP-10005"),
            ("David", "Kim", "david.kim@assetcore.io", "Senior Engineer", "Engineering", EmployeeStatus.ACTIVE, "EMP-10006"),
            ("Aisha", "Mohammed", "aisha.mohammed@assetcore.io", "Recruiter", "Human Resources", EmployeeStatus.ACTIVE, "EMP-10007"),
            ("Tom", "O'Brien", "tom.obrien@assetcore.io", "DevOps Lead", "IT Operations", EmployeeStatus.ACTIVE, "EMP-10008"),
            ("Lisa", "Wang", "lisa.wang@assetcore.io", "UX Designer", "Product", EmployeeStatus.ACTIVE, "EMP-10009"),
            ("Ryan", "Cooper", "ryan.cooper@assetcore.io", "Account Executive", "Sales", EmployeeStatus.ACTIVE, "EMP-10010"),
            ("Nina", "Kowalski", "nina.kowalski@assetcore.io", "Junior Engineer", "Engineering", EmployeeStatus.ONBOARDING, "EMP-10011"),
            ("Carlos", "Mendez", "carlos.mendez@assetcore.io", "Marketing Mgr", "Marketing", EmployeeStatus.ACTIVE, "EMP-10012"),
            ("Sophie", "Taylor", "sophie.taylor@assetcore.io", "Finance Analyst", "Finance", EmployeeStatus.ACTIVE, "EMP-10013"),
            ("Alex", "Novak", "alex.novak@assetcore.io", "Sales Rep", "Sales", EmployeeStatus.PRE_BOARDING, "EMP-10014"),
            ("Jordan", "Lee", "jordan.lee@assetcore.io", "Content Writer", "Marketing", EmployeeStatus.OFFBOARDING, "EMP-10015"),
        ]

        employees = {}
        for first, last, email, title, dept_name, status, code in employees_data:
            emp = Employee(
                employee_code=code,
                first_name=first,
                last_name=last,
                email=email,
                job_title=title,
                department_id=departments[dept_name].id,
                status=status,
                hire_date=date(2024, 1, 15),
                start_date=date(2024, 2, 1),
            )
            session.add(emp)
            employees[code] = emp

        await session.flush()

        # Set manager relationships
        employees["EMP-10002"].manager_id = employees["EMP-10001"].id  # James → Sarah
        employees["EMP-10006"].manager_id = employees["EMP-10002"].id  # David → James
        employees["EMP-10008"].manager_id = employees["EMP-10004"].id  # Tom → Marcus
        employees["EMP-10011"].manager_id = employees["EMP-10002"].id  # Nina → James
        await session.flush()
        logger.info(f"Created {len(employees)} employees")

        # ── Users ────────────────────────────────────────
        users_data = [
            ("admin@assetcore.io", "Admin User", UserRole.ADMIN, "EMP-10001"),
            ("hr@assetcore.io", "Priya Patel", UserRole.HR, "EMP-10003"),
            ("it@assetcore.io", "Marcus Johnson", UserRole.IT, "EMP-10004"),
            ("manager@assetcore.io", "James Wilson", UserRole.MANAGER, "EMP-10002"),
            ("employee@assetcore.io", "David Kim", UserRole.EMPLOYEE, "EMP-10006"),
        ]

        for email, name, role, emp_code in users_data:
            user = User(
                email=email,
                name=name,
                password_hash=hash_password("Password123!"),
                role=role,
                employee_id=employees[emp_code].id,
            )
            session.add(user)

        await session.flush()
        logger.info(f"Created {len(users_data)} users (password: Password123!)")

        # ── Onboarding Template ──────────────────────────
        template = OnboardingTemplate(
            name="Standard Employee Onboarding",
            description="Default onboarding checklist for all new hires",
            is_default=True,
        )
        session.add(template)
        await session.flush()

        phases_data = [
            (1, "Pre-Arrival", "📋", "#3b82f6", [
                "Send welcome email with start date details",
                "Mail welcome kit and company swag",
                "Add to company Slack workspace",
                "Create calendar invites for first-week meetings",
                "Assign onboarding buddy",
            ]),
            (2, "IT Setup", "💻", "#8b5cf6", [
                "Create corporate email account",
                "Provision Microsoft 365 / Google Workspace license",
                "Set up VPN and remote access",
                "Ship laptop with pre-configured image",
                "Create accounts in engineering tools (GitHub, Jira, etc.)",
                "Enroll device in MDM / Intune",
            ]),
            (3, "HR & Compliance", "📑", "#10b981", [
                "Complete I-9 verification",
                "Sign employee handbook acknowledgment",
                "Enroll in benefits (health, dental, vision, 401k)",
                "Set up direct deposit",
                "Complete security awareness training",
                "Sign NDA and IP agreement",
            ]),
            (4, "Team Integration", "🤝", "#f59e0b", [
                "Meet with direct manager for role overview",
                "Attend team standup and sprint planning",
                "Review team documentation and runbooks",
                "Shadow a team member on a current project",
                "Complete first assigned task or story",
            ]),
        ]

        for num, title, icon, color, items in phases_data:
            phase = OnboardingTemplatePhase(
                template_id=template.id,
                phase_num=num,
                title=title,
                icon=icon,
                color=color,
                sort_order=num,
            )
            session.add(phase)
            await session.flush()

            for label in items:
                item = OnboardingTemplateItem(
                    phase_id=phase.id, label=label, category=title,
                )
                session.add(item)

        logger.info("Created onboarding template with 4 phases")

        # ── Assignment Rules (global) ────────────────────
        assignment_rules = [
            TaskAssignmentRule(
                name="ACCESS → IT", description="Access provisioning tasks go to IT team",
                priority=10, task_category="ACCESS", task_context="ONBOARDING",
                strategy=AssignmentStrategy.ROLE, target_role="IT",
                due_date_offset_days=-2,  # 2 days before start
            ),
            TaskAssignmentRule(
                name="LICENSE → IT", description="License tasks go to IT team",
                priority=10, task_category="LICENSE", task_context="ONBOARDING",
                strategy=AssignmentStrategy.ROLE, target_role="IT",
                due_date_offset_days=-2,
            ),
            TaskAssignmentRule(
                name="EQUIPMENT → IT", description="Equipment provisioning goes to IT team",
                priority=10, task_category="EQUIPMENT", task_context="ONBOARDING",
                strategy=AssignmentStrategy.ROLE, target_role="IT",
                due_date_offset_days=-5,  # 5 days before start (shipping)
            ),
            TaskAssignmentRule(
                name="TRAINING → Manager", description="Training tasks go to employee's manager",
                priority=5, task_category="TRAINING", task_context="ONBOARDING",
                strategy=AssignmentStrategy.MANAGER,
                due_date_offset_days=7,  # 7 days after start
            ),
            TaskAssignmentRule(
                name="Offboarding ACCESS → IT",
                description="Access revocation during offboarding goes to IT",
                priority=10, task_category="ACCESS", task_context="OFFBOARDING",
                strategy=AssignmentStrategy.ROLE, target_role="IT",
                due_date_offset_days=0,
            ),
        ]
        for rule in assignment_rules:
            session.add(rule)
        await session.flush()
        logger.info(f"Created {len(assignment_rules)} assignment rules")

        # ── Template Task Definitions ────────────────────
        template_tasks = [
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=1,
                title="Create Azure AD / Entra ID account",
                description="Create the employee's Entra ID account in Azure AD.",
                category="ACCESS", priority="HIGH",
                assign_to_role="IT", due_date_offset_days=-3,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=2,
                title="Assign Microsoft 365 license",
                description="Assign the appropriate M365 license (E3/E5/Business Premium).",
                category="LICENSE", priority="HIGH",
                assign_to_role="IT", due_date_offset_days=-2,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=3,
                title="Provision laptop and ship to employee",
                description="Set up laptop with standard image, install required software, ship to employee address.",
                category="EQUIPMENT", priority="CRITICAL",
                assign_to_role="IT", due_date_offset_days=-5,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=4,
                title="Create shipping label and track delivery",
                description="Generate FedEx/UPS label, add tracking to delivery log.",
                category="EQUIPMENT", priority="HIGH",
                assign_to_role="IT", due_date_offset_days=-5,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=5,
                title="Set up VPN and remote access",
                description="Configure VPN profile, add to remote access group.",
                category="ACCESS", priority="MEDIUM",
                assign_to_role="IT", due_date_offset_days=-1,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=6,
                title="Enroll in benefits portal",
                description="Send benefits enrollment link, verify completion within 30 days.",
                category="CUSTOM", priority="MEDIUM",
                assign_to_role="HR", due_date_offset_days=5,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=7,
                title="Schedule 1:1 with manager",
                description="Coordinate first-week check-in meeting between new hire and their manager.",
                category="CUSTOM", priority="MEDIUM",
                assign_to_manager=True, due_date_offset_days=1,
            ),
            OnboardingTaskDefinition(
                template_id=template.id, sort_order=8,
                title="Set up payroll and direct deposit",
                description="Verify banking details, configure first pay cycle.",
                category="CUSTOM", priority="HIGH",
                assign_to_role="HR", due_date_offset_days=0,
            ),
        ]
        for td in template_tasks:
            session.add(td)
        await session.flush()
        logger.info(f"Created {len(template_tasks)} template task definitions")

        # ── Devices ──────────────────────────────────────
        devices_data = [
            ("MacBook Pro 16-inch M3", "Laptop", "SN-MBP-001", "AST-L001", "Apple", "MacBook Pro 16", DeviceCondition.NEW, 3499.00, DeviceStatus.IN_USE),
            ("MacBook Pro 14-inch M3", "Laptop", "SN-MBP-002", "AST-L002", "Apple", "MacBook Pro 14", DeviceCondition.GOOD, 2499.00, DeviceStatus.AVAILABLE),
            ("ThinkPad X1 Carbon Gen 11", "Laptop", "SN-TP-001", "AST-L003", "Lenovo", "X1 Carbon", DeviceCondition.GOOD, 1899.00, DeviceStatus.IN_USE),
            ("Dell U2723QE 27-inch", "Monitor", "SN-MON-001", "AST-M001", "Dell", "U2723QE", DeviceCondition.NEW, 579.00, DeviceStatus.AVAILABLE),
            ("Dell U2723QE 27-inch", "Monitor", "SN-MON-002", "AST-M002", "Dell", "U2723QE", DeviceCondition.NEW, 579.00, DeviceStatus.IN_USE),
            ("Magic Keyboard", "Peripheral", "SN-KB-001", "AST-P001", "Apple", "Magic Keyboard", DeviceCondition.GOOD, 199.00, DeviceStatus.AVAILABLE),
            ("MX Master 3S", "Peripheral", "SN-MS-001", "AST-P002", "Logitech", "MX Master 3S", DeviceCondition.NEW, 99.00, DeviceStatus.IN_USE),
            ("iPhone 15 Pro", "Phone", "SN-PH-001", "AST-PH001", "Apple", "iPhone 15 Pro", DeviceCondition.NEW, 999.00, DeviceStatus.IN_USE),
            ("ThinkPad X1 Carbon Gen 10", "Laptop", "SN-TP-002", "AST-L004", "Lenovo", "X1 Carbon", DeviceCondition.FAIR, 1499.00, DeviceStatus.UNDER_REPAIR),
            ("MacBook Air M2", "Laptop", "SN-MBA-001", "AST-L005", "Apple", "MacBook Air", DeviceCondition.POOR, 1199.00, DeviceStatus.RETIRED),
        ]

        for name, cat, sn, tag, mfg, model, cond, cost, status in devices_data:
            device = Device(
                name=name, category=cat, serial_number=sn, asset_tag=tag,
                manufacturer=mfg, model=model, condition=cond, cost=cost,
                status=status, purchase_date=date(2024, 3, 1),
            )
            session.add(device)

        logger.info(f"Created {len(devices_data)} devices")

        # ── Tasks ────────────────────────────────────────
        tasks_data = [
            ("Review Q1 security audit findings", TaskCategory.ACCESS, TaskPriority.HIGH, TaskStatus.IN_PROGRESS, TaskContext.AD_HOC),
            ("Update VPN certificates", TaskCategory.ACCESS, TaskPriority.CRITICAL, TaskStatus.PENDING, TaskContext.AD_HOC),
            ("Order 5 new MacBook Pros", TaskCategory.EQUIPMENT, TaskPriority.MEDIUM, TaskStatus.PENDING, TaskContext.AD_HOC),
            ("Migrate legacy LDAP to Entra ID", TaskCategory.ACCESS, TaskPriority.HIGH, TaskStatus.IN_PROGRESS, TaskContext.AD_HOC),
            ("Renew Microsoft 365 E5 licenses", TaskCategory.LICENSE, TaskPriority.HIGH, TaskStatus.BLOCKED, TaskContext.AD_HOC),
            ("Complete SOC 2 compliance training", TaskCategory.TRAINING, TaskPriority.MEDIUM, TaskStatus.DONE, TaskContext.AD_HOC),
            ("Set up Azure AD for Nina Kowalski", TaskCategory.ACCESS, TaskPriority.HIGH, TaskStatus.PENDING, TaskContext.ONBOARDING),
            ("Assign M365 license for Nina Kowalski", TaskCategory.LICENSE, TaskPriority.HIGH, TaskStatus.PENDING, TaskContext.ONBOARDING),
            ("Ship laptop to Nina Kowalski", TaskCategory.EQUIPMENT, TaskPriority.CRITICAL, TaskStatus.IN_PROGRESS, TaskContext.ONBOARDING),
            ("Revoke Jordan Lee's access", TaskCategory.ACCESS, TaskPriority.CRITICAL, TaskStatus.PENDING, TaskContext.OFFBOARDING),
            ("Collect Jordan Lee's laptop", TaskCategory.EQUIPMENT, TaskPriority.HIGH, TaskStatus.PENDING, TaskContext.OFFBOARDING),
        ]

        for title, cat, pri, status, ctx in tasks_data:
            task = Task(
                title=title, category=cat, priority=pri, status=status, context=ctx,
                employee_id=employees["EMP-10004"].id,  # Assign to IT manager
            )
            if status == TaskStatus.DONE:
                task.completed_at = datetime.now(timezone.utc)
            if status == TaskStatus.BLOCKED:
                task.blocked_reason = "Waiting on finance approval for budget"
            session.add(task)

        logger.info(f"Created {len(tasks_data)} tasks")

        # ── Training Modules ─────────────────────────────
        training_data = [
            ("Security Awareness Training", "Annual cybersecurity fundamentals", "video", 45, True),
            ("Data Privacy & GDPR", "Data handling and privacy regulations", "document", 30, True),
            ("Code of Conduct", "Company ethics and conduct guidelines", "document", 20, True),
            ("Incident Response Procedures", "How to report and handle security incidents", "quiz", 25, False),
            ("Remote Work Best Practices", "Guidelines for effective remote work", "video", 15, False),
            ("Leadership Fundamentals", "Core management and leadership skills", "video", 60, False),
            ("Unconscious Bias Training", "Diversity, equity, and inclusion", "video", 40, True),
        ]

        for title, desc, type_, duration, required in training_data:
            module = TrainingModule(
                title=title, description=desc, type=type_,
                duration=duration, is_required=required,
            )
            session.add(module)

        logger.info(f"Created {len(training_data)} training modules")

        # ── Sample Webhook Endpoint ──────────────────────
        webhook = WebhookEndpoint(
            name="Slack Notifications",
            url="https://hooks.slack.com/services/EXAMPLE/WEBHOOK/URL",
            secret="example-signing-secret-change-me",
            description="Send employee lifecycle events to Slack #hr-notifications channel",
            event_patterns="employee.*,onboarding.*,offboarding.*",
            is_active=False,  # Disabled by default for demo
        )
        session.add(webhook)
        logger.info("Created sample webhook endpoint")

        # ── Sample Notifications ─────────────────────────
        for emp_code in ["EMP-10006", "EMP-10011"]:
            notif = Notification(
                employee_id=employees[emp_code].id,
                title="Welcome to AssetCore!",
                message="Your account has been set up. Check your onboarding tasks to get started.",
                type="success",
            )
            session.add(notif)

        # ── Email Templates ──────────────────────────────
        from app.models.email import EmailTemplate

        email_templates = [
            EmailTemplate(
                name="onboarding_welcome",
                subject_template="Welcome to {{company_name}} — Your Account is Ready",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#4f46e5">Welcome, {{employee.first_name}}! 🎉</h2>
<p>Your Microsoft 365 account has been created and is ready to use.</p>
<table style="border-collapse:collapse;margin:16px 0">
<tr><td style="padding:8px;font-weight:bold;color:#666">Email:</td><td style="padding:8px">{{employee.upn}}</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">Temporary Password:</td><td style="padding:8px;font-family:monospace;background:#f3f4f6;border-radius:4px">{{temp_password}}</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">Login URL:</td><td style="padding:8px"><a href="{{login_url}}">{{login_url}}</a></td></tr>
</table>
<p><strong>Important:</strong> You will be asked to change your password on first login.</p>
<p>If you need help, contact IT at your organization.</p>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}} IT Team</p>
</div>""",
                default_to="{{employee.email}}",
                default_cc="",
                event_trigger="onboarding.started",
                is_active=True,
                description="Sent to new employees when their M365 account is provisioned",
            ),
            EmailTemplate(
                name="license_failure",
                subject_template="⚠️ License Not Assigned — {{employee.full_name}}",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#dc2626">License Assignment Failed</h2>
<p>A Microsoft 365 Business Premium license could not be assigned to <strong>{{employee.full_name}}</strong> during onboarding.</p>
<table style="border-collapse:collapse;margin:16px 0;width:100%">
<tr><td style="padding:8px;font-weight:bold;color:#666">Employee:</td><td style="padding:8px">{{employee.full_name}} ({{employee.email}})</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">UPN:</td><td style="padding:8px">{{employee.upn}}</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">License:</td><td style="padding:8px">{{license.sku_name}}</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">Available:</td><td style="padding:8px;color:#dc2626;font-weight:bold">{{license.available}} / {{license.total}}</td></tr>
</table>
<p><strong>Action Required:</strong> Please purchase additional licenses or free up existing ones, then manually assign a license to this user.</p>
<p>A follow-up task has been automatically created in AssetCore.</p>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}} Automated Alert</p>
</div>""",
                default_to="{{hr_email}}",
                default_cc="{{it_email}}",
                event_trigger="m365.license_failed",
                is_active=True,
                description="Sent to HR and IT when a license cannot be assigned during onboarding",
            ),
            EmailTemplate(
                name="task_assigned",
                subject_template="New Task: {{task.title}}",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#4f46e5">You have a new task</h2>
<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:16px;margin:16px 0">
<h3 style="margin:0 0 8px">{{task.title}}</h3>
<p style="color:#64748b;margin:0 0 12px">{{task.description}}</p>
<table style="border-collapse:collapse">
<tr><td style="padding:4px 12px 4px 0;font-weight:bold;color:#666">Priority:</td><td style="padding:4px">{{task.priority}}</td></tr>
<tr><td style="padding:4px 12px 4px 0;font-weight:bold;color:#666">Due Date:</td><td style="padding:4px">{{task.due_date}}</td></tr>
</table>
</div>
<p>Log in to AssetCore to view and update this task.</p>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}}</p>
</div>""",
                default_to="{{assignee.email}}",
                default_cc="",
                event_trigger="task.created",
                is_active=True,
                description="Sent to the assignee when a task is created or assigned to them",
            ),
            EmailTemplate(
                name="offboarding_notice",
                subject_template="Offboarding Initiated — {{employee.full_name}}",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#f59e0b">Offboarding In Progress</h2>
<p>Offboarding has been initiated for <strong>{{employee.full_name}}</strong> ({{employee.upn}}).</p>
<h3 style="color:#374151">Automated Actions Taken:</h3>
<ul>
<li>Azure AD account disabled</li>
<li>All active sessions revoked</li>
<li>M365 licenses removed</li>
<li>Removed from all security groups</li>
</ul>
<p>Please ensure all manual offboarding steps are completed in AssetCore.</p>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}} Automated Alert</p>
</div>""",
                default_to="{{it_email}}",
                default_cc="{{hr_email}}",
                event_trigger="offboarding.started",
                is_active=True,
                description="Sent to IT and HR when offboarding deprovisioning runs",
            ),
            EmailTemplate(
                name="account_created",
                subject_template="M365 Account Provisioned — {{employee.full_name}}",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#10b981">Account Provisioned</h2>
<p>A new M365 account has been created for <strong>{{employee.full_name}}</strong>.</p>
<table style="border-collapse:collapse;margin:16px 0">
<tr><td style="padding:8px;font-weight:bold;color:#666">UPN:</td><td style="padding:8px">{{employee.upn}}</td></tr>
<tr><td style="padding:8px;font-weight:bold;color:#666">License:</td><td style="padding:8px">{{license_status}}</td></tr>
</table>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}} Automated Alert</p>
</div>""",
                default_to="{{it_email}}",
                default_cc="",
                event_trigger="m365.account_created",
                is_active=True,
                description="Sent to IT when a new M365 account is provisioned",
            ),
            EmailTemplate(
                name="onboarding_complete",
                subject_template="Onboarding Complete — {{employee.full_name}}",
                body_template="""<div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
<h2 style="color:#10b981">Onboarding Complete! ✅</h2>
<p><strong>{{employee.full_name}}</strong> has completed all onboarding steps and is now fully active.</p>
<p>All IT, HR, and compliance items have been checked off.</p>
<p style="color:#9ca3af;font-size:12px;margin-top:24px">— {{company_name}}</p>
</div>""",
                default_to="{{hr_email}}",
                default_cc="",
                event_trigger="onboarding.completed",
                is_active=True,
                description="Sent when all onboarding items are completed",
            ),
        ]

        for tmpl in email_templates:
            session.add(tmpl)
        logger.info(f"Created {len(email_templates)} email templates")

        await session.commit()
        logger.info("✅ Seed data complete!")
        logger.info("")
        logger.info("Login credentials:")
        logger.info("  Admin:    admin@assetcore.io / Password123!")
        logger.info("  HR:       hr@assetcore.io / Password123!")
        logger.info("  IT:       it@assetcore.io / Password123!")
        logger.info("  Manager:  manager@assetcore.io / Password123!")
        logger.info("  Employee: employee@assetcore.io / Password123!")


if __name__ == "__main__":
    asyncio.run(seed())
