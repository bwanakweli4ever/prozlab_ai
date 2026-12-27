"""Direct messages to professionals in the Prozlab Slack workspace."""
import logging
import time
from typing import Any, Dict

import requests

from app.config.settings import settings

logger = logging.getLogger(__name__)

SLACK_TIMEOUT_SECONDS = 10
SLACK_RETRY_DELAYS = (2, 5)

SENT = "sent"
FAILED = "failed"
NOT_CONNECTED = "not_connected"  # no app token on this server
NOT_IN_SLACK = "not_in_slack"  # nobody in the workspace uses this email address


def _call(method: str, http_method: str = "POST", **kwargs) -> Dict[str, Any]:
    """Call Slack, trying again after a dropped connection, a timeout, or a busy or failing server."""
    for delay in (*SLACK_RETRY_DELAYS, None):
        try:
            response = requests.request(
                http_method,
                f"https://slack.com/api/{method}",
                headers={"Authorization": f"Bearer {settings.SLACK_BOT_TOKEN}"},
                timeout=SLACK_TIMEOUT_SECONDS,
                **kwargs,
            )
            if response.status_code < 400:
                return response.json()
            error = f"http_{response.status_code}"
            if response.status_code != 429 and response.status_code < 500:
                return {"ok": False, "error": error}
        except requests.RequestException as e:
            error = type(e).__name__
        if delay is None:
            break
        logger.warning(f"Slack {method} failed ({error}). Trying again in {delay}s.")
        time.sleep(delay)
    return {"ok": False, "error": error}


def escape(text: str) -> str:
    """Stop text people typed from being read as Slack links or mentions."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send_direct_message(email: str, text: str) -> str:
    """Message the workspace member who uses this email address. Returns SENT or why it wasn't sent."""
    if not settings.SLACK_BOT_TOKEN:
        return NOT_CONNECTED
    member = _call("users.lookupByEmail", "GET", params={"email": email})
    if member.get("error") == "users_not_found":
        return NOT_IN_SLACK
    result = member
    if member.get("ok"):
        result = _call(
            "chat.postMessage",
            json={"channel": member["user"]["id"], "text": text, "unfurl_links": False, "unfurl_media": False},
        )
        if result.get("ok"):
            return SENT
    logger.error(f"Slack message not sent: {result.get('error')}")
    return FAILED
