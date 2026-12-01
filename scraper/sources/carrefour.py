"""Zone-aware Carrefour Argentina VTEX scraper.

Uses catalog search only to discover watchlist SKUs and product metadata, then
resolves branch sellers via ``/api/checkout/pub/regions`` and fetches real
per-zone price & stock via ``/api/checkout/pub/orderForms/simulation``.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import requests

from scraper.models import Promo, utc_now_iso
from scraper.sources import (
    DEFAULT_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    build_session,
)

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.carrefour.com.ar/api/catalog_system/pub/products/search"
REGIONS_URL = "https://www.carrefour.com.ar/api/checkout/pub/regions"
SIMULATION_URL = "https://www.carrefour.com.ar/api/checkout/pub/orderForms/simulation"

DEFAULT_WATCHLIST = ["cafe", "aceite", "leche", "yerba"]
DEFAULT_ZONES = [
    {"id": "corrientes", "label": "Corrientes", "postal_code": "3400"},
]
PAGE_LIMIT = 50
SIMULATION_CHUNK_SIZE = 50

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
_MULTIBUY_RE = re.compile(
    r"(2do\s+al\s+\d+\s*%|\b[234]\s*x\s*[123]\b)",
    re.IGNORECASE,
)


@dataclass
class ZoneFetchResult:
    """Per-zone Carrefour scrape outcome."""

    promos: list[Promo] | None
    status: dict[str, Any]


def _format_ars(amount: float) -> str:
    """Format an Argentine peso price with dot thousand separators."""
    rounded = round(amount)
    return f"${rounded:,}".replace(",", ".")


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


def parse_catalog_products(raw: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Extract SKU metadata keyed by SKU ``itemId`` from catalog search results."""
    products_by_sku: dict[str, dict[str, Any]] = {}

    for product in raw:
        if not isinstance(product, dict):
            continue
        items = product.get("items") or []
        if not items or not isinstance(items[0], dict):
            continue

        sku_id = str(items[0].get("itemId") or "").strip()
        title = str(product.get("productName") or "").strip()
        link = str(product.get("link") or "").strip()
        if not sku_id or not title or not link or sku_id in products_by_sku:
            continue

        offer = _extract_offer(product) or {}
        products_by_sku[sku_id] = {
            "sku_id": sku_id,
            "product_id": str(product.get("productId") or sku_id).strip(),
            "title": title,
            "category": _extract_category(product.get("categories")),
            "url": link,
            "image": _extract_image(product),
            "catalog_price": offer.get("Price"),
            "catalog_list_price": offer.get("ListPrice"),
        }

    return products_by_sku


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


def _extract_promo_teaser(
    item: dict[str, Any],
    benefit_names_by_id: dict[str, str],
) -> str | None:
    """Return a concise promo teaser (e.g. '2do al 50%' or 'Mi Carrefour') if present."""
    for tag in item.get("priceTags") or []:
        if not isinstance(tag, dict):
            continue
        match = _PROMO_TAG_ID_RE.search(str(tag.get("name") or ""))
        if not match:
            continue
        raw_name = benefit_names_by_id.get(match.group(1), "")
        if not raw_name:
            continue
        multibuy = _MULTIBUY_RE.search(raw_name)
        if multibuy:
            return multibuy.group(1).strip()
        if "mi crf" in raw_name.lower() or "mi carrefour" in raw_name.lower():
            return "Mi Carrefour"
    return None


def parse_simulation(
    simulation: dict[str, Any],
    products_by_sku: dict[str, dict[str, Any]],
    *,
    zone_id: str,
    zone_label: str,
    sellers_by_id: dict[str, str] | None = None,
    default_store: str | None = None,
    fetched_at: str | None = None,
) -> list[Promo]:
    """Parse zone-specific prices and stock from a VTEX checkout simulation payload."""
    if not isinstance(simulation, dict):
        return []

    timestamp = fetched_at or utc_now_iso()
    sellers_map = sellers_by_id or {}

    benefit_names_by_id: dict[str, str] = {}
    rates = (simulation.get("ratesAndBenefitsData") or {}).get("rateAndBenefitsIdentifiers") or []
    for rate in rates:
        if isinstance(rate, dict) and rate.get("id") and rate.get("name"):
            benefit_names_by_id[str(rate["id"])] = str(rate["name"])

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
        except (TypeError, ValueError):
            continue

        if price_cents <= 0 or list_cents <= 0:
            continue

        effective_cents = (
            min(price_cents, selling_cents)
            if selling_cents > 0
            else price_cents
        )
        if effective_cents <= 0 or effective_cents >= list_cents:
            continue

        list_ars = list_cents / 100.0
        effective_ars = effective_cents / 100.0
        discount_pct = round((1.0 - effective_ars / list_ars) * 100)
        if discount_pct <= 0:
            continue

        promo_id = f"carrefour:{zone_id}:{sku_id}"
        if promo_id in seen_ids:
            continue
        seen_ids.add(promo_id)

        seller_id = str(item.get("seller") or "").strip()
        store = sellers_map.get(seller_id) or default_store or f"Carrefour {zone_label}"

        teaser = _extract_promo_teaser(item, benefit_names_by_id)
        benefit = f"{discount_pct}% OFF ({_format_ars(effective_ars)} vs {_format_ars(list_ars)})"
        if teaser:
            benefit = f"{benefit} · {teaser}"

        promos.append(
            Promo(
                id=promo_id,
                source="carrefour",
                title=meta["title"],
                merchant="Carrefour",
                category=meta["category"],
                benefit=benefit,
                discount_pct=discount_pct,
                installments=None,
                payment_methods=["Todos los medios"],
                days=None,
                valid_until=None,
                url=meta["url"],
                image=meta["image"],
                first_seen=timestamp,
                zone=zone_id,
                store=store,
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
            )
        )

    return promos


