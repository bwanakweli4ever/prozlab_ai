"""Run with: python -m pytest app/tests/services/test_slack_service.py"""
from types import SimpleNamespace

import pytest
import requests

from app.services import slack_service as module

MEMBER = {"ok": True, "user": {"id": "U123"}}


def send(monkeypatch, replies, token="test-token"):
    """Send one message with Slack replaced by `replies`. Returns the outcome and the calls made."""
    calls, waits, replies = [], [], list(replies)

    def request(http_method, url, **kwargs):
        calls.append((http_method, url.rsplit("/", 1)[1], kwargs))
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        code, body = reply if isinstance(reply, tuple) else (200, reply)
        return SimpleNamespace(status_code=code, json=lambda: body)

    monkeypatch.setattr(module.settings, "SLACK_BOT_TOKEN", token)
    monkeypatch.setattr(module.requests, "request", request)
    monkeypatch.setattr(module.time, "sleep", waits.append)
    return module.send_direct_message("pro@example.com", "Hello"), calls, waits


def test_message_goes_to_the_member_with_that_email(monkeypatch):
    outcome, calls, _ = send(monkeypatch, [MEMBER, {"ok": True}])
    assert outcome == module.SENT
    assert [c[:2] for c in calls] == [("GET", "users.lookupByEmail"), ("POST", "chat.postMessage")]
    assert calls[0][2]["params"] == {"email": "pro@example.com"}
    assert calls[1][2]["json"]["channel"] == "U123" and calls[1][2]["json"]["text"] == "Hello"
    assert all(c[2]["headers"] == {"Authorization": "Bearer test-token"} and c[2]["timeout"] for c in calls)


def test_nothing_is_called_without_a_token(monkeypatch):
    outcome, calls, _ = send(monkeypatch, [], token=None)
    assert outcome == module.NOT_CONNECTED and calls == []


@pytest.mark.parametrize("replies, expected, count", [
    ([{"ok": False, "error": "users_not_found"}], "not_in_slack", 1),
    ([{"ok": False, "error": "invalid_auth"}], "failed", 1),
    ([(403, {})], "failed", 1),
    ([MEMBER, {"ok": False, "error": "missing_scope"}], "failed", 2),
    ([requests.ConnectionError()] * 3, "failed", 3),
    ([requests.ConnectionError(), (503, {}), MEMBER, (429, {}), {"ok": True}], "sent", 5),
])
def test_outcomes(monkeypatch, replies, expected, count):
    outcome, calls, waits = send(monkeypatch, replies)
    assert outcome == expected and len(calls) == count
    assert all(wait in module.SLACK_RETRY_DELAYS for wait in waits)


def test_typed_text_cannot_mention_or_link():
    assert module.escape("<!channel> & <https://x.example|here>") == (
        "&lt;!channel&gt; &amp; &lt;https://x.example|here&gt;"
    )
