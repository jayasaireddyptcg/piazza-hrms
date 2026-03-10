"""convert_string_ids_to_uuid

Revision ID: 7e55e3971026
Revises: b68f94cdde8c
Create Date: 2026-03-10 01:29:00.196098
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7e55e3971026'
down_revision: Union[str, None] = 'b68f94cdde8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Step 1: Drop all foreign key constraints
    op.drop_constraint('employees_department_id_fkey', 'employees', type_='foreignkey')
    op.drop_constraint('employees_manager_id_fkey', 'employees', type_='foreignkey')
    op.drop_constraint('onboarding_template_phases_template_id_fkey', 'onboarding_template_phases', type_='foreignkey')
    op.drop_constraint('webhook_deliveries_endpoint_id_fkey', 'webhook_deliveries', type_='foreignkey')
    op.drop_constraint('device_assignments_device_id_fkey', 'device_assignments', type_='foreignkey')
    op.drop_constraint('device_assignments_employee_id_fkey', 'device_assignments', type_='foreignkey')
    op.drop_constraint('email_log_employee_id_fkey', 'email_log', type_='foreignkey')
    op.drop_constraint('m365_audit_log_employee_id_fkey', 'm365_audit_log', type_='foreignkey')
    op.drop_constraint('notifications_employee_id_fkey', 'notifications', type_='foreignkey')
    op.drop_constraint('offboardings_employee_id_fkey', 'offboardings', type_='foreignkey')
    op.drop_constraint('onboarding_task_definitions_template_id_fkey', 'onboarding_task_definitions', type_='foreignkey')
    op.drop_constraint('onboarding_task_definitions_assignee_id_fkey', 'onboarding_task_definitions', type_='foreignkey')
    op.drop_constraint('onboarding_template_items_phase_id_fkey', 'onboarding_template_items', type_='foreignkey')
    op.drop_constraint('onboardings_employee_id_fkey', 'onboardings', type_='foreignkey')
    op.drop_constraint('task_assignment_rules_target_employee_id_fkey', 'task_assignment_rules', type_='foreignkey')
    op.drop_constraint('tasks_employee_id_fkey', 'tasks', type_='foreignkey')
    op.drop_constraint('tasks_assignee_id_fkey', 'tasks', type_='foreignkey')
    op.drop_constraint('training_completions_employee_id_fkey', 'training_completions', type_='foreignkey')
    op.drop_constraint('training_completions_module_id_fkey', 'training_completions', type_='foreignkey')
    op.drop_constraint('users_employee_id_fkey', 'users', type_='foreignkey')
    op.drop_constraint('offboarding_items_offboarding_id_fkey', 'offboarding_items', type_='foreignkey')
    op.drop_constraint('onboarding_phases_onboarding_id_fkey', 'onboarding_phases', type_='foreignkey')
    op.drop_constraint('refresh_tokens_user_id_fkey', 'refresh_tokens', type_='foreignkey')
    op.drop_constraint('onboarding_items_phase_id_fkey', 'onboarding_items', type_='foreignkey')
    
    # Step 2: Convert all ID columns to UUID
    tables_to_convert = [
        ('audit_logs', ['id', 'user_id', 'entity_id']),
        ('departments', ['id']),
        ('devices', ['id']),
        ('email_templates', ['id']),
        ('integrations', ['id']),
        ('onboarding_templates', ['id']),
        ('training_modules', ['id']),
        ('webhook_endpoints', ['id']),
        ('employees', ['id', 'department_id', 'manager_id']),
        ('onboarding_template_phases', ['id', 'template_id']),
        ('webhook_deliveries', ['id', 'endpoint_id']),
        ('device_assignments', ['id', 'device_id', 'employee_id']),
        ('email_log', ['id', 'employee_id']),
        ('m365_audit_log', ['id', 'employee_id']),
        ('notifications', ['id', 'employee_id']),
        ('offboardings', ['id', 'employee_id', 'initiated_by']),
        ('onboarding_task_definitions', ['id', 'template_id', 'assignee_id']),
        ('onboarding_template_items', ['id', 'phase_id']),
        ('onboardings', ['id', 'employee_id']),
        ('task_assignment_rules', ['id', 'target_employee_id']),
        ('tasks', ['id', 'employee_id', 'assignee_id']),
        ('training_completions', ['id', 'module_id', 'employee_id']),
        ('users', ['id', 'employee_id']),
        ('offboarding_items', ['id', 'offboarding_id', 'completed_by']),
        ('onboarding_phases', ['id', 'onboarding_id']),
        ('refresh_tokens', ['id', 'user_id']),
        ('onboarding_items', ['id', 'phase_id', 'completed_by']),
    ]
    
    for table_name, columns in tables_to_convert:
        for column in columns:
            op.execute(f"""
                ALTER TABLE {table_name} 
                ALTER COLUMN {column} TYPE UUID 
                USING CASE 
                    WHEN {column} IS NULL OR {column} = '' THEN NULL 
                    ELSE {column}::uuid 
                END
            """)
    
    # Step 3: Recreate foreign key constraints
    op.create_foreign_key('employees_department_id_fkey', 'employees', 'departments', ['department_id'], ['id'])
    op.create_foreign_key('employees_manager_id_fkey', 'employees', 'employees', ['manager_id'], ['id'])
    op.create_foreign_key('onboarding_template_phases_template_id_fkey', 'onboarding_template_phases', 'onboarding_templates', ['template_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('webhook_deliveries_endpoint_id_fkey', 'webhook_deliveries', 'webhook_endpoints', ['endpoint_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('device_assignments_device_id_fkey', 'device_assignments', 'devices', ['device_id'], ['id'])
    op.create_foreign_key('device_assignments_employee_id_fkey', 'device_assignments', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('email_log_employee_id_fkey', 'email_log', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('m365_audit_log_employee_id_fkey', 'm365_audit_log', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('notifications_employee_id_fkey', 'notifications', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('offboardings_employee_id_fkey', 'offboardings', 'employees', ['employee_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('onboarding_task_definitions_template_id_fkey', 'onboarding_task_definitions', 'onboarding_templates', ['template_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('onboarding_task_definitions_assignee_id_fkey', 'onboarding_task_definitions', 'employees', ['assignee_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('onboarding_template_items_phase_id_fkey', 'onboarding_template_items', 'onboarding_template_phases', ['phase_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('onboardings_employee_id_fkey', 'onboardings', 'employees', ['employee_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('task_assignment_rules_target_employee_id_fkey', 'task_assignment_rules', 'employees', ['target_employee_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('tasks_employee_id_fkey', 'tasks', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('tasks_assignee_id_fkey', 'tasks', 'employees', ['assignee_id'], ['id'])
    op.create_foreign_key('training_completions_employee_id_fkey', 'training_completions', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('training_completions_module_id_fkey', 'training_completions', 'training_modules', ['module_id'], ['id'])
    op.create_foreign_key('users_employee_id_fkey', 'users', 'employees', ['employee_id'], ['id'])
    op.create_foreign_key('offboarding_items_offboarding_id_fkey', 'offboarding_items', 'offboardings', ['offboarding_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('onboarding_phases_onboarding_id_fkey', 'onboarding_phases', 'onboardings', ['onboarding_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('refresh_tokens_user_id_fkey', 'refresh_tokens', 'users', ['user_id'], ['id'], ondelete='CASCADE')
    op.create_foreign_key('onboarding_items_phase_id_fkey', 'onboarding_items', 'onboarding_phases', ['phase_id'], ['id'], ondelete='CASCADE')


def downgrade() -> None:
    # Convert UUID columns back to VARCHAR(36)
    tables_to_convert = [
        ('audit_logs', ['id', 'user_id', 'entity_id']),
        ('departments', ['id']),
        ('devices', ['id']),
        ('email_templates', ['id']),
        ('integrations', ['id']),
        ('onboarding_templates', ['id']),
        ('training_modules', ['id']),
        ('webhook_endpoints', ['id']),
        ('employees', ['id', 'department_id', 'manager_id']),
        ('onboarding_template_phases', ['id', 'template_id']),
        ('webhook_deliveries', ['id', 'endpoint_id']),
        ('device_assignments', ['id', 'device_id', 'employee_id']),
        ('email_log', ['id', 'employee_id']),
        ('m365_audit_log', ['id', 'employee_id']),
        ('notifications', ['id', 'employee_id']),
        ('offboardings', ['id', 'employee_id', 'initiated_by']),
        ('onboarding_task_definitions', ['id', 'template_id', 'assignee_id']),
        ('onboarding_template_items', ['id', 'phase_id']),
        ('onboardings', ['id', 'employee_id']),
        ('task_assignment_rules', ['id', 'target_employee_id']),
        ('tasks', ['id', 'employee_id', 'assignee_id']),
        ('training_completions', ['id', 'module_id', 'employee_id']),
        ('users', ['id', 'employee_id']),
        ('offboarding_items', ['id', 'offboarding_id', 'completed_by']),
        ('onboarding_phases', ['id', 'onboarding_id']),
        ('refresh_tokens', ['id', 'user_id']),
        ('onboarding_items', ['id', 'phase_id', 'completed_by']),
    ]
    
    for table_name, columns in tables_to_convert:
        for column in columns:
            op.execute(f"""
                ALTER TABLE {table_name} 
                ALTER COLUMN {column} TYPE VARCHAR(36) USING {column}::text
            """)
