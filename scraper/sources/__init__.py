"""Shared HTTP helpers for promo sources."""

from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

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
    # Retry transient failures (timeouts, 429, 5xx) with backoff, POST included
    # because Carrefour's checkout simulation is a read-only POST.
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        # Never sleep for a server-chosen Retry-After: it can be minutes long.
        respect_retry_after_header=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": user_agent or DEFAULT_USER_AGENT,
            "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
        }
    )
    return session
