"""MODO promotions scraper (https://www.modo.com.ar/promos)."""

from __future__ import annotations

import html
import re
from typing import Any

import requests

from scraper import locations
from scraper.models import (
    Promo,
    extract_discount_pct,
    extract_installments,
    utc_now_iso,
)
from scraper.sources import DEFAULT_TIMEOUT_SECONDS, build_session

BASE_URL = "https://www.modo.com.ar"
PROMOS_URL = f"{BASE_URL}/promos"

_PROMO_LI_RE = re.compile(
    r'<li><a href="(/promos/[^"]+)">([^<]+)</a>:\s*([^<]+)</li>'
)
_VALID_UNTIL_RE = re.compile(r"vigente hasta\s+(\d{4}-\d{2}-\d{2})", re.IGNORECASE)

_SUPERMARKET_KEYWORDS = (
    "coto",
    "jumbo",
    "dia",
    "changomás",
    "changomas",
    "carrefour",
    "disco",
    "vea",
    "makro",
    "vital",
    "libertad",
    "supermercado",
    "hiper",
    "toledo",
    "cooperativa obrera",
    "la anónima",
    "la anonima",
    "chango",
)
_TRANSPORT_KEYWORDS = ("transporte", "subte", "colectivo", "tren", "sube")
_FUEL_KEYWORDS = ("ypf", "shell", "axion", "puma", "combustible", "nafta")
_PHARMA_KEYWORDS = ("farmacity", "farmacia", "simplicity", "openfarma")


def _infer_category(merchant: str, title: str) -> str | None:
    """Infer a coarse category for MODO promos when obvious from the merchant."""
    haystack = f"{merchant} {title}".lower()
    if any(keyword in haystack for keyword in _SUPERMARKET_KEYWORDS):
        return "Supermercados"
    if any(keyword in haystack for keyword in _TRANSPORT_KEYWORDS):
        return "Transporte"
    if any(keyword in haystack for keyword in _FUEL_KEYWORDS):
        return "Combustible"
    if any(keyword in haystack for keyword in _PHARMA_KEYWORDS):
        return "Farmacia"
    return None


def parse(raw: str, *, fetched_at: str | None = None) -> list[Promo]:
    """Parse MODO promotions from the server-rendered HTML page."""
    timestamp = fetched_at or utc_now_iso()
    promos: list[Promo] = []
    seen_ids: set[str] = set()

    for href, raw_title, raw_desc in _PROMO_LI_RE.findall(raw):
        slug = href.removeprefix("/promos/").strip("/")
        if not slug:
            continue

        promo_id = f"modo:{slug}"
        if promo_id in seen_ids:
            continue
        seen_ids.add(promo_id)

        title = html.unescape(raw_title).strip()
        desc = html.unescape(raw_desc).strip()
        parts = [part.strip() for part in desc.split(" · ") if part.strip()]

        benefit = parts[0] if parts else desc
        merchant = parts[1] if len(parts) >= 2 else title

        valid_until: str | None = None
        for part in parts[2:] if len(parts) >= 3 else parts:
            match = _VALID_UNTIL_RE.search(part)
            if match:
                valid_until = match.group(1)
                break

        discount_pct = extract_discount_pct(benefit) or extract_discount_pct(title)
        installments = extract_installments(benefit) or extract_installments(title)

        promos.append(
            Promo(
                id=promo_id,
                source="modo",
                title=title,
                merchant=merchant,
                category=_infer_category(merchant, title),
                benefit=benefit,
                discount_pct=discount_pct,
                installments=installments,
                payment_methods=["MODO"],
                days=None,
                valid_until=valid_until,
                url=f"{BASE_URL}{href}",
                image=None,
                first_seen=timestamp,
                promo_type="payment_method",
                effective_pct=discount_pct,
                merchant_key=locations.canonical_brand_key(merchant) or None,
            )
        )

    return promos


def fetch(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> list[Promo]:
    """Fetch and parse promotions from MODO."""
    cfg = config or {}
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))
    try:
        response = client.get(PROMOS_URL, timeout=timeout)
        response.raise_for_status()
        return parse(response.text)
    finally:
        if own_session:
            client.close()
