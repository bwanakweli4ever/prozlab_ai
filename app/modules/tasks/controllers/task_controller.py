# app/modules/tasks/controllers/task_controller.py
from typing import Any, List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status, Query, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_, desc
from datetime import datetime, timedelta
import math
import uuid

from app.database.session import get_db
from app.modules.auth.services.auth_service import auth_service, get_current_user, get_current_superuser
from app.modules.auth.models.user import User
from app.modules.proz.models.proz import ProzProfile, Specialty, ProzSpecialty
from app.modules.tasks.models.task import (
    ADMIN_CREATED_CATEGORY, Company, ServiceRequest, TaskAssignment, TaskNotification, TaskStatus, TaskPriority
)
from app.modules.tasks.services.assignment_notifier import notify_professional
from app.modules.tasks.services.task_request_service import TaskRequestService, placeholder_client_email
from app.services.notification_service import NotificationService
from app.services.ai_profile_service import AIProfileService
from app.modules.tasks.schemas.task import (
    AssignmentDetails,
    CompanyCreate,
    CompanyResponse,
    ServiceRequestCreate,
    ServiceRequestResponse,
    TaskAssignmentCreate,
    TaskAssignmentResponse,
    ProfessionalTaskResponse,
    TaskResponseUpdate,
    NotificationResponse,
    DashboardStatsResponse,
    AdminTaskStatsResponse,
    TaskSearchFilters
)
from app.modules.tasks.services.spam_guard import guard_public_request, is_spam_request

router = APIRouter()
# auth_service = AuthService()  # Using global instance


# ==================== PUBLIC ENDPOINTS ====================

@router.post("/service-requests", response_model=ServiceRequestResponse)
async def create_service_request(
    request: ServiceRequestCreate,
    http_request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
) -> Any:
    """
    Create a new service request from a company/client.
    """
    guard_public_request(request, http_request)
    task_request_service = TaskRequestService()
    from app.modules.tasks.schemas.task_request import BusinessTaskRequestCreate

    payload = task_request_service._normalize_request_payload(
        BusinessTaskRequestCreate(**request.model_dump())
    )
    service_request = ServiceRequest(**payload)
    db.add(service_request)
    db.commit()
    db.refresh(service_request)
    
    # Add assignments count
    service_request.assignments_count = 0
    
    # Email notifications (admin + primary ops mailbox)
    try:
        # admin (first superuser)
        admin_user = db.query(User).filter(User.is_superuser == True).first()
        if admin_user:
            background_tasks.add_task(
                NotificationService().send_service_request_notification,
                admin_user.email,
                f"{admin_user.first_name} {admin_user.last_name}",
                service_request.company_name,
                service_request.client_name,
                service_request.client_email,
                service_request.service_title,
                service_request.service_description,
                getattr(service_request.priority, 'value', str(service_request.priority)),
                service_request.created_at.isoformat() if hasattr(service_request.created_at, 'isoformat') else str(service_request.created_at)
            )
        # primary ops
        background_tasks.add_task(
            NotificationService().send_service_request_notification,
            "alex@mista.io",
            "Alex",
            service_request.company_name,
            service_request.client_name,
            service_request.client_email,
            service_request.service_title,
            service_request.service_description,
            getattr(service_request.priority, 'value', str(service_request.priority)),
            service_request.created_at.isoformat() if hasattr(service_request.created_at, 'isoformat') else str(service_request.created_at)
        )
    except Exception:
        # Do not fail the request because of email issues
        pass
    
    return ServiceRequestResponse.model_validate(service_request)


