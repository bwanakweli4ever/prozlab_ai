# app/modules/tasks/schemas/task.py
from pydantic import BaseModel, Field, EmailStr, field_validator, model_validator
from typing import Optional, List
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones
import uuid
from enum import Enum


def _blank_to_none(value):
    """Forms send empty fields as empty text."""
    return (value.strip() or None) if isinstance(value, str) else value


def _to_string(value):
    return str(value) if isinstance(value, uuid.UUID) else value


class TaskStatusEnum(str, Enum):
    PENDING = "PENDING"
    ASSIGNED = "ASSIGNED"
    ACCEPTED = "ACCEPTED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class TaskPriorityEnum(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    URGENT = "URGENT"


class ServiceRequestCreate(BaseModel):
    """Schema for creating a service request"""
    company_name: Optional[str] = Field(None, min_length=2, max_length=200)
    client_name: Optional[str] = Field(None, min_length=2, max_length=100)
    client_email: Optional[EmailStr] = None
    client_phone: Optional[str] = None
    service_title: Optional[str] = Field(None, min_length=3, max_length=200)
    service_description: str = Field(..., min_length=10)
    service_category: Optional[str] = Field(None, description="Service category/specialty")
    required_skills: Optional[str] = None
    budget_min: Optional[float] = Field(None, ge=0)
    budget_max: Optional[float] = Field(None, ge=0)
    expected_duration: Optional[str] = None
    deadline: Optional[datetime] = None
    location_preference: Optional[str] = None
    remote_work_allowed: bool = True
    priority: TaskPriorityEnum = TaskPriorityEnum.MEDIUM

    @model_validator(mode="after")
    def require_contact_method(self):
        if not self.client_email and not self.client_phone:
            raise ValueError("Provide an email or phone number")
        return self


class ServiceRequestResponse(BaseModel):
    """Service request response"""
    id: str
    company_name: str
    client_name: str
    client_email: str
    client_phone: Optional[str]
    service_title: str
    service_description: str
    service_category: str
    required_skills: Optional[str]
    budget_min: Optional[float]
    budget_max: Optional[float]
    expected_duration: Optional[str]
    deadline: Optional[datetime]
    location_preference: Optional[str]
    remote_work_allowed: bool
    status: str
    priority: str
    admin_notes: Optional[str]
    created_at: datetime
    updated_at: Optional[datetime]
    assignments_count: int = 0
    
    @field_validator('id', mode='before')
    @classmethod
    def convert_uuid_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('status', mode='before')
    @classmethod
    def convert_status_to_string(cls, v):
        if hasattr(v, 'value'):
            return v.value
        return str(v)
    
    @field_validator('priority', mode='before')
    @classmethod
    def convert_priority_to_string(cls, v):
        if hasattr(v, 'value'):
            return v.value
        return str(v)
    
    model_config = {"from_attributes": True}


class CompanyCreate(BaseModel):
    """A client company, as typed by an admin"""
    name: str = Field(..., min_length=1, max_length=200)
    address: Optional[str] = Field(None, max_length=500)
    contact_name: Optional[str] = Field(None, max_length=120)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(None, max_length=40)
    notes: Optional[str] = Field(None, max_length=5000)
    is_active: bool = True

    _clean = field_validator('*', mode='before')(_blank_to_none)


class CompanyResponse(BaseModel):
    """A client company with how many times professionals were assigned to it"""
    id: str
    name: str
    address: Optional[str]
    contact_name: Optional[str]
    contact_email: Optional[str]
    contact_phone: Optional[str]
    notes: Optional[str]
    is_active: bool
    assignments_count: int = 0

    _id = field_validator('id', mode='before')(_to_string)

    model_config = {"from_attributes": True}


class AssignmentDetails(BaseModel):
    """What the professional needs to know to do the job"""
    brief: Optional[str] = Field(None, max_length=5000)
    tools_needed: Optional[List[str]] = Field(None, max_length=50)
    is_remote: Optional[bool] = None
    site_address: Optional[str] = Field(None, max_length=500)
    contact_name: Optional[str] = Field(None, max_length=120)
    contact_phone: Optional[str] = Field(None, max_length=40)
    contact_email: Optional[str] = Field(None, max_length=255)
    # Clock time at the job, not UTC. time_zone says where.
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    time_zone: Optional[str] = Field(None, max_length=64)


