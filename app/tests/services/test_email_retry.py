"""Run with: python -m pytest app/tests/services/test_email_retry.py"""
import http.client

import pytest

from app.services import email_service as module


class FakeMailtrap:
    """Stands in for the Mailtrap connection. Each step is a status code to return or an error to raise."""

    def __init__(self, monkeypatch, *steps):
        self.steps, self.bodies, self.timeouts, self.waits, self.closed = list(steps), [], [], [], 0
        monkeypatch.setattr(module.http.client, "HTTPSConnection", self.connect)
        monkeypatch.setattr(module.time, "sleep", self.waits.append)

    def connect(self, host, timeout=None):
        self.timeouts.append(timeout)
        return self

    def request(self, method, path, body, headers):
        self.bodies.append(body)
        self.step = self.steps.pop(0)
        if isinstance(self.step, Exception):
            raise self.step

    def getresponse(self):
        self.status = self.step
        return self

    def read(self):
        return b"{}"

    def close(self):
        self.closed += 1


def send():
    service = module.EmailService()
    service.mailtrap_api_key, service.mailtrap_from_email = "test-key", "from@example.com"
    service.send_email("to@example.com", "Subject", "<p>Hi</p>", "Hi")


def test_first_try_sends_once(monkeypatch):
    fake = FakeMailtrap(monkeypatch, 200)
    send()
    assert len(fake.bodies) == 1 and fake.waits == [] and fake.closed == 1
    assert fake.timeouts == [module.MAILTRAP_TIMEOUT_SECONDS]


@pytest.mark.parametrize(
    "problem",
    [ConnectionResetError(104, "Connection reset by peer"), TimeoutError(), http.client.RemoteDisconnected(), 429, 503],
)
def test_temporary_problem_is_retried(monkeypatch, problem):
    fake = FakeMailtrap(monkeypatch, problem, 200)
    send()
    assert len(fake.bodies) == 2 and fake.bodies[0] == fake.bodies[1]
    assert fake.waits == [1] and fake.closed == 2


def test_gives_up_after_three_tries(monkeypatch):
    fake = FakeMailtrap(monkeypatch, *[ConnectionResetError(104, "reset") for _ in range(3)])
    with pytest.raises(ConnectionResetError):
        send()
    assert len(fake.bodies) == 3 and fake.waits == [1, 3] and fake.closed == 3


@pytest.mark.parametrize("status", [400, 401, 422])
def test_refusal_is_not_retried(monkeypatch, status):
    fake = FakeMailtrap(monkeypatch, status)
    with pytest.raises(RuntimeError, match=str(status)):
        send()
    assert len(fake.bodies) == 1 and fake.waits == []
