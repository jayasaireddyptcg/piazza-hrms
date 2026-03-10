"""
Script to update all SQLAlchemy models to use UUID type for foreign keys.
"""
import re
from pathlib import Path

models_dir = Path("app/models")

# Models that need UUID updates
model_files = [
    "task.py",
    "onboarding.py",
    "offboarding.py",
    "device.py",
    "webhook.py",
    "training.py",
    "notification.py",
    "m365_audit.py",
    "email.py",
    "assignment_rule.py",
]

def add_uuid_import(content):
    """Add UUID import if not present."""
    if "from sqlalchemy.dialects.postgresql import UUID" in content:
        return content
    
    if "import uuid" not in content:
        # Add after initial imports
        lines = content.split('\n')
        for i, line in enumerate(lines):
            if line.startswith('import enum') or line.startswith('from datetime'):
                lines.insert(i + 1, 'import uuid')
                break
        content = '\n'.join(lines)
    
    # Add PostgreSQL UUID import
    lines = content.split('\n')
    for i, line in enumerate(lines):
        if line.startswith('from sqlalchemy import'):
            # Check if next line is also from sqlalchemy
            if i + 1 < len(lines) and lines[i + 1].startswith('from sqlalchemy'):
                lines.insert(i + 1, 'from sqlalchemy.dialects.postgresql import UUID')
            else:
                lines.insert(i + 1, 'from sqlalchemy.dialects.postgresql import UUID')
            break
    
    return '\n'.join(lines)

def replace_foreign_key_types(content):
    """Replace String(36) foreign keys with UUID(as_uuid=True)."""
    
    # Pattern: Mapped[str] = mapped_column(String(36), ForeignKey(...))
    # Replace with: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey(...))
    
    # For non-nullable foreign keys
    content = re.sub(
        r'Mapped\[str\] = mapped_column\(\s*String\(36\),\s*ForeignKey',
        'Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey',
        content
    )
    
    # For nullable foreign keys
    content = re.sub(
        r'Mapped\[str \| None\] = mapped_column\(\s*String\(36\),\s*ForeignKey',
        'Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey',
        content
    )
    
    return content

for model_file in model_files:
    file_path = models_dir / model_file
    if not file_path.exists():
        print(f"⚠️  {model_file} not found")
        continue
    
    print(f"Processing {model_file}...")
    content = file_path.read_text(encoding='utf-8')
    
    # Add UUID import
    content = add_uuid_import(content)
    
    # Replace foreign key types
    content = replace_foreign_key_types(content)
    
    # Write back
    file_path.write_text(content, encoding='utf-8')
    print(f"✅ Updated {model_file}")

print("\n✅ All models updated!")
