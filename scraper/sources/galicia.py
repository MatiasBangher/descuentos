"""Banco Galicia promotions scraper and per-promo card detail enricher."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import requests

from scraper import locations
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

logger = logging.getLogger(__name__)

CATALOG_URL = (
    "https://loyalty.bff.bancogalicia.com.ar"
    "/api/portal/personalizacion/v1/promociones/catalogo"
)
PROMO_DETAIL_URL = (
    "https://loyalty.bff.bancogalicia.com.ar"
    "/api/portal/personalizacion/v1/promociones/idPromocion/{promo_id}"
)
PUBLIC_PROMOS_URL = "https://www.galicia.ar/personas/buscador-de-promociones"
GALICIA_HEADERS = {
    "Origin": "https://beneficios.galicia.ar",
    "Referer": "https://beneficios.galicia.ar/",
    "Accept": "application/json",
}
PAGE_SIZE = 500
MAX_PAGES = 20

DEFAULT_CARDS_TTL_DAYS = 7
DEFAULT_CARDS_MAX_PER_RUN = 300
DEFAULT_CARDS_DELAY_SECONDS = 0.3

_ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_PREMIUM_IMAGE_TOKENS = (
    "black",
    "elite",
    "signature",
    "platinum",
    "eminent",
    "infinite",
    "world",
)
_PREMIUM_TIER_TOKENS = (
    "eminent",
    "black",
    "prefer",
    "private",
    "select",
    "vip",
)
_DEBIT_ORDER = ("debit_visa", "debit_mastercard")
_CREDIT_ORDER = ("credit_visa", "credit_mastercard", "credit_amex")

_LOGGED_UNKNOWN_CARD_IMAGES: set[str] = set()


def _log_unknown_card_image(bucket: str, image_name: str) -> None:
    """Log each unrecognized Galicia card image filename once per process."""
    key = f"{bucket}:{image_name}"
    if key not in _LOGGED_UNKNOWN_CARD_IMAGES:
        _LOGGED_UNKNOWN_CARD_IMAGES.add(key)
        logger.warning("Unknown Galicia %s card image: %s", bucket, image_name)


def _classify_debit_image(image_name: str) -> str | None:
    """Map a Galicia debit card image filename to a normalized debit card key."""
    lower = image_name.strip().lower()
    if not lower:
        return None
    if "vdebito" in lower or ("visa" in lower and "debito" in lower):
        return "debit_visa"
    if (
        "mdebito" in lower
        or "masterdebito" in lower
        or ("master" in lower and "debito" in lower)
    ):
        return "debit_mastercard"
    _log_unknown_card_image("debito", image_name)
    return None


def _classify_credit_image(image_name: str) -> tuple[str | None, bool]:
    """Map a Galicia credit card image filename to ``(card_key, is_premium_image)``."""
    lower = image_name.strip().lower()
    if not lower:
        return None, False
    is_premium_img = any(tok in lower for tok in _PREMIUM_IMAGE_TOKENS)
    if "visa" in lower:
        return "credit_visa", is_premium_img
    if "master" in lower:
        return "credit_mastercard", is_premium_img
    if "amex" in lower or "americanexpress" in lower or "american_express" in lower:
        return "credit_amex", is_premium_img
    _log_unknown_card_image("credito", image_name)
    return None, is_premium_img


def normalize_galicia_cards(
    tarjetas: dict[str, Any] | None,
    *,
    modelo_atencion: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Normalize Galicia ``tarjetas`` and ``modeloAtencion`` into card metadata.

    Returns ``{"debit": [...], "credit": [...], "premium": bool}`` or ``None``
    when ``tarjetas`` is missing/invalid.
    """
    if not isinstance(tarjetas, dict):
        return None

    debit_found: set[str] = set()
    credit_found: set[str] = set()
    credit_premium_imgs = 0
    credit_standard_imgs = 0

    for raw_img in tarjetas.get("debito") or []:
        if not isinstance(raw_img, str):
            continue
        card_key = _classify_debit_image(raw_img)
        if card_key:
            debit_found.add(card_key)

    for raw_img in tarjetas.get("credito") or []:
        if not isinstance(raw_img, str):
            continue
        card_key, is_prem_img = _classify_credit_image(raw_img)
        if card_key:
            credit_found.add(card_key)
        if is_prem_img:
            credit_premium_imgs += 1
        elif card_key:
            credit_standard_imgs += 1

    tier_exclusive = False
    if isinstance(modelo_atencion, dict) and modelo_atencion.get("exclusivo"):
        tier_name = str(modelo_atencion.get("nombre") or "").strip().lower()
        if any(tok in tier_name for tok in _PREMIUM_TIER_TOKENS) or (
            tier_name and "masivo" not in tier_name
        ):
            tier_exclusive = True

    only_premium_cards = (
        not debit_found
        and bool(credit_found)
        and credit_premium_imgs > 0
        and credit_standard_imgs == 0
    )

    return {
        "debit": [c for c in _DEBIT_ORDER if c in debit_found],
        "credit": [c for c in _CREDIT_ORDER if c in credit_found],
        "premium": bool(tier_exclusive or only_premium_cards),
    }


