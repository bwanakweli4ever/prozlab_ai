"""Tells a professional about a new assignment by email and Slack, and records whether each was sent."""
import logging
from typing import Any, Dict, List, Sequence, Tuple

from app.config.database import SessionLocal
from app.config.settings import settings
from app.modules.tasks.models.task import TaskAssignment
from app.services import slack_service
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

SLACK_BRIEF_LIMIT = 2500


def assignment_facts(assignment: TaskAssignment) -> List[Tuple[str, str]]:
    """The details the professional sees, as (label, value). Leaves out what the admin didn't fill in."""
    contact = [assignment.contact_name, assignment.contact_phone, assignment.contact_email]
    where = "Remote" if assignment.is_remote else assignment.site_address
    facts = [
        ("When", assignment.schedule_text),
        ("Where", where),
        ("Contact", ", ".join(part for part in contact if part)),
        ("Estimated hours", f"{assignment.estimated_hours:g}" if assignment.estimated_hours else None),
        ("Rate", f"${assignment.proposed_rate:,.2f} per hour" if assignment.proposed_rate else None),
        ("Due", f"{assignment.due_date:%A, %B %-d, %Y}" if assignment.due_date else None),
    ]
    return [(label, value) for label, value in facts if value]


def slack_text(details: Dict[str, Any]) -> str:
    say = slack_service.escape
    brief = details["brief"]
    if len(brief) > SLACK_BRIEF_LIMIT:
        brief = brief[:SLACK_BRIEF_LIMIT].rstrip() + "… (see the full brief on Prozlab)"
    lines = [
        f"*New assignment: {say(details['service_title'])}* for *{say(details['company_name'])}*",
        "",
        say(brief),
        "",
        *(f"*{label}:* {say(value)}" for label, value in details["facts"]),
    ]
    if details["tools"]:
        lines += ["*Tools to bring:*", *(f"• {say(tool)}" for tool in details["tools"])]
    if details["notes"]:
        lines += ["", f"*Notes:* {say(details['notes'])}"]
    lines += ["", f"Please <{details['task_url']}|accept or decline> within 24 hours."]
    return "\n".join(lines)


def _send_email(to_email: str, to_name: str, details: Dict[str, Any]) -> str:
    result = NotificationService().send_task_assignment_notification(to_email, to_name, **details)
    if not result["success"]:
        return slack_service.FAILED
    return slack_service.NOT_CONNECTED if result.get("development_mode") else slack_service.SENT


def notify_professional(assignment_id: str, channels: Sequence[str] = ("email", "slack")) -> None:
    """Runs in the background after an assignment is saved. One channel failing doesn't stop the other."""
    # Read everything first, so no database connection is held while waiting for email or Slack
    with SessionLocal() as db:
        assignment = db.query(TaskAssignment).filter(TaskAssignment.id == assignment_id).first()
        if not assignment:
            return
        pro = assignment.professional
        to_email, to_name = pro.email, f"{pro.first_name} {pro.last_name}"
        details = {
            "service_title": assignment.service_request.service_title,
            "company_name": assignment.company.name if assignment.company else assignment.service_request.company_name,
            "brief": assignment.brief or assignment.service_request.service_description,
            "facts": assignment_facts(assignment),
            "tools": assignment.tools_needed or [],
            "notes": assignment.assignment_notes,
            "task_url": f"{settings.APP_URL.rstrip('/')}/dashboard/tasks",
        }

    for channel in channels:
        try:
            if channel == "email":
                outcome = _send_email(to_email, to_name, details)
            else:
                outcome = slack_service.send_direct_message(to_email, slack_text(details))
        except Exception:
            logger.exception(f"Assignment {assignment_id}: {channel} not sent")
            outcome = slack_service.FAILED
        with SessionLocal() as db:
            db.query(TaskAssignment).filter(TaskAssignment.id == assignment_id).update({f"{channel}_status": outcome})
            db.commit()
