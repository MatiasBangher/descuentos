"""Zone-aware Carrefour Argentina VTEX scraper with category discovery and deal parsing.

Discovers discounted & promotional SKUs across supermarket categories (cached 12h in
``docs/data/carrefour_catalog.json``), resolves branch sellers via
``/api/checkout/pub/regions``, simulates real per-zone prices/stock/teasers via
``/api/checkout/pub/orderForms/simulation?sc=1``, and emits normalized ``Promo``
records with structured ``promo_type``, ``deal``, ``effective_pct``, ``price``, and
``list_price`` fields.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from scraper.models import Promo, local_today, utc_now, utc_now_iso
from scraper.sources import (
    DEFAULT_TIMEOUT_SECONDS,
    build_session,
)

logger = logging.getLogger(__name__)

CATEGORY_TREE_URL = "https://www.carrefour.com.ar/api/catalog_system/pub/category/tree/3"
SEARCH_URL = "https://www.carrefour.com.ar/api/catalog_system/pub/products/search"
REGIONS_URL = "https://www.carrefour.com.ar/api/checkout/pub/regions"
SIMULATION_URL = "https://www.carrefour.com.ar/api/checkout/pub/orderForms/simulation"
CARREFOUR_HOME_URL = "https://www.carrefour.com.ar/"

DEFAULT_WATCHLIST = ["cafe", "aceite", "leche", "yerba", "arroz", "fideos"]
DEFAULT_DEPARTMENTS = [
    "Almacén",
    "Bebidas",
    "Lácteos y productos frescos",
    "Desayuno y merienda",
    "Limpieza",
    "Perfumería y farmacia",
    "Congelados",
    "Mascotas",
    "Mundo Bebé",
]
DEFAULT_ZONES = [
    {"id": "corrientes", "label": "Corrientes", "postal_code": "3400"},
]

PAGE_LIMIT = 50
VTEX_MAX_TO = 2499
SIMULATION_CHUNK_SIZE = 50
DEFAULT_CATALOG_TTL_HOURS = 12
DEFAULT_CATALOG_MAX_SKUS = 2500
DEFAULT_CATALOG_DELAY_SECONDS = 0.35
DEFAULT_SIMULATION_DELAY_SECONDS = 0.35

# Nationwide sellers that VTEX includes in almost every Argentine region response.
NATIONWIDE_SELLERS = frozenset(
    {
        "carrefourar0042",  # Hiper Merlo
        "carrefourar0137",
        "carrefourar0167",  # Market Jujuy I
        "carrefourar0191",  # Market Mar del Plata II
        "carrefourar0216",  # Market Maipú
        "carrefourar0218",  # Market Hurlingham
        "carrefourar0258",  # Market Mosconi
        "carrefourar0899",  # Hogar & Electro
    }
)

_PROMO_TAG_ID_RE = re.compile(r"discount@price-([0-9a-f-]+)", re.IGNORECASE)
_COPIA_PREFIX_RE = re.compile(r"^(?:copia\s+de\s+)+", re.IGNORECASE)
_REG_TEASER_RE = re.compile(
    r"^(?:PROMO\s*-\s*)?(?P<label>.+?)-Reg-(?P<qty>\d+)-(?P<pct>\d+)(?:-(?P<validity>.*))?$",
    re.IGNORECASE,
)
_FALLBACK_MULTIBUY_RE = re.compile(r"\b(\d+)\s*x\s*(\d+)\b", re.IGNORECASE)
_FALLBACK_SECOND_UNIT_RE = re.compile(
    r"\b(?P<ord>2do|2da|3ro|3ra|4to|4ta)\s+al\s+(?P<pct>\d{1,3})\s*%",
    re.IGNORECASE,
)
_MAX_UNITS_RE = re.compile(
    r"\bm[aá]x\.?\s*(\d+)\s*(?:un(?:id(?:ad(?:es)?)?)?\.?)?",
    re.IGNORECASE,
)
_ONLINE_ONLY_RE = re.compile(r"\b(?:exclusivo|s[oó]lo)\s+online\b", re.IGNORECASE)
_LOYALTY_RE = re.compile(r"\b(?:mi\s*crf|mi\s+carrefour)\b", re.IGNORECASE)
_COMBINABLE_RE = re.compile(r"\bcombinable\b", re.IGNORECASE)
_IGUALES_RE = re.compile(r"\biguales\b", re.IGNORECASE)
_DATE_RANGE_RE = re.compile(
    r"(?<!\d)(?P<d1>\d{1,2})[./-](?P<m1>\d{1,2})(?:[./-](?P<y1>\d{2,4}))?"
    r"\s+al\s+"
    r"(?P<d2>\d{1,2})[./-](?P<m2>\d{1,2})(?:[./-](?P<y2>\d{2,4}))?(?!\d)",
    re.IGNORECASE,
)
_DATE_END_RE = re.compile(
    r"\bal\s+(?P<d2>\d{1,2})[./-](?P<m2>\d{1,2})(?:[./-](?P<y2>\d{2,4}))?(?!\d)",
    re.IGNORECASE,
)
_PCT_RE = re.compile(r"\b(\d{1,3})\s*%")
_TARJETA_CARREFOUR_RE = re.compile(r"tarjeta\s+carrefour", re.IGNORECASE)

_WEEKDAYS: tuple[tuple[str, str], ...] = (
    ("lunes", "Lunes"),
    ("martes", "Martes"),
    ("miercoles", "Miércoles"),
    ("jueves", "Jueves"),
    ("viernes", "Viernes"),
    ("sabado", "Sábado"),
    ("domingo", "Domingo"),
)

_ORDINAL_TO_QTY = {
    "2do": 2,
    "2da": 2,
    "3ro": 3,
    "3ra": 3,
    "4to": 4,
    "4ta": 4,
}


@dataclass
class ZoneFetchResult:
    """Per-zone Carrefour scrape outcome."""

    promos: list[Promo] | None
    status: dict[str, Any]


@dataclass
class ParsedTeaser:
    """Structured representation of a Carrefour ``PROMO-`` teaser."""

    promo_type: str  # "multibuy" | "second_unit" | "price_drop"
    deal: dict[str, Any] | None
    unit_discount_pct: int | None = None
    starts: str | None = None
    ends: str | None = None
    online_only: bool = False
    requires_loyalty: bool = False

    @property
    def is_multi_unit(self) -> bool:
        return self.promo_type in ("multibuy", "second_unit") and self.deal is not None


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _norm_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", _strip_accents(str(text)).lower()).strip()


def _format_ars(amount: float) -> str:
    """Format an Argentine peso price with dot thousand separators."""
    rounded = round(amount)
    return f"${rounded:,}".replace(",", ".")


def _cents_to_ars(cents: int) -> float | int:
    """Convert VTEX integer cents to a clean ARS numeric value."""
    value = round(cents / 100.0, 2)
    return int(value) if value.is_integer() else value


def _clean_price(value: Any) -> float | int | None:
    try:
        num = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    return int(num) if num.is_integer() else num


def _extract_category(categories: list[str] | None) -> str:
    """Extract a clean primary category from Carrefour's VTEX category paths."""
    if not categories:
        return "Supermercados"
    first = str(categories[0]).strip("/")
    if not first:
        return "Supermercados"
    segments = [segment.strip() for segment in first.split("/") if segment.strip()]
    return segments[0] if segments else "Supermercados"


