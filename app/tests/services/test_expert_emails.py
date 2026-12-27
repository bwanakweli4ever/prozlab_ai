"""Run with: python -m pytest app/tests/services/test_expert_emails.py"""
import pytest

from app.services import profile_reminder
from app.services.email_templates import build_verification_email
from app.services.notification_service import NotificationService

JOB_BOARD_WORDS = ("opportunit", "employer", "platform", "reputation", "job board", "search by skill", "get matched")


def reminder(approved, first_name="Ana, <b>Lu</b>"):
    return profile_reminder.render(first_name, profile_reminder.sample_steps(), approved=approved)


def all_expert_emails():
    status = NotificationService()._create_profile_verification_email
    return [
        reminder(True),
        reminder(False),
        build_verification_email("a@example.com", "t", "Ana", "https://prozlab.com/verify"),
        status("Ana", is_approved=True),
        status("Ana", is_approved=False, rejection_reason="No CV"),
        status("Ana", new_status="pending", old_status="verified"),
    ]


def test_no_expert_email_reads_like_a_job_board():
    for subject, html_body, text_body in all_expert_emails():
        everything = f"{subject} {html_body} {text_body}".lower()
        assert [w for w in JOB_BOARD_WORDS if w in everything] == [], subject


def test_reminder_only_says_we_cannot_assign_work_to_people_not_yet_approved():
    subject, html_body, text_body = reminder(False)
    assert subject == "We can't assign you client work yet: 3 items missing"
    assert "We need a few more details before we can assign you client work." in text_body
    subject, html_body, text_body = reminder(True)
    assert subject == "Your Prozlab profile has 3 items missing"
    assert "can't assign" not in f"{subject} {html_body} {text_body}"
    assert "approved for client work" in text_body


@pytest.mark.parametrize("approved", [True, False])
def test_reminder_escapes_names_and_counts_one_item(approved):
    _, html_body, text_body = reminder(approved)
    assert "<b>Lu</b>" not in html_body and "Hi Ana, <b>Lu</b>," in text_body
    steps = profile_reminder.sample_steps()
    for step in steps[1:]:
        step.done = True
    steps[0].done = False
    assert "1 item missing" in profile_reminder.render("Ana", steps, approved=approved)[0]


def test_approval_email_explains_who_holds_the_contract():
    subject, html_body, _ = NotificationService()._create_profile_verification_email("Ana", is_approved=True)
    assert subject == "You're approved for Prozlab client work"
    assert "Prozlab handles the client contract" in html_body


def test_text_versions_have_no_html_and_keep_the_feedback():
    for subject, _, text_body in all_expert_emails()[2:]:
        assert not [tag for tag in ("<strong", "<br", "<p", "<div", "&#") if tag in text_body], subject
    _, _, text_body = NotificationService()._create_profile_verification_email(
        "Ana", is_approved=False, rejection_reason="Add a CV & <references>"
    )
    assert "Add a CV & <references>" in text_body


def test_text_version_keeps_link_addresses():
    from app.services.email_templates import _plain

    assert _plain("<p>See <a href='https://x.test/a?b=1&amp;c=2'>the file</a></p><ul><li>One</li><li>Two</li></ul>") == (
        "See the file (https://x.test/a?b=1&c=2)\n\n- One\n- Two"
    )
