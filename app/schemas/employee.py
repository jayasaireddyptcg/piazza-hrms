"""Employee schemas — create, update, response, list filters."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class EmployeeCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = None
    date_of_birth: date | None = None
    hire_date: date
    start_date: date | None = None
    job_title: str | None = None

    department_id: UUID | None = None
    manager_id: UUID | None = None

    address: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    country: str | None = None

    emergency_name: str | None = None
    emergency_phone: str | None = None

    # Optional: create a user account alongside
    create_user_account: bool = False
    password: str | None = Field(None, min_length=8, max_length=128)

    @field_validator("manager_id", "department_id", mode="before")
    @classmethod
    def empty_string_to_none(cls, v):
        if v == "":
            return None
        return v


class EmployeeUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    date_of_birth: date | None = None
    hire_date: date | None = None
    start_date: date | None = None
    last_working_day: date | None = None
    job_title: str | None = None
    status: str | None = None

    department_id: UUID | None = None
    manager_id: UUID | None = None

    address: str | None = None
    city: str | None = None
    state: str | None = None
    zip_code: str | None = None
    country: str | None = None

    emergency_name: str | None = None
    emergency_phone: str | None = None

    @field_validator("manager_id", "department_id", mode="before")
    @classmethod
    def empty_string_to_none(cls, v):
        if v == "":
            return None
        return v


class DepartmentBrief(BaseModel):
    id: UUID
    name: str

    model_config = ConfigDict(from_attributes=True)


class ManagerBrief(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    email: str

    model_config = ConfigDict(from_attributes=True)


class EmployeeResponse(BaseModel):
    id: UUID
    employee_code: str
    first_name: str
    last_name: str
    email: str
    phone: str | None
    date_of_birth: date | None
    hire_date: date
    start_date: date | None
    last_working_day: date | None
    job_title: str | None
    status: str

    department: DepartmentBrief | None = None
    manager: ManagerBrief | None = None

    address: str | None
    city: str | None
    state: str | None
    zip_code: str | None
    country: str | None

    emergency_name: str | None
    emergency_phone: str | None

    # M365 / Entra ID
    entra_user_id: str | None = None
    entra_upn: str | None = None
    m365_license_status: str | None = None
    m365_license_sku: str | None = None

    # Timestamps
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EmployeeListFilters(BaseModel):
    status: str | None = None
    department_id: UUID | None = None
    manager_id: UUID | None = None
    search: str | None = None  # searches name and email
    limit: int = Field(25, ge=1, le=100)
    cursor: str | None = None


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None


class DepartmentResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    employee_count: int = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)