def _extract_image(product: dict[str, Any]) -> str | None:
    """Safely extract the primary product image URL."""
    items = product.get("items") or []
    if not items or not isinstance(items[0], dict):
        return None
    images = items[0].get("images") or []
    if not images or not isinstance(images[0], dict):
        return None
    image_url = images[0].get("imageUrl")
    if isinstance(image_url, str) and image_url.startswith(("http://", "https://")):
        return image_url.strip()
    return None


def _extract_offer(product: dict[str, Any]) -> dict[str, Any] | None:
    """Safely extract the first seller's commercial offer."""
    items = product.get("items") or []
    if not items or not isinstance(items[0], dict):
        return None
    sellers = items[0].get("sellers") or []
    if not sellers or not isinstance(sellers[0], dict):
        return None
    offer = sellers[0].get("commertialOffer")
    return offer if isinstance(offer, dict) else None


def _get_field(obj: dict[str, Any], *names: str) -> Any:
    """Read a field supporting VTEX's ``<Field>k__BackingField`` serialization."""
    for name in names:
        if name in obj:
            return obj[name]
        backing = f"<{name}>k__BackingField"
        if backing in obj:
            return obj[backing]
    return None


def _strip_copia_prefix(name: str) -> str:
    """Normalize leading 'Copia de ' prefixes on duplicated Carrefour teasers."""
    return _COPIA_PREFIX_RE.sub("", " ".join(str(name or "").split())).strip()