@router.get("/service-requests/{request_id}", response_model=ServiceRequestResponse)
async def get_service_request(
    request_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Get service request details. Admins only: they include the client's contact details.
    """
    service_request = db.query(ServiceRequest).filter(
        ServiceRequest.id == request_id
    ).first()
    
    if not service_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service request not found"
        )
    
    # Count assignments
    assignments_count = db.query(TaskAssignment).filter(
        TaskAssignment.service_request_id == request_id
    ).count()
    
    service_request.assignments_count = assignments_count
    
    return ServiceRequestResponse.model_validate(service_request)


# ==================== ADMIN ENDPOINTS ====================

@router.get("/admin/service-requests", response_model=dict)
async def get_service_requests_admin(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Get service requests for admin management.
    """
    query_obj = db.query(ServiceRequest)
    
    # Apply filters
    if status:
        query_obj = query_obj.filter(ServiceRequest.status == status)
    if priority:
        query_obj = query_obj.filter(ServiceRequest.priority == priority)
    if category:
        query_obj = query_obj.filter(ServiceRequest.service_category.ilike(f"%{category}%"))
    
    # Sort newest requests first
    query_obj = query_obj.order_by(ServiceRequest.created_at.desc())
    
    # Pagination
    total_count = query_obj.count()
    offset = (page - 1) * page_size
    requests = query_obj.offset(offset).limit(page_size).all()
    
    # Add assignments count for each request
    requests_with_counts = []
    for request in requests:
        assignments_count = db.query(TaskAssignment).filter(
            TaskAssignment.service_request_id == request.id
        ).count()
        
        request.assignments_count = assignments_count
        requests_with_counts.append(ServiceRequestResponse.model_validate(request))
    
    return {
        "requests": requests_with_counts,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total_count / page_size)
    }


@router.get("/admin/companies", response_model=List[CompanyResponse])
def list_companies(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Every client company, by name, with how many assignments each has had.
    """
    counts = dict(
        db.query(TaskAssignment.company_id, func.count(TaskAssignment.id)).group_by(TaskAssignment.company_id).all()
    )
    companies = []
    for company in db.query(Company).order_by(func.lower(Company.name)).all():
        item = CompanyResponse.model_validate(company)
        item.assignments_count = counts.get(company.id, 0)
        companies.append(item)
    return companies


def _refuse_used_name(db: Session, name: str, company: Optional[Company] = None) -> None:
    same_name = db.query(Company).filter(func.lower(Company.name) == name.lower()).first()
    if same_name and same_name is not company:
        archived = "" if same_name.is_active else ". It is archived, so restore it first"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"You already have a company called {same_name.name}{archived}"
        )


def _save_company(db: Session, company: Company, details: CompanyCreate) -> CompanyResponse:
    _refuse_used_name(db, details.name, company)
    for field, value in details.model_dump().items():
        setattr(company, field, value)
    db.add(company)
    db.commit()
    db.refresh(company)
    return CompanyResponse.model_validate(company)


@router.post("/admin/companies", response_model=CompanyResponse, status_code=status.HTTP_201_CREATED)
def create_company(
    details: CompanyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Add a client company.
    """
    return _save_company(db, Company(), details)


@router.put("/admin/companies/{company_id}", response_model=CompanyResponse)
def update_company(
    company_id: uuid.UUID,
    details: CompanyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Change a client company. Send is_active=false to archive it: past assignments keep their company.
    """
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return _save_company(db, company, details)


@router.post("/admin/assign-task", response_model=TaskAssignmentResponse)
def assign_task_to_professional(
    assignment: TaskAssignmentCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Assign a professional to a client's request, or straight to a company with a title and a brief.
    The professional is told by email and Slack.
    """
    # Verify professional exists and is verified
    professional = db.query(ProzProfile).filter(
        and_(
            ProzProfile.id == assignment.proz_id,
            ProzProfile.verification_status == "verified"
        )
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional not found or not verified"
        )

    company = None
    if assignment.company_id:
        company = db.query(Company).filter(Company.id == assignment.company_id).first()
        if not company:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
        if not company.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This company is archived")
    elif assignment.new_company_name:
        _refuse_used_name(db, assignment.new_company_name)
        company = Company(
            name=assignment.new_company_name,
            address=assignment.site_address,
            contact_name=assignment.contact_name,
            contact_phone=assignment.contact_phone,
            contact_email=assignment.contact_email,
        )

    if assignment.service_request_id:
        service_request = db.query(ServiceRequest).filter(
            ServiceRequest.id == assignment.service_request_id
        ).first()
        if not service_request:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Service request not found"
            )
        # Check if already assigned to this professional
        if db.query(TaskAssignment).filter(
            and_(
                TaskAssignment.service_request_id == service_request.id,
                TaskAssignment.proz_id == professional.id
            )
        ).first():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Task already assigned to this professional"
            )
        if company:
            db.add(company)
            db.flush()
            service_request.company_id = company.id
    else:
        db.add(company)
        db.flush()
        service_request = ServiceRequest(
            company_id=company.id,
            company_name=company.name,
            client_name=(company.contact_name or company.name)[:100],
            client_email=company.contact_email or placeholder_client_email(company.contact_phone),
            client_phone=company.contact_phone,
            service_title=assignment.service_title,
            service_description=assignment.brief,
            service_category=ADMIN_CREATED_CATEGORY,
            location_preference=(assignment.site_address or "")[:255] or None,
            remote_work_allowed=assignment.is_remote is not False,
            priority=TaskPriority.MEDIUM,
        )
        db.add(service_request)
    
    # Update service request status
    service_request.status = TaskStatus.ASSIGNED
    service_request.updated_at = datetime.utcnow()
    db.flush()
    
    # Create assignment
    task_assignment = TaskAssignment(
        service_request_id=service_request.id,
        assigned_by_user_id=current_user.id,
        status=TaskStatus.ASSIGNED,
        company_id=company.id if company else None,
        **assignment.model_dump(exclude={"service_request_id", "service_title", "company_id", "new_company_name"}),
    )
    db.add(task_assignment)
    db.flush()
    
    # Create notification for professional
    db.add(TaskNotification(
        proz_id=professional.id,
        task_assignment_id=task_assignment.id,
        title=f"New assignment: {service_request.service_title}"[:200],
        message=f"Prozlab has assigned you to work for {service_request.company_name}. "
                f"Please accept or decline within 24 hours.",
        notification_type="task_assigned"
    ))
    db.commit()
    db.refresh(task_assignment)
    
    # Email and Slack, after the response is sent
    background_tasks.add_task(notify_professional, str(task_assignment.id))
    
    return _assignment_response(task_assignment)


