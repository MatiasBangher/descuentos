"""Banco Galicia promotions scraper."""

from __future__ import annotations

import re
import time
from typing import Any

import requests

from scraper.models import (
    Promo,
    extract_discount_pct,
    extract_installments,
    utc_now_iso,
)
from scraper.sources import (
    DEFAULT_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    build_session,
)

CATALOG_URL = (
    "https://loyalty.bff.bancogalicia.com.ar"
    "/api/portal/personalizacion/v1/promociones/catalogo"
)
PUBLIC_PROMOS_URL = "https://www.galicia.ar/personas/buscador-de-promociones"
GALICIA_HEADERS = {
    "Origin": "https://beneficios.galicia.ar",
    "Referer": "https://beneficios.galicia.ar/",
    "Accept": "application/json",
}
PAGE_SIZE = 500
MAX_PAGES = 20

_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _normalize_payment_methods(
    raw_methods: list[str] | None,
    *,
    pago_qr: bool = False,
) -> list[str]:
    """Map Galicia PNG icon names into readable payment method labels."""
    methods: list[str] = ["Galicia"]

    def _add(label: str) -> None:
        if label not in methods:
            methods.append(label)

    for entry in raw_methods or []:
        lower = str(entry).lower()
        if "debito" in lower:
            _add("Débito")
        elif "visa" in lower:
            _add("Visa")
        elif "master" in lower:
            _add("Mastercard")
        elif "amex" in lower or "americanexpress" in lower:
            _add("Amex")

    if pago_qr:
        _add("MODO")

    return methods


def _parse_date(raw_date: str | None) -> str | None:
    """Extract YYYY-MM-DD from Galicia's fechaHasta ISO timestamp."""
    if not raw_date:
        return None
    match = _ISO_DATE_RE.match(str(raw_date).strip())
    return match.group(1) if match else None


def _clean_url(value: Any, fallback: str) -> str:
    """Return value if it is an absolute HTTP(S) URL, otherwise fallback."""
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return value.strip()
    return fallback


def _clean_image(value: Any) -> str | None:
    """Return image URL only if already an absolute HTTP(S) URL."""
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return value.strip()
    return None


def parse(
    raw: dict[str, Any] | list[dict[str, Any]],
    *,
    fetched_at: str | None = None,
) -> list[Promo]:
    """Parse Galicia promotions from API payload or list of raw items."""
    timestamp = fetched_at or utc_now_iso()
    if isinstance(raw, dict):
        items = raw.get("data", {}).get("list", [])
    else:
        items = raw

    promos: list[Promo] = []
    seen_ids: set[str] = set()

    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if raw_id is None:
            continue

        promo_id = f"galicia:{raw_id}"
        if promo_id in seen_ids:
            continue
        seen_ids.add(promo_id)

        merchant = str(item.get("titulo") or "").strip()
        benefit = str(item.get("promocion") or "").strip()
        if not merchant or not benefit:
            continue

        category_raw = item.get("subtitulo")
        category = str(category_raw).strip() if category_raw else None
        days_raw = item.get("leyendaDiasAplicacion")
        days = str(days_raw).strip() if days_raw else None

        promos.append(
            Promo(
                id=promo_id,
                source="galicia",
                title=merchant,
                merchant=merchant,
                category=category or None,
                benefit=benefit,
                discount_pct=extract_discount_pct(benefit),
                installments=extract_installments(benefit),
                payment_methods=_normalize_payment_methods(
                    item.get("mediosDePago"),
                    pago_qr=bool(item.get("pagoQR")),
                ),
                days=days or None,
                valid_until=_parse_date(item.get("fechaHasta")),
                url=_clean_url(item.get("link"), PUBLIC_PROMOS_URL),
                image=_clean_image(item.get("imagen")),
                first_seen=timestamp,
            )
        )

    return promos


def fetch(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> list[Promo]:
    """Fetch and paginate all active Banco Galicia promotions."""
    cfg = config or {}
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    delay = max(1.0, float(cfg.get("request_delay_seconds", DEFAULT_DELAY_SECONDS)))
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    raw_items: list[dict[str, Any]] = []
    try:
        for page in range(1, MAX_PAGES + 1):
            if page > 1:
                time.sleep(delay)

            response = client.get(
                CATALOG_URL,
                params={"page": page, "pageSize": PAGE_SIZE},
                headers=GALICIA_HEADERS,
                timeout=timeout,
            )
            response.raise_for_status()
            payload = response.json()
            data = payload.get("data") or {}
            page_items = data.get("list") or []
            total_size = int(data.get("totalSize") or 0)

            raw_items.extend(page_items)
            if len(page_items) < PAGE_SIZE or (total_size and len(raw_items) >= total_size):
                break

        return parse(raw_items)
    finally:
        if own_session:
            client.close()