def get_configured_zones(config: dict[str, Any] | None = None) -> tuple[list[dict[str, str]], str]:
    """Extract configured Carrefour zones and default zone id."""
    cfg = config or {}
    cf_cfg = cfg.get("carrefour") or {}
    zones = list(cf_cfg.get("zones") or DEFAULT_ZONES)
    default_zone = str(cf_cfg.get("default_zone") or (zones[0]["id"] if zones else "corrientes"))
    return zones, default_zone


def fetch_zones(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> tuple[dict[str, ZoneFetchResult], str]:
    """Discover watchlist SKUs and simulate prices & stock for every configured zone.

    Returns ``(results_by_zone_id, default_zone_id)``.
    """
    cfg = config or {}
    cf_cfg = cfg.get("carrefour") or {}
    watchlist = list(cf_cfg.get("watchlist") or cfg.get("carrefour_watchlist") or DEFAULT_WATCHLIST)
    zones, default_zone = get_configured_zones(cfg)
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    delay = max(1.0, float(cfg.get("request_delay_seconds", DEFAULT_DELAY_SECONDS)))
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    try:
        # 1. Discover watchlist products + SKU metadata via catalog search
        raw_products: list[dict[str, Any]] = []
        for index, term in enumerate(watchlist):
            if index > 0:
                time.sleep(delay)
            response = client.get(
                SEARCH_URL,
                params={"ft": term, "_from": 0, "_to": PAGE_LIMIT - 1},
                headers={"Accept": "application/json"},
                timeout=timeout,
            )
            response.raise_for_status()
            batch = response.json()
            if isinstance(batch, list):
                raw_products.extend(batch)

        products_by_sku = parse_catalog_products(raw_products)
        sku_ids = list(products_by_sku.keys())
        logger.info("Carrefour catalog discovered %d unique SKU(s).", len(sku_ids))

        # 2. Resolve regions & simulate SKU prices for each configured zone
        results: dict[str, ZoneFetchResult] = {}
        for zone in zones:
            zone_id = str(zone["id"])
            zone_label = str(zone.get("label") or zone_id)
            postal_code = str(zone["postal_code"])

            try:
                time.sleep(delay)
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
                    results[zone_id] = ZoneFetchResult(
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
                    continue

                sellers_by_id, local_branch = parse_regions(regions_payload)
                zone_promos: list[Promo] = []
                seen_ids: set[str] = set()

                for start in range(0, len(sku_ids), SIMULATION_CHUNK_SIZE):
                    time.sleep(delay)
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
                    parsed_chunk = parse_simulation(
                        sim_resp.json(),
                        products_by_sku,
                        zone_id=zone_id,
                        zone_label=zone_label,
                        sellers_by_id=sellers_by_id,
                        default_store=local_branch,
                    )
                    for promo in parsed_chunk:
                        if promo.id not in seen_ids:
                            seen_ids.add(promo.id)
                            zone_promos.append(promo)

                logger.info(
                    "Carrefour zone '%s' (%s, %s): %d discounted available promo(s).",
                    zone_id,
                    postal_code,
                    local_branch or f"Carrefour {zone_label}",
                    len(zone_promos),
                )
                results[zone_id] = ZoneFetchResult(
                    promos=zone_promos,
                    status={
                        "status": "ok",
                        "label": zone_label,
                        "postal_code": postal_code,
                        "store": local_branch,
                        "count": len(zone_promos),
                        "error": None,
                    },
                )
            except Exception as exc:
                logger.exception("Carrefour zone '%s' (%s) failed: %s", zone_id, postal_code, exc)
                results[zone_id] = ZoneFetchResult(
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

        return results, default_zone
    finally:
        if own_session:
            client.close()


def fetch(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> list[Promo]:
    """Fetch discounted Carrefour products across all configured zones."""
    zone_results, _ = fetch_zones(config=config, session=session)
    promos: list[Promo] = []
    for result in zone_results.values():
        if result.promos:
            promos.extend(result.promos)
    return promos