def _assignment_response(assignment: TaskAssignment) -> TaskAssignmentResponse:
    response_data = TaskAssignmentResponse.model_validate(assignment)
    response_data.professional_name = f"{assignment.professional.first_name} {assignment.professional.last_name}"
    response_data.professional_email = assignment.professional.email
    return response_data


@router.post("/admin/assignments/{assignment_id}/notify", response_model=TaskAssignmentResponse)
def send_assignment_again(
    assignment_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    channel: Literal["email", "slack"] = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Send the assignment to the professional again, by email or Slack.
    """
    assignment = db.query(TaskAssignment).filter(TaskAssignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    setattr(assignment, f"{channel}_status", None)
    db.commit()
    db.refresh(assignment)
    background_tasks.add_task(notify_professional, str(assignment.id), [channel])
    return _assignment_response(assignment)


@router.get("/admin/assignments", response_model=dict)
async def get_task_assignments_admin(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None),
    proz_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Get all task assignments for admin overview.
    """
    query_obj = db.query(TaskAssignment).join(ServiceRequest).join(ProzProfile)
    
    if status:
        query_obj = query_obj.filter(TaskAssignment.status == status)
    if proz_id:
        query_obj = query_obj.filter(TaskAssignment.proz_id == proz_id)
    
    query_obj = query_obj.order_by(desc(TaskAssignment.assigned_at))
    
    total_count = query_obj.count()
    offset = (page - 1) * page_size
    assignments = query_obj.offset(offset).limit(page_size).all()
    
    # Build response with full details
    assignments_response = []
    for assignment in assignments:
        assignments_response.append(_assignment_response(assignment))
    
    return {
        "assignments": assignments_response,
        "total_count": total_count,
        "page": page,
        "page_size": page_size,
        "total_pages": math.ceil(total_count / page_size)
    }


@router.get("/admin/stats", response_model=AdminTaskStatsResponse)
async def get_admin_task_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Get task management statistics for admin dashboard.
    """
    rows = db.query(
        ServiceRequest.id,
        ServiceRequest.status,
        ServiceRequest.priority,
        ServiceRequest.created_at,
        ServiceRequest.client_name,
        ServiceRequest.service_description,
    ).all()
    requests = [r for r in rows if not is_spam_request(r.service_description, r.client_name)]
    active = [TaskStatus.ASSIGNED, TaskStatus.ACCEPTED, TaskStatus.IN_PROGRESS]
    assigned_ids = {row[0] for row in db.query(TaskAssignment.service_request_id).distinct()}

    total_requests = len(requests)
    pending_requests = sum(r.status == TaskStatus.PENDING for r in requests)
    assigned_requests = sum(r.status in active for r in requests)
    completed_requests = sum(r.status == TaskStatus.COMPLETED for r in requests)
    urgent_requests = sum(r.priority == TaskPriority.URGENT for r in requests)
    unassigned_requests = sum(r.status == TaskStatus.PENDING and r.id not in assigned_ids for r in requests)

    # Active professionals (have assignments in last 30 days)
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    active_professionals = db.query(ProzProfile).join(TaskAssignment).filter(
        TaskAssignment.assigned_at >= thirty_days_ago
    ).distinct().count()
    
    # Requests this week
    week_ago = datetime.utcnow() - timedelta(days=7)
    requests_this_week = sum(
        r.created_at is not None and r.created_at.replace(tzinfo=None) >= week_ago for r in requests
    )
    
    return AdminTaskStatsResponse(
        total_requests=total_requests,
        pending_requests=pending_requests,
        assigned_requests=assigned_requests,
        completed_requests=completed_requests,
        urgent_requests=urgent_requests,
        unassigned_requests=unassigned_requests,
        active_professionals=active_professionals,
        requests_this_week=requests_this_week,
        suspected_spam=len(rows) - len(requests)
    )


# ==================== PROFESSIONAL ENDPOINTS ====================

@router.get("/professional/tasks", response_model=List[ProfessionalTaskResponse])
async def get_professional_tasks(
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Get tasks assigned to the current professional.
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Get assignments
    query_obj = db.query(TaskAssignment).join(ServiceRequest).filter(
        TaskAssignment.proz_id == professional.id
    )
    
    if status:
        query_obj = query_obj.filter(TaskAssignment.status == status)
    
    assignments = query_obj.order_by(desc(TaskAssignment.assigned_at)).all()
    
    # Build response
    tasks = []
    for assignment in assignments:
        request = assignment.service_request
        budget_range = None
        if request.budget_min and request.budget_max:
            budget_range = f"${request.budget_min:,.0f} - ${request.budget_max:,.0f}"
        elif request.budget_min:
            budget_range = f"${request.budget_min:,.0f}+"
        
        task = ProfessionalTaskResponse(
            assignment_id=assignment.id,
            service_title=request.service_title,
            company_name=request.company_name,
            client_name=request.client_name,
            service_description=request.service_description,
            service_category=request.service_category,
            budget_range=budget_range,
            estimated_hours=assignment.estimated_hours,
            proposed_rate=assignment.proposed_rate,
            status=assignment.status,
            priority=request.priority,
            assignment_notes=assignment.assignment_notes,
            assigned_at=assignment.assigned_at,
            due_date=assignment.due_date,
            deadline=request.deadline,
            is_remote=request.remote_work_allowed if assignment.is_remote is None else assignment.is_remote,
            schedule_text=assignment.schedule_text,
            **{name: getattr(assignment, name) for name in AssignmentDetails.model_fields if name != "is_remote"},
        )
        tasks.append(task)
    
    return tasks


@router.post("/professional/tasks/{assignment_id}/respond", response_model=dict)
async def respond_to_task_assignment(
    assignment_id: str,
    response: TaskResponseUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Professional responds to task assignment (accept/reject/request info).
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Get assignment
    assignment = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.id == assignment_id,
            TaskAssignment.proz_id == professional.id
        )
    ).first()
    
    if not assignment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found"
        )
    
    # Update assignment based on response
    if response.response_action == "accept":
        assignment.status = TaskStatus.ACCEPTED
        message = f"Task accepted by {professional.first_name} {professional.last_name}"
    elif response.response_action == "reject":
        assignment.status = TaskStatus.REJECTED
        message = f"Task rejected by {professional.first_name} {professional.last_name}"
    else:
        message = f"Info requested by {professional.first_name} {professional.last_name}"
    
    assignment.proz_response = response.response_message
    assignment.proz_response_at = datetime.utcnow()
    
    # Update service request status if needed
    if response.response_action == "accept":
        assignment.service_request.status = TaskStatus.ACCEPTED
    elif response.response_action == "reject":
        # Back to waiting for a pro, unless someone else still has it
        someone_else = db.query(TaskAssignment).filter(
            TaskAssignment.service_request_id == assignment.service_request_id,
            TaskAssignment.id != assignment.id,
            TaskAssignment.status.notin_([TaskStatus.REJECTED, TaskStatus.CANCELLED])
        ).first()
        if not someone_else:
            assignment.service_request.status = TaskStatus.PENDING
    
    db.commit()
    
    # Send email notification to admin about the response
    # Get admin user (assuming first superuser for now)
    admin_user = db.query(User).filter(User.is_superuser == True).first()
    if admin_user:
        if response.response_action == "accept":
            # Send task accepted notification
            background_tasks.add_task(
                send_task_accepted_notification,
                admin_user.email,
                f"{admin_user.first_name} {admin_user.last_name}",
                f"{professional.first_name} {professional.last_name}",
                assignment.service_request.service_title,
                assignment.service_request.company_name,
                assignment.service_request.client_name,
                datetime.utcnow().isoformat()
            )
        elif response.response_action == "reject":
            # Send task rejected notification
            background_tasks.add_task(
                send_task_rejected_notification,
                admin_user.email,
                f"{admin_user.first_name} {admin_user.last_name}",
                f"{professional.first_name} {professional.last_name}",
                assignment.service_request.service_title,
                assignment.service_request.company_name,
                assignment.service_request.client_name,
                response.response_message
            )
    
    return {
        "success": True,
        "message": message,
        "assignment_status": assignment.status,
        "response_recorded": True
    }


@router.get("/professional/notifications", response_model=List[NotificationResponse])
async def get_professional_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(20, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Get notifications for the current professional.
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Get notifications
    query_obj = db.query(TaskNotification).filter(
        TaskNotification.proz_id == professional.id
    )
    
    if unread_only:
        query_obj = query_obj.filter(TaskNotification.is_read == False)
    
    notifications = query_obj.order_by(
        desc(TaskNotification.created_at)
    ).limit(limit).all()
    
    return [NotificationResponse.model_validate(n) for n in notifications]


@router.post("/professional/notifications/{notification_id}/mark-read", response_model=dict)
async def mark_notification_read(
    notification_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Mark a notification as read.
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Get notification
    notification = db.query(TaskNotification).filter(
        and_(
            TaskNotification.id == notification_id,
            TaskNotification.proz_id == professional.id
        )
    ).first()
    
    if not notification:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found"
        )
    
    # Mark as read
    notification.is_read = True
    notification.read_at = datetime.utcnow()
    db.commit()
    
    return {
        "success": True,
        "message": "Notification marked as read",
        "notification_id": notification_id
    }


@router.get("/professional/dashboard-stats", response_model=DashboardStatsResponse)
async def get_professional_dashboard_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Get dashboard statistics for the current professional.
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Calculate stats
    total_assignments = db.query(TaskAssignment).filter(
        TaskAssignment.proz_id == professional.id
    ).count()
    
    pending_assignments = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.proz_id == professional.id,
            TaskAssignment.status == TaskStatus.ASSIGNED
        )
    ).count()
    
    active_assignments = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.proz_id == professional.id,
            TaskAssignment.status.in_([TaskStatus.ACCEPTED, TaskStatus.IN_PROGRESS])
        )
    ).count()
    
    completed_assignments = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.proz_id == professional.id,
            TaskAssignment.status == TaskStatus.COMPLETED
        )
    ).count()
    
    unread_notifications = db.query(TaskNotification).filter(
        and_(
            TaskNotification.proz_id == professional.id,
            TaskNotification.is_read == False
        )
    ).count()
    
    # Calculate earnings (simplified - would need payment tracking)
    week_ago = datetime.utcnow() - timedelta(days=7)
    month_ago = datetime.utcnow() - timedelta(days=30)
    
    # This week earnings (based on completed tasks - simplified calculation)
    this_week_completed = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.proz_id == professional.id,
            TaskAssignment.status == TaskStatus.COMPLETED,
            TaskAssignment.completed_at >= week_ago
        )
    ).all()
    
    this_week_earnings = sum([
        (assignment.estimated_hours or 0) * (assignment.proposed_rate or 0)
        for assignment in this_week_completed
    ])
    
    # This month earnings
    this_month_completed = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.proz_id == professional.id,
            TaskAssignment.status == TaskStatus.COMPLETED,
            TaskAssignment.completed_at >= month_ago
        )
    ).all()
    
    this_month_earnings = sum([
        (assignment.estimated_hours or 0) * (assignment.proposed_rate or 0)
        for assignment in this_month_completed
    ])
    
    return DashboardStatsResponse(
        total_assignments=total_assignments,
        pending_assignments=pending_assignments,
        active_assignments=active_assignments,
        completed_assignments=completed_assignments,
        unread_notifications=unread_notifications,
        this_week_earnings=this_week_earnings,
        this_month_earnings=this_month_earnings,
        average_rating=professional.rating or 0.0
    )


@router.post("/professional/tasks/{assignment_id}/update-status", response_model=dict)
async def update_task_status(
    assignment_id: str,
    new_status: str = Query(..., description="New status: in_progress, completed"),
    notes: Optional[str] = Query(None, description="Update notes"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Any:
    """
    Update task status (mark as in progress, completed, etc.).
    """
    # Get professional profile
    professional = db.query(ProzProfile).filter(
        ProzProfile.email == current_user.email
    ).first()
    
    if not professional:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Professional profile not found"
        )
    
    # Get assignment
    assignment = db.query(TaskAssignment).filter(
        and_(
            TaskAssignment.id == assignment_id,
            TaskAssignment.proz_id == professional.id
        )
    ).first()
    
    if not assignment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found"
        )
    
    # Validate status transition
    valid_statuses = ["in_progress", "completed"]
    if new_status not in valid_statuses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status. Must be one of: {valid_statuses}"
        )
    
    # Update status
    old_status = assignment.status
    assignment.status = TaskStatus(new_status)
    
    if new_status == "completed":
        assignment.completed_at = datetime.utcnow()
        assignment.service_request.status = TaskStatus.COMPLETED
    elif new_status == "in_progress":
        assignment.service_request.status = TaskStatus.IN_PROGRESS
    
    # Add notes to proz_response if provided
    if notes:
        existing_response = assignment.proz_response or ""
        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M")
        assignment.proz_response = f"{existing_response}\n[{timestamp}] Status update: {notes}".strip()
    
    db.commit()
    
    return {
        "success": True,
        "message": f"Task status updated from {old_status} to {new_status}",
        "assignment_id": assignment_id,
        "new_status": new_status
    }


# ==================== HELPER FUNCTIONS ====================

def send_task_accepted_notification(
    admin_email: str,
    admin_name: str,
    professional_name: str,
    service_title: str,
    company_name: str,
    client_name: str,
    accepted_at: str
):
    """
    Send email notification to admin about task acceptance.
    This is a background task.
    """
    try:
        notification_service = NotificationService()
        result = notification_service.send_task_accepted_notification(
            admin_email=admin_email,
            admin_name=admin_name,
            professional_name=professional_name,
            service_title=service_title,
            company_name=company_name,
            client_name=client_name,
            accepted_at=accepted_at
        )
        
        if result["success"]:
            print(f"✅ Task accepted email sent to {admin_email}")
        else:
            print(f"❌ Failed to send task accepted email to {admin_email}: {result.get('message', 'Unknown error')}")
            
    except Exception as e:
        print(f"❌ Error sending task accepted email to {admin_email}: {str(e)}")


def send_task_rejected_notification(
    admin_email: str,
    admin_name: str,
    professional_name: str,
    service_title: str,
    company_name: str,
    client_name: str,
    rejection_reason: str = None
):
    """
    Send email notification to admin about task rejection.
    This is a background task.
    """
    try:
        notification_service = NotificationService()
        result = notification_service.send_task_rejected_notification(
            admin_email=admin_email,
            admin_name=admin_name,
            professional_name=professional_name,
            service_title=service_title,
            company_name=company_name,
            client_name=client_name,
            rejection_reason=rejection_reason
        )
        
        if result["success"]:
            print(f"✅ Task rejected email sent to {admin_email}")
        else:
            print(f"❌ Failed to send task rejected email to {admin_email}: {result.get('message', 'Unknown error')}")
            
    except Exception as e:
        print(f"❌ Error sending task rejected email to {admin_email}: {str(e)}")


@router.get("/auto-suggest-professionals", response_model=List[dict])
async def auto_suggest_professionals(
    service_request_id: str,
    limit: int = Query(5, le=10),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """
    Auto-suggest professionals for a service request based on skills, location, etc.
    """
    # Normalize and validate service_request_id to avoid UUID parse errors from stray whitespace
    sr_id = (service_request_id or "").strip()

    # Get service request
    service_request = db.query(ServiceRequest).filter(
        ServiceRequest.id == sr_id
    ).first()
    
    if not service_request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service request not found"
        )
    
    # Find matching professionals
    query_obj = db.query(ProzProfile).filter(
        ProzProfile.verification_status == "verified"
    )
    
    # Match by specialty/category
    if service_request.service_category:
        query_obj = query_obj.join(ProzSpecialty).join(Specialty).filter(
            Specialty.name.ilike(f"%{service_request.service_category}%")
        )
    
    # Match by location (if not remote)
    if not service_request.remote_work_allowed and service_request.location_preference:
        query_obj = query_obj.filter(
            ProzProfile.location.ilike(f"%{service_request.location_preference}%")
        )
    
    # Match by hourly rate (if budget specified)
    if service_request.budget_max:
        # Assuming budget is total project, estimate hourly based on expected duration
        estimated_hours = 40  # Default estimate, could be smarter
        max_hourly = service_request.budget_max / estimated_hours
        query_obj = query_obj.filter(
            or_(
                ProzProfile.hourly_rate <= max_hourly,
                ProzProfile.hourly_rate.is_(None)
            )
        )
    
    # Order by rating and exclude already assigned
    assigned_proz_ids = db.query(TaskAssignment.proz_id).filter(
        TaskAssignment.service_request_id == sr_id
    ).subquery()
    
    professionals = query_obj.filter(
        ~ProzProfile.id.in_(assigned_proz_ids)
    ).order_by(
        desc(ProzProfile.rating),
        desc(ProzProfile.years_experience)
    ).limit(limit).all()
    
    # Build suggestions with match reasons
    suggestions = []
    for professional in professionals:
        # Get specialties
        specialties = db.query(Specialty.name).join(ProzSpecialty).filter(
            ProzSpecialty.proz_id == professional.id
        ).all()
        
        match_reasons = []
        if any(service_request.service_category.lower() in s.name.lower() for s in specialties):
            match_reasons.append("Matching specialty")
        if professional.location and service_request.location_preference:
            if service_request.location_preference.lower() in professional.location.lower():
                match_reasons.append("Local professional")
        if professional.rating >= 4.0:
            match_reasons.append("High rating")
        
        suggestions.append({
            "id": str(professional.id),
            "name": f"{professional.first_name} {professional.last_name}",
            "email": professional.email,
            "location": professional.location,
            "rating": professional.rating,
            "years_experience": professional.years_experience,
            "hourly_rate": professional.hourly_rate,
            "specialties": [s.name for s in specialties],
            "match_reasons": match_reasons,
            "profile_image_url": professional.profile_image_url
        })
    
    return suggestions


@router.get("/admin/ai-match", response_model=List[dict])
async def ai_match_professionals(
    service_request_id: str,
    limit: int = Query(10, le=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser)
) -> Any:
    """AI-enhanced ranking of qualified, verified professionals for a service request.

    Returns top N candidates with score and reasons.
    """
    # Normalize and validate service_request_id to avoid UUID parse errors from stray whitespace
    sr_id = (service_request_id or "").strip()

    # Get request
    sr = db.query(ServiceRequest).filter(ServiceRequest.id == sr_id).first()
    if not sr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service request not found")

    # Base pool: verified, not already assigned
    assigned_proz_ids = db.query(TaskAssignment.proz_id).filter(
        TaskAssignment.service_request_id == sr_id
    ).subquery()

    base_q = db.query(ProzProfile).filter(
        and_(
            ProzProfile.verification_status == "verified",
            ~ProzProfile.id.in_(assigned_proz_ids)
        )
    ).order_by(desc(ProzProfile.rating), desc(ProzProfile.years_experience)).limit(100)

    # Build candidate dicts
    candidates = []
    for p in base_q.all():
        # Fetch specialties names
        spec_names = [s.name for s in db.query(Specialty).join(ProzSpecialty).filter(ProzSpecialty.proz_id == p.id).all()]
        candidates.append({
            "id": str(p.id),
            "first_name": p.first_name,
            "last_name": p.last_name,
            "email": p.email,
            "location": p.location,
            "years_experience": p.years_experience,
            "hourly_rate": p.hourly_rate,
            "rating": p.rating,
            "specialties": spec_names,
            "profile_image_url": p.profile_image_url,
        })

    sr_dict = {
        "service_title": sr.service_title,
        "service_description": sr.service_description,
        "service_category": sr.service_category,
        "location_preference": sr.location_preference,
        "budget_max": sr.budget_max,
        "remote_work_allowed": sr.remote_work_allowed,
    }

    ranked = AIProfileService().rank_professionals(sr_dict, candidates, top_k=limit)
    # Attach proz_id and return
    out = []
    for r in ranked:
        c = r.get("candidate", {})
        out.append({
            "proz_id": c.get("id"),
            "name": f"{c.get('first_name','')} {c.get('last_name','')}".strip(),
            "email": c.get("email"),
            "location": c.get("location"),
            "rating": c.get("rating"),
            "years_experience": c.get("years_experience"),
            "hourly_rate": c.get("hourly_rate"),
            "specialties": c.get("specialties", []),
            "profile_image_url": c.get("profile_image_url"),
            "score": r.get("score", 0),
            "reasons": r.get("reasons", []),
        })
    return out