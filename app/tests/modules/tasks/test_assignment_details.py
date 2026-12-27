"""Run with: python -m pytest app/tests/modules/tasks/test_assignment_details.py"""
import uuid
from datetime import datetime, timedelta

import pytest

import app.main  # noqa: F401  (loads every model)
from app.modules.tasks.models.task import TaskAssignment
from app.modules.tasks.schemas.task import CompanyCreate, TaskAssignmentCreate
from app.modules.tasks.services import assignment_notifier as notifier
from app.services.notification_service import NotificationService

TOMORROW = (datetime.now() + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)


def create(**changes):
    values = dict(
        proz_id=uuid.uuid4(), company_id=uuid.uuid4(), service_title="Fix Wi-Fi", brief="Replace two access points",
        is_remote=False, site_address="1 Main St, Dallas, TX", starts_at=TOMORROW.isoformat(),
        ends_at=(TOMORROW + timedelta(hours=8)).isoformat(), time_zone="America/Chicago",
    )
    return TaskAssignmentCreate(**{**values, **changes})


def test_form_values_are_tidied():
    made = create(tools_needed=[" Ladder ", "Cable  tester", "", "Ladder"], contact_email="", contact_name="  Jo ")
    assert made.tools_needed == ["Ladder", "Cable tester"]
    assert made.contact_email is None and made.contact_name == "Jo"
    assert create(tools_needed=["", " "]).tools_needed is None
    assert CompanyCreate(name="  Acme ", contact_email=" ").name == "Acme"


@pytest.mark.parametrize("changes, message", [
    ({"company_id": None}, "Choose a company"),
    ({"service_title": " "}, "Choose a company"),
    ({"brief": None}, "Choose a company"),
    ({"site_address": ""}, "Add the address"),
    ({"starts_at": None}, "Add a start time"),
    ({"time_zone": None}, "Add the time zone"),
    ({"time_zone": "Texas"}, "Unknown time zone"),
    ({"starts_at": "2020-01-01T09:00", "ends_at": None}, "already passed"),
    ({"ends_at": TOMORROW.isoformat()}, "end must be after"),
    ({"starts_at": TOMORROW.isoformat() + "Z"}, "without an offset"),
    ({"contact_email": "nope"}, "valid email"),
])
def test_incomplete_assignments_are_refused(changes, message):
    with pytest.raises(ValueError, match=message):
        create(**changes)


def test_a_client_request_needs_no_company_title_or_brief():
    assert create(service_request_id=uuid.uuid4(), company_id=None, service_title=None, brief=None)
    assert create(company_id=None, new_company_name="Acme")
    assert create(is_remote=True, site_address=None, starts_at=None, ends_at=None, time_zone=None)


@pytest.mark.parametrize("start, end, zone, expected", [
    ("2027-01-04T09:00", "2027-01-04T17:30", "America/Chicago", "Monday, January 4, 2027, 9:00 AM to 5:30 PM CST"),
    ("2027-07-05T09:00", None, "America/New_York", "Monday, July 5, 2027, 9:00 AM EDT"),
    ("2027-01-04T22:00", "2027-01-05T02:00", "Africa/Kigali",
     "Monday, January 4, 2027, 10:00 PM to Tuesday, January 5, 2027, 2:00 AM CAT"),
    (None, None, None, None),
])
def test_times_are_shown_as_typed(start, end, zone, expected):
    parse = lambda value: datetime.fromisoformat(value) if value else None  # noqa: E731
    assert TaskAssignment(starts_at=parse(start), ends_at=parse(end), time_zone=zone).schedule_text == expected


def details(**changes):
    assignment = TaskAssignment(
        starts_at=datetime(2027, 1, 4, 9), ends_at=datetime(2027, 1, 4, 17), time_zone="America/Chicago",
        is_remote=False, site_address="1 Main St", contact_name="Jo", contact_phone="+1 325 555 0100",
        estimated_hours=8.0, proposed_rate=45,
    )
    return {
        "service_title": "Fix Wi-Fi", "company_name": "A&B <Ltd>", "brief": "Line one\nLine <b>two</b>",
        "facts": notifier.assignment_facts(assignment), "tools": ["Ladder", "Laptop"], "notes": "Ring <!here>",
        "task_url": "https://prozlab.com/dashboard/tasks", **changes,
    }


def test_email_has_every_detail_and_escapes_typed_text():
    subject, html, text = NotificationService()._create_email_template(
        "task_assignment", professional_name="Ann Lee", **details()
    )
    assert subject == "New assignment: Fix Wi-Fi for A&B <Ltd>"
    for part in ("Monday, January 4, 2027, 9:00 AM to 5:00 PM CST", "1 Main St", "Jo, +1 325 555 0100", "Ladder",
                 "Laptop", "$45.00 per hour", "https://prozlab.com/dashboard/tasks"):
        assert part in html and part in text, part
    assert "<b>two</b>" not in html and "Line one<br/>Line" in html
    assert "Line <b>two</b>" in text


def test_slack_message_has_every_detail_and_escapes_typed_text():
    text = notifier.slack_text(details())
    for part in ("*When:* Monday, January 4, 2027, 9:00 AM to 5:00 PM CST", "*Where:* 1 Main St",
                 "*Contact:* Jo, +1 325 555 0100", "• Ladder", "<https://prozlab.com/dashboard/tasks|accept or decline>"):
        assert part in text, part
    assert "A&amp;B &lt;Ltd&gt;" in text and "<!here>" not in text
    assert len(notifier.slack_text(details(brief="x" * 5000))) < 3500


def test_empty_details_are_left_out():
    assert notifier.assignment_facts(TaskAssignment()) == []
    text = notifier.slack_text(details(facts=[], tools=[], notes=None))
    assert "Tools" not in text and "Notes" not in text and "None" not in text
