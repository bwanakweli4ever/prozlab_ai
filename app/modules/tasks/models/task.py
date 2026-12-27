# app/modules/tasks/models/task.py
from sqlalchemy import Column, String, Text, DateTime, Float, Boolean, ForeignKey, Enum, Integer, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
import enum
from zoneinfo import ZoneInfo

# Import base from the same location as your ProzProfile model
from app.modules.proz.models.proz import Base
from app.database.types import PortableUUID


class TaskStatus(enum.Enum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    ACCEPTED = "accepted"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class TaskPriority(enum.Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


# service_category of work an admin set up for a company, as opposed to a request the client sent
ADMIN_CREATED_CATEGORY = "assignment"


class Company(Base):
    """Client companies that Prozlab works for. Only admins can see this list."""
    __tablename__ = "companies"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    name = Column(String(200), nullable=False, unique=True)
    address = Column(String(500), nullable=True)
    contact_name = Column(String(120), nullable=True)
    contact_email = Column(String(255), nullable=True)
    contact_phone = Column(String(40), nullable=True)
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ServiceRequest(Base):
    """Service requests from companies/clients"""
    __tablename__ = "service_requests"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    company_id = Column(PortableUUID, ForeignKey("companies.id"), nullable=True)
    
    # Client Information
    company_name = Column(String(200), nullable=False)
    client_name = Column(String(100), nullable=False)
    client_email = Column(String(255), nullable=False)
    client_phone = Column(String(40), nullable=True)
    
    # Service Details
    service_title = Column(String(200), nullable=False)
    service_description = Column(Text, nullable=False)
    service_category = Column(String(100), nullable=False)
    
    # Requirements
    required_skills = Column(Text, nullable=True)
    estimated_hours = Column(Float, nullable=True)
    budget_min = Column(Float, nullable=True)
    budget_max = Column(Float, nullable=True)
    expected_duration = Column(String(100), nullable=True)
    deadline = Column(DateTime(timezone=True), nullable=True)
    location_preference = Column(String(255), nullable=True)
    remote_work_allowed = Column(Boolean, default=True)
    
    # Status and Priority
    status = Column(
        Enum(TaskStatus, native_enum=False, length=20),
        default=TaskStatus.PENDING,
        nullable=False,
    )
    priority = Column(
        Enum(TaskPriority, native_enum=False, length=20),
        default=TaskPriority.MEDIUM,
        nullable=False,
    )
    
    # Admin notes
    admin_notes = Column(Text, nullable=True)
    special_requirements = Column(Text, nullable=True)
    preferred_start_date = Column(DateTime(timezone=True), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    assignments = relationship("TaskAssignment", back_populates="service_request", cascade="all, delete-orphan")
    messages = relationship("ServiceRequestMessage", back_populates="service_request", cascade="all, delete-orphan")
    proposals = relationship("ServiceRequestProposal", back_populates="service_request", cascade="all, delete-orphan")


class TaskAssignment(Base):
    """Assignment of service requests to professionals"""
    __tablename__ = "task_assignments"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    
    # Foreign Keys
    service_request_id = Column(PortableUUID, ForeignKey("service_requests.id"), nullable=False)
    proz_id = Column(PortableUUID, ForeignKey("proz_profiles.id"), nullable=False)
    assigned_by_user_id = Column(PortableUUID, nullable=True)
    company_id = Column(PortableUUID, ForeignKey("companies.id"), nullable=True)
    
    # Assignment Details
    assignment_notes = Column(Text, nullable=True)
    estimated_hours = Column(Float, nullable=True)
    proposed_rate = Column(Float, nullable=True)

    # What the professional needs to do the job
    brief = Column(Text, nullable=True)
    tools_needed = Column(JSON, nullable=True)  # list of strings
    is_remote = Column(Boolean, nullable=True)
    site_address = Column(String(500), nullable=True)
    contact_name = Column(String(120), nullable=True)
    contact_phone = Column(String(40), nullable=True)
    contact_email = Column(String(255), nullable=True)
    # Clock time at the job, read together with time_zone. Not UTC.
    starts_at = Column(DateTime, nullable=True)
    ends_at = Column(DateTime, nullable=True)
    time_zone = Column(String(64), nullable=True)

    # Whether the professional was told: see the outcomes in slack_service. Empty while sending.
    email_status = Column(String(20), nullable=True)
    slack_status = Column(String(20), nullable=True)
    
    # Status
    status = Column(
        Enum(TaskStatus, native_enum=False, length=20),
        default=TaskStatus.ASSIGNED,
        nullable=False,
    )
    
    # Response from Professional
    proz_response = Column(Text, nullable=True)
    proz_response_at = Column(DateTime(timezone=True), nullable=True)
    
    # Timestamps
    assigned_at = Column(DateTime(timezone=True), server_default=func.now())
    due_date = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    service_request = relationship("ServiceRequest", back_populates="assignments")
    professional = relationship("ProzProfile", back_populates="task_assignments")
    company = relationship("Company")

    @property
    def schedule_text(self):
        """Start and end in words, such as "Monday, January 4, 2027, 9:00 AM to 5:00 PM CST"."""
        if not self.starts_at:
            return None
        day, clock = "%A, %B %-d, %Y", "%-I:%M %p"
        text = f"{self.starts_at:{day}, {clock}}"
        last = self.starts_at
        if self.ends_at:
            last = self.ends_at
            same_day = self.ends_at.date() == self.starts_at.date()
            text += f" to {self.ends_at:{clock}}" if same_day else f" to {self.ends_at:{day}, {clock}}"
        zone = last.replace(tzinfo=ZoneInfo(self.time_zone)).tzname() if self.time_zone else ""
        return f"{text} {zone}".strip()


class TaskNotification(Base):
    """Notifications for task assignments and updates"""
    __tablename__ = "task_notifications"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    
    # Target
    proz_id = Column(PortableUUID, ForeignKey("proz_profiles.id"), nullable=False)
    task_assignment_id = Column(PortableUUID, ForeignKey("task_assignments.id"), nullable=True)
    
    # Notification Content
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    notification_type = Column(String(50), nullable=False)
    
    # Status
    is_read = Column(Boolean, default=False)
    is_email_sent = Column(Boolean, default=False)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    read_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    professional = relationship("ProzProfile")
    task_assignment = relationship("TaskAssignment")


class ServiceRequestMessage(Base):
    """Admin/client conversation on a service request."""
    __tablename__ = "service_request_messages"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    service_request_id = Column(PortableUUID, ForeignKey("service_requests.id"), nullable=False, index=True)
    author_type = Column(String(20), nullable=False, default="admin")
    author_name = Column(String(120), nullable=False)
    author_email = Column(String(255), nullable=True)
    message_type = Column(String(30), nullable=False, default="question")
    subject = Column(String(255), nullable=True)
    body = Column(Text, nullable=False)
    requested_budget_min = Column(Float, nullable=True)
    requested_budget_max = Column(Float, nullable=True)
    requested_days = Column(Integer, nullable=True)
    email_sent = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    service_request = relationship("ServiceRequest", back_populates="messages")


class ServiceRequestProposal(Base):
    """Proforma / proposal sent from admin to customer."""
    __tablename__ = "service_request_proposals"

    id = Column(PortableUUID, primary_key=True, default=uuid.uuid4)
    service_request_id = Column(PortableUUID, ForeignKey("service_requests.id"), nullable=False, index=True)
    created_by_user_id = Column(PortableUUID, nullable=True)
    proposal_type = Column(String(20), nullable=False, default="dynamic")
    title = Column(String(255), nullable=False)
    introduction = Column(Text, nullable=True)
    line_items = Column(JSON, nullable=True)
    subtotal = Column(Float, nullable=True, default=0)
    tax_rate = Column(Float, nullable=True, default=0)
    tax_amount = Column(Float, nullable=True, default=0)
    total = Column(Float, nullable=True, default=0)
    estimated_days = Column(Integer, nullable=True)
    budget_amount = Column(Float, nullable=True)
    currency = Column(String(10), nullable=False, default="USD")
    status = Column(String(20), nullable=False, default="draft")
    public_token = Column(String(64), nullable=False, unique=True, index=True)
    document_url = Column(String(500), nullable=True)
    notes = Column(Text, nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    valid_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    service_request = relationship("ServiceRequest", back_populates="proposals")
