"""
Script to update all Pydantic schemas to use UUID type instead of str for ID fields.
"""
import re
from pathlib import Path

schemas_dir = Path("app/schemas")

# Files to update with their UUID import status
schema_files = [
    "task.py",
    "onboarding.py", 
    "offboarding.py",
    "device.py",
    "webhook.py",
    "training.py",
    "dashboard.py",
]

def add_uuid_import(content):
    """Add UUID import if not present."""
    if "from uuid import UUID" in content:
        return content
    
    # Find the imports section and add UUID import
    lines = content.split('\n')
    for i, line in enumerate(lines):
        if line.startswith('from pydantic import'):
            lines.insert(i, 'from uuid import UUID')
            return '\n'.join(lines)
    
    return content

def replace_id_types(content):
    """Replace 'id: str' with 'id: UUID' in schema classes."""
    # Pattern to match id fields that are str type
    patterns = [
        (r'\bid: str\b', 'id: UUID'),
        (r'\bid: str \|', 'id: UUID |'),
        (r'\| str \| None', '| UUID | None'),
        (r'employee_id: str \|', 'employee_id: UUID |'),
        (r'assignee_id: str \|', 'assignee_id: UUID |'),
        (r'module_id: str\b', 'module_id: UUID'),
        (r'endpoint_id: str\b', 'endpoint_id: UUID'),
        (r'template_id: str', 'template_id: UUID'),
        (r'user_id: str \|', 'user_id: UUID |'),
        (r'entity_id: str \|', 'entity_id: UUID |'),
        (r'initiated_by: str \|', 'initiated_by: UUID |'),
    ]
    
    for pattern, replacement in patterns:
        content = re.sub(pattern, replacement, content)
    
    return content

for schema_file in schema_files:
    file_path = schemas_dir / schema_file
    if not file_path.exists():
        print(f"⚠️  {schema_file} not found")
        continue
    
    print(f"Processing {schema_file}...")
    content = file_path.read_text(encoding='utf-8')
    
    # Add UUID import
    content = add_uuid_import(content)
    
    # Replace id types
    content = replace_id_types(content)
    
    # Write back
    file_path.write_text(content, encoding='utf-8')
    print(f"✅ Updated {schema_file}")

print("\n✅ All schemas updated!")