def extract_offer_teasers(offer: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract deduplicated ``PROMO-`` and ``Tarjeta Carrefour`` teasers from a VTEX offer.

    Returns ``(promo_teasers, payment_teasers)``.
    """
    if not isinstance(offer, dict):
        return [], []

    raw_teasers: list[dict[str, Any]] = []
    for key in ("PromotionTeasers", "Teasers"):
        entries = offer.get(key)
        if isinstance(entries, list):
            raw_teasers.extend(t for t in entries if isinstance(t, dict))

    promo_teasers: list[dict[str, Any]] = []
    payment_teasers: list[dict[str, Any]] = []
    seen_promo_names: set[str] = set()
    seen_payment_names: set[str] = set()

    for teaser in raw_teasers:
        raw_name = _get_field(teaser, "Name", "name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        clean_name = _strip_copia_prefix(raw_name)
        if not clean_name:
            continue

        conditions = _get_field(teaser, "Conditions", "conditions")
        min_qty: int | None = None
        if isinstance(conditions, dict):
            raw_mq = _get_field(conditions, "MinimumQuantity", "minimumQuantity")
            try:
                mq_int = int(raw_mq)
                if mq_int > 0:
                    min_qty = mq_int
            except (TypeError, ValueError):
                pass

        effects = _get_field(teaser, "Effects", "effects")
        effects_pct: int | None = None
        if isinstance(effects, dict):
            params = _get_field(effects, "Parameters", "parameters") or []
            for param in params:
                if not isinstance(param, dict):
                    continue
                pname = str(_get_field(param, "Name", "name") or "").lower()
                if pname == "percentualdiscount":
                    try:
                        effects_pct = round(float(_get_field(param, "Value", "value")))
                    except (TypeError, ValueError):
                        pass

        norm_key = clean_name.lower()
        if _TARJETA_CARREFOUR_RE.search(clean_name):
            if norm_key not in seen_payment_names:
                seen_payment_names.add(norm_key)
                payment_teasers.append({"name": clean_name, "pct": effects_pct})
        elif norm_key.startswith("promo-"):
            if norm_key not in seen_promo_names:
                seen_promo_names.add(norm_key)
                promo_teasers.append({"name": clean_name, "min_qty": min_qty})

    return promo_teasers, payment_teasers


def _resolve_year(day: int, month: int, year_raw: str | None, ref: date) -> date | None:
    """Resolve a day/month (and optional 2- or 4-digit year) closest to ``ref``."""
    if year_raw:
        year = int(year_raw)
        if year < 100:
            year += 2000
        try:
            return date(year, month, day)
        except ValueError:
            return None

    candidates: list[date] = []
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            candidates.append(date(y, month, day))
        except ValueError:
            continue
    if not candidates:
        return None
    return min(candidates, key=lambda d: abs((d - ref).days))


def _parse_validity_dates(text: str | None, ref: date) -> tuple[str | None, str | None]:
    """Parse validity date ranges like '26/11 al 6/12' or 'Gigante25 al 1.12'."""
    if not text:
        return None, None

    range_match = _DATE_RANGE_RE.search(text)
    if range_match:
        d1, m1, y1 = int(range_match.group("d1")), int(range_match.group("m1")), range_match.group("y1")
        d2, m2, y2 = int(range_match.group("d2")), int(range_match.group("m2")), range_match.group("y2")
        end_dt = _resolve_year(d2, m2, y2, ref)
        if end_dt is None:
            return None, None
        if y1:
            start_dt = _resolve_year(d1, m1, y1, ref)
        else:
            start_year = end_dt.year - 1 if (m1, d1) > (m2, d2) else end_dt.year
            try:
                start_dt = date(start_year, m1, d1)
            except ValueError:
                start_dt = None
        return (start_dt.isoformat() if start_dt else None), end_dt.isoformat()

    end_match = _DATE_END_RE.search(text)
    if end_match:
        d2, m2, y2 = int(end_match.group("d2")), int(end_match.group("m2")), end_match.group("y2")
        end_dt = _resolve_year(d2, m2, y2, ref)
        if end_dt is not None:
            return None, end_dt.isoformat()

    return None, None


def _ordinal_for_qty(qty: int) -> str:
    if qty == 2:
        return "2do"
    if qty == 3:
        return "3ro"
    return f"{qty}to"


def parse_promo_teaser(
    name: str,
    *,
    min_qty: int | None = None,
    today: date | None = None,
) -> ParsedTeaser | None:
    """Parse a Carrefour ``PROMO-`` teaser string into a structured ``ParsedTeaser``.

    Handles ``PROMO-<label>-Reg-<qty>-<pct>-<validity>``, ``Copia de PROMO-...``
    variants, single-unit ``Reg-1-<pct>`` promos, and fallback ``3x2`` / ``2do al X%``
    strings.
    """
    clean = _strip_copia_prefix(name)
    if not clean:
        return None
    if _TARJETA_CARREFOUR_RE.search(clean):
        return None

    ref_date = today or local_today()
    reg_match = _REG_TEASER_RE.match(clean)

    label_part = reg_match.group("label").strip() if reg_match else clean
    validity_part = reg_match.group("validity") if reg_match else clean

    online_only = bool(_ONLINE_ONLY_RE.search(label_part))
    requires_loyalty = bool(_LOYALTY_RE.search(label_part))
    if _COMBINABLE_RE.search(label_part):
        combinable = True
    elif _IGUALES_RE.search(label_part):
        combinable = False
    else:
        combinable = False

    max_match = _MAX_UNITS_RE.search(label_part)
    max_units = int(max_match.group(1)) if max_match else None

    starts, ends = _parse_validity_dates(validity_part, ref_date)
    if starts is None and ends is None and reg_match:
        starts, ends = _parse_validity_dates(label_part, ref_date)

    qty: int | None = None
    pct: int | None = None
    explicit_pay: int | None = None

    if reg_match:
        qty = int(reg_match.group("qty"))
        pct = int(reg_match.group("pct"))
        # If label explicitly shows e.g. 5x3, honor explicit pay when matching qty
        mb_in_label = _FALLBACK_MULTIBUY_RE.search(label_part)
        if mb_in_label and int(mb_in_label.group(1)) == qty:
            candidate_pay = int(mb_in_label.group(2))
            if 1 <= candidate_pay < qty:
                explicit_pay = candidate_pay
    else:
        mb = _FALLBACK_MULTIBUY_RE.search(label_part)
        su = _FALLBACK_SECOND_UNIT_RE.search(label_part)
        if mb:
            buy_val, pay_val = int(mb.group(1)), int(mb.group(2))
            if buy_val >= 2 and 1 <= pay_val < buy_val:
                qty = buy_val
                explicit_pay = pay_val
                pct = 100
        elif su:
            qty = _ORDINAL_TO_QTY.get(su.group("ord").lower(), 2)
            pct = int(su.group("pct"))

    if qty is None or pct is None or pct <= 0 or pct > 100:
        return None

    if qty == 1:
        # Single-unit discount (e.g. PROMO-20% Off -Reg-1-20-...)
        return ParsedTeaser(
            promo_type="price_drop",
            deal=None,
            unit_discount_pct=pct,
            starts=starts,
            ends=ends,
            online_only=online_only,
            requires_loyalty=requires_loyalty,
        )

    if min_qty and min_qty >= 2 and qty < 2:
        qty = min_qty

    if pct == 100:
        pay = explicit_pay if explicit_pay is not None else (qty - 1)
        if pay <= 0 or pay >= qty:
            return None
        deal_label = f"{qty}x{pay}"
        deal = {
            "label": deal_label,
            "buy": qty,
            "pay": pay,
            "second_unit_pct": None,
            "max_units": max_units,
            "combinable": combinable,
            "online_only": online_only,
            "requires_loyalty": requires_loyalty,
            "starts": starts,
            "ends": ends,
        }
        return ParsedTeaser(
            promo_type="multibuy",
            deal=deal,
            unit_discount_pct=100,
            starts=starts,
            ends=ends,
            online_only=online_only,
            requires_loyalty=requires_loyalty,
        )

    deal_label = f"{_ordinal_for_qty(qty)} al {pct}%"
    deal = {
        "label": deal_label,
        "buy": qty,
        "pay": None,
        "second_unit_pct": pct,
        "max_units": max_units,
        "combinable": combinable,
        "online_only": online_only,
        "requires_loyalty": requires_loyalty,
        "starts": starts,
        "ends": ends,
    }
    return ParsedTeaser(
        promo_type="second_unit",
        deal=deal,
        unit_discount_pct=pct,
        starts=starts,
        ends=ends,
        online_only=online_only,
        requires_loyalty=requires_loyalty,
    )


def compute_effective_pct(
    price: float | None,
    list_price: float | None,
    deal: dict[str, Any] | None = None,
) -> int:
    """Compute real per-unit saving percentage (combining price drop then deal)."""
    price_ratio = 1.0
    if price is not None and list_price is not None and 0 < price < list_price:
        price_ratio = float(price) / float(list_price)

    deal_ratio = 1.0
    if isinstance(deal, dict):
        buy = int(deal.get("buy") or 0)
        pay = deal.get("pay")
        second_pct = deal.get("second_unit_pct")
        if buy >= 2 and pay is not None and 0 < int(pay) < buy:
            deal_ratio = int(pay) / float(buy)
        elif buy >= 2 and second_pct is not None and 0 < int(second_pct) <= 100:
            deal_ratio = 1.0 - (int(second_pct) / 100.0) / float(buy)

    saving = (1.0 - price_ratio * deal_ratio) * 100.0
    return max(0, min(100, round(saving)))


def is_deal_expired(deal: dict[str, Any] | None, today: date) -> bool:
    """Return True if ``deal`` has an ``ends`` date strictly before ``today``."""
    if not isinstance(deal, dict) or not deal.get("ends"):
        return False
    try:
        return date.fromisoformat(str(deal["ends"])[:10]) < today
    except ValueError:
        return False


def format_deal_benefit(
    deal: dict[str, Any],
    *,
    price_drop_pct: int | None = None,
) -> str:
    """Format a concise Spanish human-readable benefit string for a Carrefour deal."""
    parts: list[str] = [str(deal["label"])]
    if price_drop_pct and price_drop_pct > 0:
        parts.append(f"+{price_drop_pct}% OFF")
    if deal.get("max_units"):
        parts.append(f"máx. {int(deal['max_units'])} un.")
    if deal.get("requires_loyalty"):
        parts.append("Mi Carrefour")
    if deal.get("online_only"):
        parts.append("solo online")
    if deal.get("ends"):
        try:
            end_dt = date.fromisoformat(str(deal["ends"])[:10])
            parts.append(f"hasta {end_dt.day}/{end_dt.month}")
        except ValueError:
            pass
    return " · ".join(parts)


def parse_payment_teaser(
    name: str,
    *,
    effects_pct: int | None = None,
) -> dict[str, Any] | None:
    """Parse a store-wide ``Tarjeta Carrefour`` teaser into normalized fields."""
    clean = _strip_copia_prefix(name)
    if not _TARJETA_CARREFOUR_RE.search(clean):
        return None

    pct_match = _PCT_RE.search(clean)
    # Only trust a percentage printed in the promo name; product-level card deals
    # without one carry internal effect values (e.g. 80) that are not store-wide.
    pct = int(pct_match.group(1)) if pct_match else None
    if not pct or pct <= 0 or pct > 50:
        return None

    norm = _norm_text(clean)
    matched_days = [label for token, label in _WEEKDAYS if re.search(rf"\b{token}s?\b", norm)]
    if matched_days:
        days_str = " y ".join(matched_days) if len(matched_days) <= 2 else ", ".join(matched_days)
        days_lower = " y ".join(d.lower() for d in matched_days)
        benefit = f"{pct}% con Tarjeta Carrefour los {days_lower}"
        slug_days = "_" + "_".join(_strip_accents(d).lower() for d in matched_days)
    else:
        days_str = "Todos los días"
        benefit = f"{pct}% con Tarjeta Carrefour"
        slug_days = ""

    return {
        "key": f"tarjeta_carrefour_{pct}{slug_days}",
        "title": f"{pct}% con Tarjeta Carrefour" + (f" ({days_str})" if matched_days else ""),
        "pct": pct,
        "days": days_str,
        "benefit": benefit,
    }


def build_payment_method_promos(
    payment_teasers: list[dict[str, Any]],
    *,
    zone_id: str,
    zone_label: str,
    store: str | None = None,
    fetched_at: str | None = None,
) -> list[Promo]:
    """Build store-wide ``Tarjeta Carrefour`` ``payment_method`` promos for a zone."""
    timestamp = fetched_at or utc_now_iso()
    store_name = store or f"Carrefour {zone_label}"
    promos: list[Promo] = []
    seen_keys: set[str] = set()

    for entry in payment_teasers:
        parsed = parse_payment_teaser(
            str(entry.get("name") or ""),
            effects_pct=entry.get("pct"),
        )
        if not parsed or parsed["key"] in seen_keys:
            continue
        seen_keys.add(parsed["key"])

        promos.append(
            Promo(
                id=f"carrefour:{zone_id}:{parsed['key']}",
                source="carrefour",
                title=parsed["title"],
                merchant="Carrefour",
                category="Supermercados",
                benefit=parsed["benefit"],
                discount_pct=parsed["pct"],
                installments=None,
                payment_methods=["tarjeta_carrefour"],
                days=parsed["days"],
                valid_until=None,
                url=CARREFOUR_HOME_URL,
                image=None,
                first_seen=timestamp,
                zone=zone_id,
                store=store_name,
                promo_type="payment_method",
                deal=None,
                effective_pct=parsed["pct"],
                price=None,
                list_price=None,
                merchant_key="carrefour",
            )
        )

    return promos


def parse_category_tree(
    tree: list[dict[str, Any]],
    target_departments: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Select category paths ``C:/<dept>/<cat>/`` for configured supermarket departments."""
    targets = [_norm_text(name) for name in (target_departments or DEFAULT_DEPARTMENTS) if name]
    # Short root aliases so e.g. "Perfumería" matches "Perfumería y farmacia" and "Bebés" matches "Mundo Bebé"
    target_tokens: list[tuple[str, str]] = []
    for t in targets:
        root = t.rstrip("s") if len(t) >= 4 else t
        target_tokens.append((t, root))

    selected: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    for dept in tree or []:
        if not isinstance(dept, dict):
            continue
        dept_id = dept.get("id")
        dept_name = str(dept.get("name") or "").strip()
        if dept_id is None or not dept_name:
            continue
        norm_dept = _norm_text(dept_name)

        matched = any(
            norm_dept == t
            or t in norm_dept
            or norm_dept in t
            or (len(root) >= 4 and root in norm_dept)
            for t, root in target_tokens
        )
        if not matched:
            continue

        children = [c for c in (dept.get("children") or []) if isinstance(c, dict) and c.get("id") is not None]
        if not children:
            fq = f"C:/{dept_id}/"
            if fq not in seen_paths:
                seen_paths.add(fq)
                selected.append(
                    {
                        "dept_id": int(dept_id),
                        "dept_name": dept_name,
                        "cat_id": None,
                        "cat_name": dept_name,
                        "fq": fq,
                    }
                )
            continue

        for cat in children:
            cat_id = int(cat["id"])
            cat_name = str(cat.get("name") or dept_name).strip()
            fq = f"C:/{dept_id}/{cat_id}/"
            if fq not in seen_paths:
                seen_paths.add(fq)
                selected.append(
                    {
                        "dept_id": int(dept_id),
                        "dept_name": dept_name,
                        "cat_id": cat_id,
                        "cat_name": cat_name,
                        "fq": fq,
                    }
                )

    return selected


def parse_catalog_products(
    raw: list[dict[str, Any]],
    *,
    only_promotional: bool = False,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Extract SKU metadata & teasers keyed by SKU ``itemId`` from catalog search results.

    When ``only_promotional=True``, keeps only products that have either a catalog price
    drop (``Price < ListPrice``) or at least one ``PROMO-`` teaser.
    Returns ``(products_by_sku, observed_payment_teasers)``.
    """
    products_by_sku: dict[str, dict[str, Any]] = {}
    payment_teasers_by_key: dict[str, dict[str, Any]] = {}

    for product in raw:
        if not isinstance(product, dict):
            continue
        items = product.get("items") or []
        if not items or not isinstance(items[0], dict):
            continue

        sku_id = str(items[0].get("itemId") or "").strip()
        title = str(product.get("productName") or "").strip()
        link = str(product.get("link") or "").strip()
        if not sku_id or not title or not link:
            continue

        offer = _extract_offer(product) or {}
        promo_teasers, pay_teasers = extract_offer_teasers(offer)
        for pt in pay_teasers:
            payment_teasers_by_key.setdefault(pt["name"].lower(), pt)

        cat_price = _clean_price(offer.get("Price"))
        cat_list_price = _clean_price(offer.get("ListPrice"))
        has_price_drop = bool(
            cat_price is not None and cat_list_price is not None and cat_price < cat_list_price
        )
        has_promo_teaser = bool(promo_teasers)

        if only_promotional and not (has_price_drop or has_promo_teaser):
            continue

        if sku_id in products_by_sku:
            # Merge any additional teasers discovered under another category/query
            existing_names = {t["name"].lower() for t in products_by_sku[sku_id].get("teasers") or []}
            for teaser in promo_teasers:
                if teaser["name"].lower() not in existing_names:
                    products_by_sku[sku_id].setdefault("teasers", []).append(teaser)
                    existing_names.add(teaser["name"].lower())
            continue

        products_by_sku[sku_id] = {
            "sku_id": sku_id,
            "product_id": str(product.get("productId") or sku_id).strip(),
            "title": title,
            "category": _extract_category(product.get("categories")),
            "url": link,
            "image": _extract_image(product),
            "catalog_price": cat_price,
            "catalog_list_price": cat_list_price,
            "teasers": promo_teasers,
        }

    return products_by_sku, list(payment_teasers_by_key.values())


def parse_regions(raw: list[dict[str, Any]]) -> tuple[dict[str, str], str | None]:
    """Parse VTEX ``/api/checkout/pub/regions`` payload.

    Returns ``(sellers_by_id, local_branch_name)``. When ``raw`` is empty,
    returns ``({}, None)``.
    """
    if not isinstance(raw, list) or not raw:
        return {}, None

    sellers_by_id: dict[str, str] = {}
    local_candidates: list[str] = []

    for region in raw:
        if not isinstance(region, dict):
            continue
        for seller in region.get("sellers") or []:
            if not isinstance(seller, dict):
                continue
            seller_id = str(seller.get("id") or "").strip()
            seller_name = " ".join(str(seller.get("name") or "").split())
            if not seller_id or not seller_name:
                continue
            sellers_by_id[seller_id] = seller_name
            if seller_id not in NATIONWIDE_SELLERS and seller_name != seller_id:
                local_candidates.append(seller_name)

    local_branch: str | None = None
    if local_candidates:
        hiper = [name for name in local_candidates if name.lower().startswith("hiper")]
        local_branch = hiper[0] if hiper else local_candidates[0]

    return sellers_by_id, local_branch


def _extract_simulation_teasers(
    simulation: dict[str, Any],
) -> tuple[dict[str, str], dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Parse ``ratesAndBenefitsData`` from a VTEX checkout simulation payload.

    Returns ``(rbi_names_by_id, sku_teasers_by_sku, payment_teasers)``.
    """
    rb = simulation.get("ratesAndBenefitsData") or {}
    rbi_names_by_id: dict[str, str] = {}
    for rate in rb.get("rateAndBenefitsIdentifiers") or []:
        if isinstance(rate, dict) and rate.get("id") and rate.get("name"):
            rbi_names_by_id[str(rate["id"])] = _strip_copia_prefix(str(rate["name"]))

    sku_teasers_by_sku: dict[str, list[dict[str, Any]]] = {}
    payment_teasers_by_key: dict[str, dict[str, Any]] = {}

    for teaser in rb.get("teaser") or []:
        if not isinstance(teaser, dict):
            continue
        raw_name = _get_field(teaser, "name", "Name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        clean_name = _strip_copia_prefix(raw_name)

        conditions = _get_field(teaser, "conditions", "Conditions") or {}
        min_qty: int | None = None
        try:
            mq = int(_get_field(conditions, "minimumQuantity", "MinimumQuantity") or 0)
            if mq > 0:
                min_qty = mq
        except (TypeError, ValueError):
            pass

        effects = _get_field(teaser, "effects", "Effects") or {}
        effects_pct: int | None = None
        for param in _get_field(effects, "parameters", "Parameters") or []:
            if isinstance(param, dict) and str(_get_field(param, "name", "Name") or "").lower() == "percentualdiscount":
                try:
                    effects_pct = round(float(_get_field(param, "value", "Value")))
                except (TypeError, ValueError):
                    pass

        if _TARJETA_CARREFOUR_RE.search(clean_name):
            # Only store-wide card promos: skip ones restricted to specific SKUs
            # or requiring multiple units (e.g. product-level "2do al 80%").
            cond_names = {
                str(_get_field(p, "name", "Name") or "").lower()
                for p in _get_field(conditions, "parameters", "Parameters") or []
                if isinstance(p, dict)
            }
            if cond_names & {"skuidslist", "skuidlist", "productidslist", "collectionidslist"} or (
                min_qty and min_qty > 1
            ):
                continue
            payment_teasers_by_key.setdefault(
                clean_name.lower(),
                {"name": clean_name, "pct": effects_pct},
            )
            continue

        if not clean_name.lower().startswith("promo-"):
            continue

        for param in _get_field(conditions, "parameters", "Parameters") or []:
            if not isinstance(param, dict):
                continue
            pname = str(_get_field(param, "name", "Name") or "").lower()
            if pname in ("skuidslist", "skuidlist"):
                raw_skus = str(_get_field(param, "value", "Value") or "")
                for sku in raw_skus.split(","):
                    sku_clean = sku.strip()
                    if sku_clean:
                        sku_teasers_by_sku.setdefault(sku_clean, []).append(
                            {"name": clean_name, "min_qty": min_qty}
                        )

    return rbi_names_by_id, sku_teasers_by_sku, list(payment_teasers_by_key.values())


def parse_simulation(
    simulation: dict[str, Any],
    products_by_sku: dict[str, dict[str, Any]],
    *,
    zone_id: str,
    zone_label: str,
    sellers_by_id: dict[str, str] | None = None,
    default_store: str | None = None,
    fetched_at: str | None = None,
    today: date | None = None,
    payment_teasers_out: list[dict[str, Any]] | None = None,
) -> list[Promo]:
    """Parse zone-specific prices, stock, and deals from a VTEX checkout simulation payload."""
    if not isinstance(simulation, dict):
        return []

    timestamp = fetched_at or utc_now_iso()
    ref_today = today or local_today()
    sellers_map = sellers_by_id or {}

    rbi_names_by_id, sim_sku_teasers, sim_payment_teasers = _extract_simulation_teasers(simulation)
    if payment_teasers_out is not None:
        payment_teasers_out.extend(sim_payment_teasers)

    promos: list[Promo] = []
    seen_ids: set[str] = set()

    for item in simulation.get("items") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("availability") or "").lower() != "available":
            continue

        sku_id = str(item.get("id") or "").strip()
        meta = products_by_sku.get(sku_id)
        if not meta:
            continue

        try:
            list_cents = int(item.get("listPrice") or 0)
            price_cents = int(item.get("price") or 0)
            selling_raw = item.get("sellingPrice")
            selling_cents = int(selling_raw) if selling_raw is not None else price_cents
            unit_multiplier = float(item.get("unitMultiplier") or 1)
        except (TypeError, ValueError):
            continue

        # Weighed products (e.g. "x kg") report price/listPrice per measurement unit
        # but sellingPrice per sold step (unitMultiplier, e.g. 0.1 kg). Normalize so
        # we never compare $/kg against $/100 g (which produced fake 90% drops).
        if unit_multiplier > 0 and unit_multiplier != 1:
            selling_cents = round(selling_cents / unit_multiplier)

        if price_cents <= 0 or list_cents <= 0:
            continue

        # Inspect item priceTags to distinguish genuine single-unit price drops from
        # cart-triggered multi-unit deals (which fire only when multiple combinable SKUs
        # happen to share a 50-item simulation chunk).
        zone_teaser_candidates: list[dict[str, Any]] = list(sim_sku_teasers.get(sku_id) or [])
        multi_unit_tag_discount_cents = 0
        has_multi_unit_tag = False
        has_single_unit_tag = False
        single_unit_ends: str | None = None
        single_unit_online = False

        for tag in item.get("priceTags") or []:
            if not isinstance(tag, dict):
                continue
            tag_name = str(tag.get("name") or "")
            match = _PROMO_TAG_ID_RE.search(tag_name)
            rbi_name = rbi_names_by_id.get(match.group(1), "") if match else ""
            if not rbi_name:
                continue

            parsed_tag = parse_promo_teaser(rbi_name, today=ref_today)
            if parsed_tag and parsed_tag.is_multi_unit:
                has_multi_unit_tag = True
                zone_teaser_candidates.append({"name": rbi_name, "min_qty": None})
                try:
                    tag_val = int(tag.get("value") or 0)
                    if tag_val < 0:
                        multi_unit_tag_discount_cents += round(-tag_val / unit_multiplier) if unit_multiplier > 0 else -tag_val
                except (TypeError, ValueError):
                    pass
            else:
                has_single_unit_tag = True
                if parsed_tag and parsed_tag.promo_type == "price_drop":
                    if parsed_tag.ends and (single_unit_ends is None or parsed_tag.ends < single_unit_ends):
                        single_unit_ends = parsed_tag.ends
                    if parsed_tag.online_only:
                        single_unit_online = True

        # Reconstruct single-unit effective price without cart-triggered multibuy tags
        base_selling = selling_cents if selling_cents > 0 else price_cents
        if has_multi_unit_tag and not has_single_unit_tag:
            unit_price_cents = price_cents
        elif multi_unit_tag_discount_cents > 0:
            unit_price_cents = min(price_cents, base_selling + multi_unit_tag_discount_cents)
        else:
            unit_price_cents = min(price_cents, base_selling)

        if unit_price_cents <= 0:
            continue

        unit_price_ars = _cents_to_ars(unit_price_cents)
        list_price_ars = _cents_to_ars(list_cents)
        price_drop_pct = (
            round((1.0 - unit_price_cents / list_cents) * 100)
            if unit_price_cents < list_cents
            else 0
        )

        # Prefer zone-specific teasers when simulation exposed them, else fall back to catalog teasers
        raw_candidates = zone_teaser_candidates if zone_teaser_candidates else list(meta.get("teasers") or [])

        active_deals: list[ParsedTeaser] = []
        seen_deal_keys: set[tuple[Any, ...]] = set()
        for entry in raw_candidates:
            tname = entry.get("name") if isinstance(entry, dict) else str(entry)
            min_qty = entry.get("min_qty") if isinstance(entry, dict) else None
            parsed = parse_promo_teaser(str(tname or ""), min_qty=min_qty, today=ref_today)
            if not parsed or not parsed.is_multi_unit or not parsed.deal:
                continue
            if is_deal_expired(parsed.deal, ref_today):
                continue
            dedupe_key = (
                parsed.promo_type,
                parsed.deal["label"],
                parsed.deal["buy"],
                parsed.deal["pay"],
                parsed.deal["second_unit_pct"],
                parsed.deal["max_units"],
                parsed.deal["combinable"],
                parsed.deal["online_only"],
                parsed.deal["requires_loyalty"],
                parsed.deal["starts"],
                parsed.deal["ends"],
            )
            if dedupe_key in seen_deal_keys:
                continue
            seen_deal_keys.add(dedupe_key)
            active_deals.append(parsed)

        if not active_deals and price_drop_pct <= 0:
            continue

        promo_id = f"carrefour:{zone_id}:{sku_id}"
        if promo_id in seen_ids:
            continue
        seen_ids.add(promo_id)

        seller_id = str(item.get("seller") or "").strip()
        store = sellers_map.get(seller_id) or default_store or f"Carrefour {zone_label}"

        if active_deals:
            best = max(
                active_deals,
                key=lambda pt: (
                    compute_effective_pct(unit_price_ars, list_price_ars, pt.deal),
                    not bool(pt.deal and pt.deal.get("requires_loyalty")),
                    not bool(pt.deal and pt.deal.get("online_only")),
                    -int((pt.deal or {}).get("buy") or 99),
                ),
            )
            assert best.deal is not None
            eff_pct = compute_effective_pct(unit_price_ars, list_price_ars, best.deal)
            benefit = format_deal_benefit(
                best.deal,
                price_drop_pct=price_drop_pct if price_drop_pct > 0 else None,
            )
            promos.append(
                Promo(
                    id=promo_id,
                    source="carrefour",
                    title=meta["title"],
                    merchant="Carrefour",
                    category=meta["category"],
                    benefit=benefit,
                    discount_pct=eff_pct,
                    installments=None,
                    payment_methods=["Todos los medios"],
                    days=None,
                    valid_until=best.deal["ends"],
                    url=meta["url"],
                    image=meta["image"],
                    first_seen=timestamp,
                    zone=zone_id,
                    store=store,
                    is_online=bool(best.deal["online_only"]),
                    promo_type=best.promo_type,
                    deal=best.deal,
                    effective_pct=eff_pct,
                    price=unit_price_ars,
                    list_price=list_price_ars,
                    merchant_key="carrefour",
                )
            )
        else:
            benefit = f"{price_drop_pct}% OFF ({_format_ars(unit_price_ars)} vs {_format_ars(list_price_ars)})"
            if single_unit_online:
                benefit = f"{benefit} · solo online"
            promos.append(
                Promo(
                    id=promo_id,
                    source="carrefour",
                    title=meta["title"],
                    merchant="Carrefour",
                    category=meta["category"],
                    benefit=benefit,
                    discount_pct=price_drop_pct,
                    installments=None,
                    payment_methods=["Todos los medios"],
                    days=None,
                    valid_until=single_unit_ends,
                    url=meta["url"],
                    image=meta["image"],
                    first_seen=timestamp,
                    zone=zone_id,
                    store=store,
                    is_online=single_unit_online,
                    promo_type="price_drop",
                    deal=None,
                    effective_pct=price_drop_pct,
                    price=unit_price_ars,
                    list_price=list_price_ars,
                    merchant_key="carrefour",
                )
            )

    return promos


def parse(
    raw: list[dict[str, Any]],
    *,
    fetched_at: str | None = None,
    zone_id: str | None = None,
    store: str | None = None,
) -> list[Promo]:
    """Legacy catalog-only parser kept for offline catalog fixture tests."""
    timestamp = fetched_at or utc_now_iso()
    promos: list[Promo] = []
    seen_ids: set[str] = set()

    for product in raw:
        if not isinstance(product, dict):
            continue

        offer = _extract_offer(product)
        if not offer or not offer.get("IsAvailable"):
            continue

        try:
            price = float(offer.get("Price") or 0)
            list_price = float(offer.get("ListPrice") or 0)
        except (TypeError, ValueError):
            continue

        if price <= 0 or list_price <= 0 or price >= list_price:
            continue

        discount_pct = round((1.0 - price / list_price) * 100)
        if discount_pct <= 0:
            continue

        product_id = str(product.get("productId") or product.get("linkText") or "").strip()
        title = str(product.get("productName") or "").strip()
        link = str(product.get("link") or "").strip()
        if not product_id or not title or not link:
            continue

        promo_id = f"carrefour:{zone_id}:{product_id}" if zone_id else f"carrefour:{product_id}"
        if promo_id in seen_ids:
            continue
        seen_ids.add(promo_id)

        clean_price = _clean_price(price)
        clean_list = _clean_price(list_price)
        benefit = f"{discount_pct}% OFF ({_format_ars(price)} vs {_format_ars(list_price)})"

        promos.append(
            Promo(
                id=promo_id,
                source="carrefour",
                title=title,
                merchant="Carrefour",
                category=_extract_category(product.get("categories")),
                benefit=benefit,
                discount_pct=discount_pct,
                installments=None,
                payment_methods=["Todos los medios"],
                days=None,
                valid_until=None,
                url=link,
                image=_extract_image(product),
                first_seen=timestamp,
                zone=zone_id,
                store=store,
                promo_type="price_drop",
                deal=None,
                effective_pct=discount_pct,
                price=clean_price,
                list_price=clean_list,
                merchant_key="carrefour",
            )
        )

    return promos


def is_catalog_cache_fresh(path: Path, ttl: timedelta, now: datetime) -> bool:
    """Return True if ``carrefour_catalog.json`` exists and is within ``ttl`` of ``now``."""
    if not path.exists():
        return False
    now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = payload.get("generated_at") if isinstance(payload, dict) else None
        products = payload.get("products") if isinstance(payload, dict) else None
        if not ts or not isinstance(products, dict) or not products:
            return False
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age = now_utc - parsed.astimezone(timezone.utc)
        return timedelta(seconds=-60) <= age < ttl
    except (OSError, ValueError, TypeError):
        return False


def _parse_vtex_total(resources_header: str | None) -> int | None:
    """Parse total count from VTEX ``resources`` response header (e.g. ``'0-49/185'``)."""
    if not resources_header or "/" not in resources_header:
        return None
    try:
        return int(resources_header.rsplit("/", 1)[-1].strip())
    except ValueError:
        return None


def discover_catalog(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
    *,
    cache_path: Path | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Discover promotional Carrefour SKUs via watchlist + category tree with 12h caching.

    - Checks ``docs/data/carrefour_catalog.json`` first (12h TTL).
    - On cache miss/expiry:
      1. Queries watchlist terms first so watchlist SKUs are always included.
      2. Fetches ``/api/catalog_system/pub/category/tree/3`` and selects target
         supermarket departments/categories.
      3. Paginates categories breadth-first (round-robin pages of 50, respecting
         VTEX's ``_to <= 2499`` cap and ``resources`` total) until ``catalog_max_skus``
         (~2500) promotional SKUs are discovered or all categories are exhausted.
      4. Keeps only products with ``Price < ListPrice`` or a ``PROMO-`` teaser.
    """
    cfg = config or {}
    cf_cfg = cfg.get("carrefour") or {}
    watchlist = list(cf_cfg.get("watchlist") or cfg.get("carrefour_watchlist") or DEFAULT_WATCHLIST)
    departments = list(cf_cfg.get("departments") or DEFAULT_DEPARTMENTS)
    max_skus = int(cf_cfg.get("catalog_max_skus", DEFAULT_CATALOG_MAX_SKUS))
    ttl_hours = float(cf_cfg.get("catalog_cache_ttl_hours", DEFAULT_CATALOG_TTL_HOURS))
    delay = max(0.3, float(cf_cfg.get("catalog_request_delay_seconds", DEFAULT_CATALOG_DELAY_SECONDS)))
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))

    resolved_cache_path = cache_path or Path(cf_cfg.get("catalog_cache_path", "docs/data/carrefour_catalog.json"))
    current_time = now or utc_now()
    now_utc = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    )
    ttl = timedelta(hours=ttl_hours)

    if is_catalog_cache_fresh(resolved_cache_path, ttl, now_utc):
        cached = json.loads(resolved_cache_path.read_text(encoding="utf-8"))
        products = cached.get("products") or {}
        payment_teasers = cached.get("payment_teasers") or []
        logger.info(
            "Using fresh Carrefour catalog cache (%d SKUs, %d payment teaser(s)) from %s.",
            len(products),
            len(payment_teasers),
            resolved_cache_path,
        )
        return products, payment_teasers

    t0 = time.monotonic()
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    products_by_sku: dict[str, dict[str, Any]] = {}
    payment_teasers_by_key: dict[str, dict[str, Any]] = {}
    requests_made = 0

    def _merge_batch(batch: list[dict[str, Any]]) -> None:
        parsed_skus, pay_teasers = parse_catalog_products(batch, only_promotional=True)
        for pt in pay_teasers:
            payment_teasers_by_key.setdefault(pt["name"].lower(), pt)
        for sku_id, meta in parsed_skus.items():
            if sku_id in products_by_sku:
                existing_names = {t["name"].lower() for t in products_by_sku[sku_id].get("teasers") or []}
                for teaser in meta.get("teasers") or []:
                    if teaser["name"].lower() not in existing_names:
                        products_by_sku[sku_id].setdefault("teasers", []).append(teaser)
                        existing_names.add(teaser["name"].lower())
            elif len(products_by_sku) < max_skus:
                products_by_sku[sku_id] = meta

    try:
        # 1. Watchlist terms first (always included)
        for term in watchlist:
            if requests_made > 0:
                time.sleep(delay)
            try:
                resp = client.get(
                    SEARCH_URL,
                    params={"ft": term, "_from": 0, "_to": PAGE_LIMIT - 1},
                    headers={"Accept": "application/json"},
                    timeout=timeout,
                )
                requests_made += 1
                resp.raise_for_status()
                batch = resp.json()
                if isinstance(batch, list):
                    _merge_batch(batch)
            except Exception as exc:
                logger.warning("Carrefour watchlist term '%s' failed: %s", term, exc)

        # 2. Fetch category tree and select supermarket categories
        if requests_made > 0:
            time.sleep(delay)
        tree_resp = client.get(
            CATEGORY_TREE_URL,
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
        requests_made += 1
        tree_resp.raise_for_status()
        categories = parse_category_tree(tree_resp.json(), departments)
        logger.info(
            "Carrefour category tree selected %d categories across %d departments (watchlist seeded %d SKUs).",
            len(categories),
            len({c["dept_id"] for c in categories}),
            len(products_by_sku),
        )

        # 3. Breadth-first round-robin pagination across all categories so every
        # supermarket department gets balanced coverage before hitting max_skus.
        active_cursors: list[dict[str, Any]] = [
            {"fq": cat["fq"], "cat_name": cat["cat_name"], "offset": 0, "total": None}
            for cat in categories
        ]

        while active_cursors and len(products_by_sku) < max_skus:
            next_round: list[dict[str, Any]] = []
            for cursor in active_cursors:
                if len(products_by_sku) >= max_skus:
                    break
                start = cursor["offset"]
                end = min(start + PAGE_LIMIT - 1, VTEX_MAX_TO)
                if start > VTEX_MAX_TO:
                    continue

                if requests_made > 0:
                    time.sleep(delay)
                try:
                    resp = client.get(
                        SEARCH_URL,
                        params={"fq": cursor["fq"], "_from": start, "_to": end},
                        headers={"Accept": "application/json"},
                        timeout=timeout,
                    )
                    requests_made += 1
                    resp.raise_for_status()
                    batch = resp.json()
                except Exception as exc:
                    logger.warning(
                        "Carrefour category %s (%s) offset=%d failed: %s",
                        cursor["fq"],
                        cursor["cat_name"],
                        start,
                        exc,
                    )
                    continue

                if not isinstance(batch, list) or not batch:
                    continue

                _merge_batch(batch)

                total = _parse_vtex_total(resp.headers.get("resources"))
                next_offset = start + PAGE_LIMIT
                has_more = (
                    len(batch) >= PAGE_LIMIT
                    and next_offset <= VTEX_MAX_TO
                    and (total is None or next_offset < total)
                )
                if has_more:
                    cursor["offset"] = next_offset
                    cursor["total"] = total
                    next_round.append(cursor)

            active_cursors = next_round

        payment_teasers = list(payment_teasers_by_key.values())
        elapsed = time.monotonic() - t0
        logger.info(
            "Carrefour catalog discovery finished in %.1fs (%d requests): %d promotional SKUs, %d payment teaser(s).",
            elapsed,
            requests_made,
            len(products_by_sku),
            len(payment_teasers),
        )

        # Save cache atomically
        if products_by_sku:
            resolved_cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_payload = {
                "generated_at": now_utc.replace(microsecond=0).isoformat(),
                "sku_count": len(products_by_sku),
                "payment_teasers": payment_teasers,
                "products": products_by_sku,
            }
            tmp_path = resolved_cache_path.with_suffix(resolved_cache_path.suffix + ".tmp")
            with tmp_path.open("w", encoding="utf-8") as fh:
                json.dump(cache_payload, fh, ensure_ascii=False, separators=(",", ":"))
                fh.write("\n")
            tmp_path.replace(resolved_cache_path)

        return products_by_sku, payment_teasers
    finally:
        if own_session:
            client.close()


def get_configured_zones(config: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], str]:
    """Extract configured Carrefour zones and default zone id."""
    cfg = config or {}
    cf_cfg = cfg.get("carrefour") or {}
    zones = list(cf_cfg.get("zones") or DEFAULT_ZONES)
    default_zone = str(cf_cfg.get("default_zone") or (zones[0]["id"] if zones else "corrientes"))
    return zones, default_zone


def _simulate_single_zone(
    zone: dict[str, str],
    sku_ids: list[str],
    products_by_sku: dict[str, dict[str, Any]],
    catalog_payment_teasers: list[dict[str, Any]],
    *,
    sim_delay: float,
    timeout: float,
    ref_today: date,
    user_agent: str | None,
    shared_session: requests.Session | None = None,
) -> tuple[str, ZoneFetchResult]:
    """Resolve branch sellers and simulate prices/stock/deals for one Carrefour zone."""
    zone_t0 = time.monotonic()
    zone_id = str(zone["id"])
    zone_label = str(zone.get("label") or zone_id)
    postal_code = str(zone["postal_code"])

    own_session = shared_session is None
    client = shared_session or build_session(user_agent)
    try:
        time.sleep(sim_delay)
        reg_resp = client.get(
            REGIONS_URL,
            params={"country": "ARG", "postalCode": postal_code},
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
        reg_resp.raise_for_status()
        regions_payload = reg_resp.json()

        if not isinstance(regions_payload, list) or len(regions_payload) == 0:
            err = f"No regions returned for postal code {postal_code}"
            logger.warning("Carrefour zone '%s' (%s): %s", zone_id, postal_code, err)
            return zone_id, ZoneFetchResult(
                promos=None,
                status={
                    "status": "error",
                    "label": zone_label,
                    "postal_code": postal_code,
                    "store": None,
                    "count": 0,
                    "error": err,
                },
            )

        sellers_by_id, local_branch = parse_regions(regions_payload)
        zone_promos: list[Promo] = []
        seen_ids: set[str] = set()
        zone_payment_teasers: list[dict[str, Any]] = []

        for chunk_idx, start in enumerate(range(0, len(sku_ids), SIMULATION_CHUNK_SIZE)):
            time.sleep(sim_delay)
            chunk = sku_ids[start : start + SIMULATION_CHUNK_SIZE]
            sim_resp = client.post(
                SIMULATION_URL,
                params={"sc": "1"},
                json={
                    "items": [
                        {"id": sku, "quantity": 1, "seller": "1"}
                        for sku in chunk
                    ],
                    "country": "ARG",
                    "postalCode": postal_code,
                },
                headers={"Accept": "application/json"},
                timeout=timeout,
            )
            sim_resp.raise_for_status()
            sim_json = sim_resp.json()
            parsed_chunk = parse_simulation(
                sim_json,
                products_by_sku,
                zone_id=zone_id,
                zone_label=zone_label,
                sellers_by_id=sellers_by_id,
                default_store=local_branch,
                today=ref_today,
                payment_teasers_out=zone_payment_teasers,
            )
            for promo in parsed_chunk:
                if promo.id not in seen_ids:
                    seen_ids.add(promo.id)
                    zone_promos.append(promo)

            # Avoid spending ~70s simulating 50 chunks for zones with no local grocery branch
            if local_branch is None and chunk_idx == 0:
                avail_count = sum(
                    1
                    for it in (sim_json.get("items") or [])
                    if isinstance(it, dict) and str(it.get("availability") or "").lower() == "available"
                )
                if avail_count < 5:
                    logger.info(
                        "Carrefour zone '%s' (%s) has no local grocery seller (%d/50 available in probe); skipping remaining chunks.",
                        zone_id,
                        postal_code,
                        avail_count,
                    )
                    break

        # Emit store-wide Tarjeta Carrefour payment promos for this zone
        pay_teasers = zone_payment_teasers if zone_payment_teasers else catalog_payment_teasers
        for pay_promo in build_payment_method_promos(
            pay_teasers,
            zone_id=zone_id,
            zone_label=zone_label,
            store=local_branch,
        ):
            if pay_promo.id not in seen_ids:
                seen_ids.add(pay_promo.id)
                zone_promos.append(pay_promo)

        by_type: dict[str, int] = {}
        for promo in zone_promos:
            by_type[promo.promo_type] = by_type.get(promo.promo_type, 0) + 1

        logger.info(
            "Carrefour zone '%s' (%s, %s) in %.1fs: %d promo(s) %s.",
            zone_id,
            postal_code,
            local_branch or f"Carrefour {zone_label}",
            time.monotonic() - zone_t0,
            len(zone_promos),
            by_type,
        )
        return zone_id, ZoneFetchResult(
            promos=zone_promos,
            status={
                "status": "ok",
                "label": zone_label,
                "postal_code": postal_code,
                "store": local_branch,
                "count": len(zone_promos),
                "by_type": by_type,
                "error": None,
            },
        )
    except Exception as exc:
        logger.exception("Carrefour zone '%s' (%s) failed: %s", zone_id, postal_code, exc)
        return zone_id, ZoneFetchResult(
            promos=None,
            status={
                "status": "error",
                "label": zone_label,
                "postal_code": postal_code,
                "store": None,
                "count": 0,
                "error": str(exc),
            },
        )
    finally:
        if own_session:
            client.close()


def fetch_zones(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
    *,
    catalog_cache_path: Path | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, ZoneFetchResult], str, int]:
    """Discover promotional SKUs and simulate prices, stock & deals for every configured zone.

    Returns ``(results_by_zone_id, default_zone_id, discovered_sku_count)``.
    """
    cfg = config or {}
    cf_cfg = cfg.get("carrefour") or {}
    zones, default_zone = get_configured_zones(cfg)
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    sim_delay = max(
        0.3,
        float(cf_cfg.get("simulation_request_delay_seconds", DEFAULT_SIMULATION_DELAY_SECONDS)),
    )
    workers = max(1, min(4, int(cf_cfg.get("simulation_workers", 2))))
    current_time = now or utc_now()
    ref_today = local_today(current_time)

    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    try:
        products_by_sku, catalog_payment_teasers = discover_catalog(
            config=cfg,
            session=client,
            cache_path=catalog_cache_path,
            now=current_time,
        )
        sku_ids = list(products_by_sku.keys())

        results: dict[str, ZoneFetchResult] = {}
        # Use bounded parallelism with per-worker sessions when running live;
        # stay sequential when workers == 1 or a custom mock session was injected.
        if workers > 1 and len(zones) > 1 and (session is None or type(session) is requests.Session):
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [
                    pool.submit(
                        _simulate_single_zone,
                        zone,
                        sku_ids,
                        products_by_sku,
                        catalog_payment_teasers,
                        sim_delay=sim_delay,
                        timeout=timeout,
                        ref_today=ref_today,
                        user_agent=cfg.get("user_agent"),
                        shared_session=None,
                    )
                    for zone in zones
                ]
                for future in futures:
                    zone_id, res = future.result()
                    results[zone_id] = res
        else:
            for zone in zones:
                zone_id, res = _simulate_single_zone(
                    zone,
                    sku_ids,
                    products_by_sku,
                    catalog_payment_teasers,
                    sim_delay=sim_delay,
                    timeout=timeout,
                    ref_today=ref_today,
                    user_agent=cfg.get("user_agent"),
                    shared_session=client,
                )
                results[zone_id] = res

        return results, default_zone, len(sku_ids)
    finally:
        if own_session:
            client.close()


def fetch(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> list[Promo]:
    """Fetch discounted & deal Carrefour products across all configured zones."""
    zone_results, _, _ = fetch_zones(config=config, session=session)
    promos: list[Promo] = []
    for result in zone_results.values():
        if result.promos:
            promos.extend(result.promos)
    return promos
