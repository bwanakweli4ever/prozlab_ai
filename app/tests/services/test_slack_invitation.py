"""Run with: python -m pytest app/tests/services/test_slack_invitation.py"""
import base64
import json

import pytest

from app.services import notification_service as module

LINK = "https://join.slack.com/t/example/shared_invite/zt-abc123-De~fGh"


def invite(monkeypatch, link=LINK):
    """Send one invite with the network replaced. Returns the result and the payloads Mailtrap would get."""
    payloads = []
    monkeypatch.setattr(module.settings, "SLACK_EXPERT_INVITE_URL", link)
    service = module.NotificationService()
    mail = service.email_service
    mail.mailtrap_api_key, mail.mailtrap_from_email, mail.development_mode = "test-key", "from@example.com", False
    monkeypatch.setattr(mail, "_post_to_mailtrap", lambda body, headers: payloads.append(json.loads(body)))
    return service.send_slack_invitation("to@example.com", "Jane <Smith>"), payloads


def test_email_has_link_and_matching_qr_code(monkeypatch):
    result, [payload] = invite(monkeypatch)
    assert result["success"]
    assert LINK in payload["html"] and LINK in payload["text"]
    assert "<p>" not in payload["text"] and "Jane <Smith>" not in payload["html"]

    [image] = payload["attachments"]
    assert image["disposition"] == "inline" and image["type"] == "image/png"
    assert f'src="cid:{image["content_id"]}"' in payload["html"]
    assert base64.b64decode(image["content"]) == module.qr_png(LINK)
    assert module.qr_png(LINK).startswith(b"\x89PNG") and module.qr_png(LINK) != module.qr_png(LINK + "x")


@pytest.mark.parametrize("link", [None, "", "https://example.com/join"])
def test_nothing_is_sent_without_a_slack_link(monkeypatch, link):
    result, payloads = invite(monkeypatch, link)
    assert result.get("skipped") and payloads == []


def test_other_emails_have_no_attachments(monkeypatch):
    payloads = []
    mail = module.NotificationService().email_service
    mail.mailtrap_api_key, mail.mailtrap_from_email = "test-key", "from@example.com"
    monkeypatch.setattr(mail, "_post_to_mailtrap", lambda body, headers: payloads.append(json.loads(body)))
    mail.send_email("to@example.com", "Subject", "<p>Hi</p>", "Hi")
    assert "attachments" not in payloads[0]
