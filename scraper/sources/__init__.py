"""Shared HTTP helpers for promo sources."""

from __future__ import annotations

import requests

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT_SECONDS = 20
DEFAULT_DELAY_SECONDS = 1.2


def build_session(user_agent: str | None = None) -> requests.Session:
    """Create a requests session with a desktop Chrome User-Agent."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": user_agent or DEFAULT_USER_AGENT,
            "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
        }
    )
    return session