class TaskAssignmentCreate(AssignmentDetails):
    """Schema for assigning work to a professional.

    Either for a request a client sent (service_request_id), or straight for a company
    (with service_title and brief), which creates the request. The company is one you already have
    (company_id) or a new one (new_company_name), saved with the address and contact given here.
    """
    service_request_id: Optional[uuid.UUID] = None
    company_id: Optional[uuid.UUID] = None
    new_company_name: Optional[str] = Field(None, max_length=200)
    service_title: Optional[str] = Field(None, max_length=200)
    proz_id: uuid.UUID
    assignment_notes: Optional[str] = Field(None, max_length=5000)
    estimated_hours: Optional[float] = Field(None, ge=0)
    proposed_rate: Optional[float] = Field(None, ge=0)
    due_date: Optional[datetime] = None
    contact_email: Optional[EmailStr] = None

    _clean = field_validator('*', mode='before')(_blank_to_none)

    @field_validator('tools_needed')
    @classmethod
    def tidy_tools(cls, v):
        tools = list(dict.fromkeys(" ".join(tool.split()) for tool in v or []))
        if any(len(tool) > 200 for tool in tools):
            raise ValueError("Each tool must be 200 characters or fewer")
        return [tool for tool in tools if tool] or None

    @field_validator('starts_at', 'ends_at')
    @classmethod
    def clock_time_only(cls, v):
        if v is not None and v.tzinfo is not None:
            raise ValueError("Send the local time at the job without an offset, and time_zone separately")
        return v

    @field_validator('time_zone')
    @classmethod
    def known_time_zone(cls, v):
        if v is not None and v not in available_timezones():
            raise ValueError("Unknown time zone")
        return v

    @model_validator(mode='after')
    def check_details(self):
        has_company = self.company_id or self.new_company_name
        if not self.service_request_id and not (has_company and self.service_title and self.brief):
            raise ValueError("Choose a company and add a title and a brief")
        if self.is_remote is False and not self.site_address:
            raise ValueError("Add the address for on-site work")
        if self.ends_at and not self.starts_at:
            raise ValueError("Add a start time")
        if self.starts_at:
            if not self.time_zone:
                raise ValueError("Add the time zone")
            if self.starts_at.date() < datetime.now(ZoneInfo(self.time_zone)).date():
                raise ValueError("The start date has already passed")
            if self.ends_at and self.ends_at <= self.starts_at:
                raise ValueError("The end must be after the start")
        return self


class TaskAssignmentResponse(AssignmentDetails):
    """Task assignment response"""
    id: str
    service_request_id: str
    proz_id: str
    assigned_by_user_id: Optional[str]
    assignment_notes: Optional[str]
    estimated_hours: Optional[float]
    proposed_rate: Optional[float]
    status: str
    proz_response: Optional[str]
    proz_response_at: Optional[datetime]
    assigned_at: datetime
    due_date: Optional[datetime]
    completed_at: Optional[datetime]
    
    # Nested objects
    service_request: ServiceRequestResponse
    professional_name: Optional[str] = None
    professional_email: Optional[str] = None

    company_id: Optional[str] = None
    schedule_text: Optional[str] = None
    email_status: Optional[str] = None
    slack_status: Optional[str] = None

    _company_id = field_validator('company_id', mode='before')(_to_string)
    
    @field_validator('id', mode='before')
    @classmethod
    def convert_id_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('service_request_id', mode='before')
    @classmethod
    def convert_service_request_id_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('proz_id', mode='before')
    @classmethod
    def convert_proz_id_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('assigned_by_user_id', mode='before')
    @classmethod
    def convert_assigned_by_user_id_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('status', mode='before')
    @classmethod
    def convert_status_to_string(cls, v):
        if hasattr(v, 'value'):
            return v.value
        return str(v)
    
    model_config = {"from_attributes": True}


class ProfessionalTaskResponse(AssignmentDetails):
    """Task response for professional dashboard"""
    assignment_id: str
    service_title: str
    company_name: str
    client_name: str
    service_description: str
    service_category: str
    budget_range: Optional[str]
    estimated_hours: Optional[float]
    proposed_rate: Optional[float]
    status: str
    priority: str
    assignment_notes: Optional[str]
    assigned_at: datetime
    due_date: Optional[datetime]
    deadline: Optional[datetime]
    is_remote: bool
    schedule_text: Optional[str] = None
    
    @field_validator('assignment_id', mode='before')
    @classmethod
    def convert_uuid_to_string(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v
    
    @field_validator('status', mode='before')
    @classmethod
    def convert_status_to_string(cls, v):
        if hasattr(v, 'value'):
            return v.value
        return str(v)
    
    @field_validator('priority', mode='before')
    @classmethod
    def convert_priority_to_string(cls, v):
        if hasattr(v, 'value'):
            return v.value
        return str(v)
    
    model_config = {"from_attributes": True}


class TaskResponseUpdate(BaseModel):
    """Professional's response to task assignment"""
    response_action: str = Field(..., description="accept, reject, request_info")
    response_message: Optional[str] = None
    proposed_changes: Optional[dict] = None


class NotificationResponse(BaseModel):
    """Notification response"""
    id: uuid.UUID
    title: str
    message: str
    notification_type: str
    is_read: bool
    created_at: datetime
    task_assignment_id: Optional[uuid.UUID]
    
    model_config = {"from_attributes": True}


class DashboardStatsResponse(BaseModel):
    """Professional dashboard statistics"""
    total_assignments: int
    pending_assignments: int
    active_assignments: int
    completed_assignments: int
    unread_notifications: int
    this_week_earnings: float
    this_month_earnings: float
    average_rating: float


class AdminTaskStatsResponse(BaseModel):
    """Admin task management statistics"""
    total_requests: int
    pending_requests: int
    assigned_requests: int
    completed_requests: int
    urgent_requests: int
    unassigned_requests: int
    active_professionals: int
    requests_this_week: int
    # Likely bot submissions, left out of every count above
    suspected_spam: int = 0


class BulkAssignmentRequest(BaseModel):
    """Bulk task assignment"""
    service_request_ids: List[uuid.UUID]
    assignment_criteria: dict = Field(..., description="Criteria for auto-assignment")
    notify_professionals: bool = True


class TaskSearchFilters(BaseModel):
    """Search filters for tasks"""
    status: Optional[TaskStatusEnum] = None
    priority: Optional[TaskPriorityEnum] = None
    service_category: Optional[str] = None
    date_range_start: Optional[datetime] = None
    date_range_end: Optional[datetime] = None
    budget_min: Optional[float] = None
    budget_max: Optional[float] = None
    location: Optional[str] = None
    remote_only: Optional[bool] = None