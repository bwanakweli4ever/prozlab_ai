"""Run with: python -m pytest app/tests/modules/tasks/test_spam_guard.py"""
import pytest

from app.modules.tasks.services.spam_guard import RateLimiter, is_spam_request

# Message and name from bot submissions received in December 2026
BOTS = [
    ("vaUnvarWYRsSdSSUgFTW", "NMuyDXRKpGQYcKXgs"),
    ("AWQzIoueTotasmSJqqD", "uXHlGPJnMWChyRhNmFt"),
    ("mhGviLCdGvHRTjaAUL", "PQwMTuWHPOjJjTshxAcX"),
    ("NTbTUccPoqFnXEHvzQKCw", "pidoSEuqmmNtUtuz"),
    ("ZFtbBKfsWuXpcQDSRyioA", "ntYRCCkkiwjchMnOSrhzk"),
]


@pytest.mark.parametrize("description,name", BOTS)
def test_bot_submissions_are_caught(description, name):
    assert is_spam_request(description, name)


@pytest.mark.parametrize(
    "description,name",
    [
        ("Our office Wi-Fi drops every afternoon", "Jane Smith"),
        ("QuickBooks won't open", "NMuyDXRKpGQYcKXgs"),
        ("PowerPointQuickBooksHelp", "Jane"),
        ("Necesitamos soporte técnico", "José Núñez"),
        ("internetproblem", None),
    ],
)
def test_real_messages_get_through(description, name):
    assert not is_spam_request(description, name)


def test_rate_limit_is_per_address_and_expires():
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    assert limiter.allow("a", now=0) and limiter.allow("a", now=1)
    assert not limiter.allow("a", now=2)
    assert limiter.allow("b", now=2)
    assert limiter.allow("a", now=61)