def parse_promo_detail_cards(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Extract normalized card metadata from ``promociones/idPromocion/{id}`` payload."""
    data = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(data, dict):
        return None
    return normalize_galicia_cards(
        data.get("tarjetas"),
        modelo_atencion=data.get("modeloAtencion"),
    )


def extract_numeric_promo_id(promo_id: str | int) -> str | None:
    """Normalize ``'galicia:191348'`` or ``191348`` to ``'191348'``."""
    text = str(promo_id).strip()
    if text.startswith("galicia:"):
        text = text.split(":", 1)[1].strip()
    return text if text.isdigit() else None


def load_cards_cache(cache_path: Path) -> dict[str, dict[str, Any]]:
    """Load cached Galicia per-promo card metadata from JSON."""
    if not cache_path.exists():
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {
            str(k): v
            for k, v in raw.items()
            if isinstance(v, dict)
            and isinstance(v.get("debit"), list)
            and isinstance(v.get("credit"), list)
        }
    except (OSError, ValueError) as exc:
        logger.warning("Could not load Galicia cards cache from %s: %s", cache_path, exc)
        return {}


def save_cards_cache(cache_path: Path, cache: dict[str, dict[str, Any]]) -> None:
    """Atomically write compact Galicia cards cache JSON."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = dict(
        sorted(
            cache.items(),
            key=lambda kv: (0, int(kv[0])) if kv[0].isdigit() else (1, kv[0]),
        )
    )
    tmp_path = cache_path.with_suffix(cache_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(ordered, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    tmp_path.replace(cache_path)


def _parse_iso_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_card_entry_fresh(
    entry: dict[str, Any] | None,
    ttl: timedelta,
    now: datetime,
) -> bool:
    """Return True if a cached card entry exists and its ``fetched_at`` is within ``ttl``."""
    if not isinstance(entry, dict):
        return False
    fetched = _parse_iso_ts(entry.get("fetched_at"))
    if fetched is None:
        return False
    now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    age = now_utc - fetched
    return timedelta(seconds=-60) <= age < ttl


def fetch_promo_cards(
    promo_id: str | int,
    *,
    session: requests.Session,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """Fetch and normalize card acceptance metadata for a single Galicia promo ID."""
    pid = extract_numeric_promo_id(promo_id)
    if not pid:
        return None
    response = session.get(
        PROMO_DETAIL_URL.format(promo_id=pid),
        headers=GALICIA_HEADERS,
        timeout=timeout,
    )
    response.raise_for_status()
    return parse_promo_detail_cards(response.json())


def sync_cards_cache(
    promo_ids: Iterable[str | int],
    *,
    cache_path: Path,
    priority_ids: Iterable[str | int] = (),
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
    now: datetime | None = None,
    max_per_run: int | None = None,
) -> dict[str, dict[str, Any]]:
    """Incrementally enrich and cache per-promo Galicia debit/credit card acceptance.

    - Fetches promo IDs missing from cache and refreshes entries older than TTL (7 days).
    - Prioritizes ``priority_ids`` (e.g. home-city promos) before nationwide promos.
    - Respects ``max_per_run`` (default 300; pass ``-1`` for unlimited, ``0`` to skip network).
    - Enforces >=0.3s delay between requests.
    """
    cfg = config or {}
    gal_cfg = cfg.get("galicia") or {}
    ttl_days = float(gal_cfg.get("cards_cache_ttl_days", DEFAULT_CARDS_TTL_DAYS))
    delay = max(
        0.3,
        float(gal_cfg.get("cards_request_delay_seconds", DEFAULT_CARDS_DELAY_SECONDS)),
    )
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    limit = (
        max_per_run
        if max_per_run is not None
        else int(gal_cfg.get("cards_max_per_run", DEFAULT_CARDS_MAX_PER_RUN))
    )

    current_time = now or datetime.now(timezone.utc)
    now_utc = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    )
    now_iso = now_utc.replace(microsecond=0).isoformat()
    ttl = timedelta(days=ttl_days)

    cache = load_cards_cache(cache_path)

    priority_set = {
        pid for raw in priority_ids if (pid := extract_numeric_promo_id(raw)) is not None
    }
    unique_ids: list[str] = []
    seen: set[str] = set()
    for raw in list(priority_ids) + list(promo_ids):
        pid = extract_numeric_promo_id(raw)
        if pid and pid not in seen:
            seen.add(pid)
            unique_ids.append(pid)

    missing_priority: list[str] = []
    missing_other: list[str] = []
    stale_priority: list[tuple[datetime, str]] = []
    stale_other: list[tuple[datetime, str]] = []

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    for pid in unique_ids:
        entry = cache.get(pid)
        if entry is None:
            if pid in priority_set:
                missing_priority.append(pid)
            else:
                missing_other.append(pid)
        elif not is_card_entry_fresh(entry, ttl, now_utc):
            ts = _parse_iso_ts(entry.get("fetched_at")) or epoch
            if pid in priority_set:
                stale_priority.append((ts, pid))
            else:
                stale_other.append((ts, pid))

    stale_priority.sort(key=lambda item: item[0])
    stale_other.sort(key=lambda item: item[0])

    queue = (
        missing_priority
        + missing_other
        + [pid for _, pid in stale_priority]
        + [pid for _, pid in stale_other]
    )

    if limit == 0 or not queue:
        return cache

    to_fetch = queue if limit < 0 else queue[:limit]
    logger.info(
        "Galicia cards cache: %d cached, %d pending (%d priority missing); fetching %d this run.",
        len(cache),
        len(queue),
        len(missing_priority),
        len(to_fetch),
    )

    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))
    updated_count = 0
    # Hard bounds so a slow or rate-limiting Galicia API never stalls the 30-min cron.
    budget_seconds = float(cfg.get("cards_time_budget_seconds", 150))
    max_consecutive_failures = int(cfg.get("cards_max_consecutive_failures", 5))
    started = time.monotonic()
    consecutive_failures = 0
    try:
        for idx, pid in enumerate(to_fetch):
            if time.monotonic() - started > budget_seconds:
                logger.warning("Galicia cards: time budget of %.0fs reached after %d promos; resuming next run.", budget_seconds, idx)
                break
            if consecutive_failures >= max_consecutive_failures:
                logger.warning("Galicia cards: %d consecutive failures; stopping until next run.", consecutive_failures)
                break
            if idx > 0:
                time.sleep(delay)
            try:
                cards = fetch_promo_cards(pid, session=client, timeout=timeout)
                consecutive_failures = 0
                if cards is not None:
                    cache[pid] = {
                        "debit": cards["debit"],
                        "credit": cards["credit"],
                        "premium": bool(cards.get("premium", False)),
                        "fetched_at": now_iso,
                    }
                    updated_count += 1
            except Exception as exc:
                consecutive_failures += 1
                logger.warning("Failed fetching Galicia cards for promo %s: %s", pid, exc)
    finally:
        if own_session:
            client.close()
        if updated_count > 0:
            save_cards_cache(cache_path, cache)
            logger.info(
                "Updated Galicia cards cache (%d fetched, %d total cached) at %s.",
                updated_count,
                len(cache),
                cache_path,
            )

    return cache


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
        discount_pct = extract_discount_pct(benefit)

        promos.append(
            Promo(
                id=promo_id,
                source="galicia",
                title=merchant,
                merchant=merchant,
                category=category or None,
                benefit=benefit,
                discount_pct=discount_pct,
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
