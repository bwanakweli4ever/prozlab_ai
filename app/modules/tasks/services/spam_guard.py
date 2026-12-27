"""Keeps bot submissions out of the public request form and out of the admin counts."""
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Any, Deque, Dict, Optional

from fastapi import HTTPException, Request, status

MAX_REQUESTS = 5
WINDOW_SECONDS = 60 * 60


def looks_random(text: Optional[str]) -> bool:
    """True for one unbroken word with capitals scattered through it, such as 'vaUnvarWYRsSdSSUgFTW'."""
    word = (text or "").strip()
    if len(word) < 10 or not (word.isascii() and word.isalpha()):
        return False
    switches = sum(1 for a, b in zip(word, word[1:]) if a.islower() != b.islower())
    return switches >= 4


def is_spam_request(description: Optional[str], client_name: Optional[str]) -> bool:
    """Both the description and the name must look random, so an odd but real message still gets through."""
    return looks_random(description) and looks_random(client_name)


class RateLimiter:
    """Per-address limit held in memory (each server process counts separately)."""

    def __init__(self, max_requests: int = MAX_REQUESTS, window_seconds: int = WINDOW_SECONDS):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def allow(self, key: str, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            for other in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window_seconds]:
                del self._hits[other]
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()
            if len(hits) >= self.max_requests:
                return False
            hits.append(now)
            return True


request_limiter = RateLimiter()

CONTACT_HINT = "Please email hello@prozlab.com or call +1 (325) 660-4745."


def client_address(http_request: Request) -> str:
    """The visitor's address. The proxy header is trusted only when the request came from our own server."""
    host = http_request.client.host if http_request.client else "unknown"
    if host in {"127.0.0.1", "::1"}:
        # nginx appends the real address last; anything before it is supplied by the visitor
        return http_request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or host
    return host


def guard_public_request(request: Any, http_request: Request) -> None:
    """Refuse bot submissions, and tell a real person how to reach us instead."""
    if getattr(request, "contact_fax", None) or is_spam_request(request.service_description, request.client_name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"We couldn't read that request. {CONTACT_HINT}",
        )
    if not request_limiter.allow(client_address(http_request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"You've sent several requests already. {CONTACT_HINT}",
        )
