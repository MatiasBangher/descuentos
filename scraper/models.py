"""Core data model and text parsing helpers for discount promotions."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

_DISCOUNT_RE = re.compile(r"\b(\d{1,3})\s*%")
_INSTALLMENTS_RE = re.compile(r"\b(\d{1,2})\s+cuotas?\b", re.IGNORECASE)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return utc_now().replace(microsecond=0).isoformat()


def extract_discount_pct(text: str | None) -> int | None:
    """Extract a percentage discount (1..100) from raw promo text."""
    if not text:
        return None
    matches = [int(m) for m in _DISCOUNT_RE.findall(text)]
    valid = [value for value in matches if 1 <= value <= 100]
    return max(valid) if valid else None


def extract_installments(text: str | None) -> int | None:
    """Extract an installment count (e.g. '6 cuotas') from raw promo text."""
    if not text:
        return None
    matches = [int(m) for m in _INSTALLMENTS_RE.findall(text)]
    valid = [value for value in matches if 1 <= value <= 48]
    return max(valid) if valid else None


@dataclass
class Promo:
    """Normalized promotion record produced by all sources."""

    id: str
    source: str
    title: str
    merchant: str
    category: str | None
    benefit: str
    discount_pct: int | None
    installments: int | None
    payment_methods: list[str] = field(default_factory=list)
    days: str | None = None
    valid_until: str | None = None
    url: str = ""
    image: str | None = None
    first_seen: str = field(default_factory=utc_now_iso)
    is_new: bool = False
    zone: str | None = None
    store: str | None = None
    location_inferred: bool = False
    is_online: bool = False
    cards: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this promo to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Promo:
        """Deserialize a promo from a dictionary."""
        raw_cards = data.get("cards")
        cards = dict(raw_cards) if isinstance(raw_cards, dict) else None
        return cls(
            id=str(data["id"]),
            source=str(data["source"]),
            title=str(data["title"]),
            merchant=str(data["merchant"]),
            category=data.get("category"),
            benefit=str(data.get("benefit", "")),
            discount_pct=data.get("discount_pct"),
            installments=data.get("installments"),
            payment_methods=list(data.get("payment_methods") or []),
            days=data.get("days"),
            valid_until=data.get("valid_until"),
            url=str(data.get("url", "")),
            image=data.get("image"),
            first_seen=str(data.get("first_seen") or utc_now_iso()),
            is_new=bool(data.get("is_new", False)),
            zone=data.get("zone"),
            store=data.get("store"),
            location_inferred=bool(data.get("location_inferred", False)),
            is_online=bool(data.get("is_online", False)),
            cards=cards,
        )
