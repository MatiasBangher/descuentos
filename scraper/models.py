"""Core data model and text parsing helpers for discount promotions."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

# Argentina has no DST: promo validity dates are local (UTC-3) calendar days.
AR_TZ = timezone(timedelta(hours=-3))


def local_today(now: datetime | None = None) -> date:
    """Return today's date in Argentina for expiry decisions."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(AR_TZ).date()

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
    promo_type: str = "payment_method"
    deal: dict[str, Any] | None = None
    effective_pct: int | None = None
    price: float | None = None
    list_price: float | None = None
    merchant_key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize this promo to a JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Promo:
        """Deserialize a promo from a dictionary."""
        raw_cards = data.get("cards")
        cards = dict(raw_cards) if isinstance(raw_cards, dict) else None
        raw_deal = data.get("deal")
        deal = dict(raw_deal) if isinstance(raw_deal, dict) else None
        discount_pct = data.get("discount_pct")
        effective_pct = data.get("effective_pct")
        if effective_pct is None and isinstance(discount_pct, int):
            effective_pct = discount_pct
        default_type = "price_drop" if str(data.get("source")) == "carrefour" else "payment_method"
        return cls(
            id=str(data["id"]),
            source=str(data["source"]),
            title=str(data["title"]),
            merchant=str(data["merchant"]),
            category=data.get("category"),
            benefit=str(data.get("benefit", "")),
            discount_pct=discount_pct,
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
            promo_type=str(data.get("promo_type") or default_type),
            deal=deal,
            effective_pct=effective_pct,
            price=data.get("price"),
            list_price=data.get("list_price"),
            merchant_key=data.get("merchant_key"),
        )
