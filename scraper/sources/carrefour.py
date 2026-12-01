"""Carrefour Argentina VTEX catalog scraper."""

from __future__ import annotations

import time
from typing import Any

import requests

from scraper.models import Promo, utc_now_iso
from scraper.sources import (
    DEFAULT_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    build_session,
)

SEARCH_URL = "https://www.carrefour.com.ar/api/catalog_system/pub/products/search"
DEFAULT_WATCHLIST = ["cafe", "aceite", "leche", "yerba"]
PAGE_LIMIT = 50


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


def parse(
    raw: list[dict[str, Any]],
    *,
    fetched_at: str | None = None,
) -> list[Promo]:
    """Parse discounted available products from a Carrefour VTEX response."""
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

        promo_id = f"carrefour:{product_id}"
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
            )
        )

    return promos


def fetch(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> list[Promo]:
    """Fetch discounted Carrefour products across all configured watchlist terms."""
    cfg = config or {}
    watchlist = list(cfg.get("carrefour_watchlist") or DEFAULT_WATCHLIST)
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    delay = max(1.0, float(cfg.get("request_delay_seconds", DEFAULT_DELAY_SECONDS)))
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    raw_products: list[dict[str, Any]] = []
    try:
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

        return parse(raw_products)
    finally:
        if own_session:
            client.close()
