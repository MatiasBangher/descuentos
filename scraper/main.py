"""Orchestrator for fetching, merging, filtering, and persisting promotions."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from scraper import locations
from scraper.models import Promo, utc_now
from scraper.notify import notify
from scraper.sources import build_session, carrefour, galicia, modo

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("config.json")
NEW_WINDOW = timedelta(hours=24)

SourceFetcher = Callable[..., list[Promo]]

DEFAULT_SOURCES: dict[str, SourceFetcher] = {
    "modo": modo.fetch,
    "galicia": galicia.fetch,
    "carrefour": carrefour.fetch,
}


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load scraper configuration from JSON."""
    with config_path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _resolve_config_path(raw_path: str | Path, config_path: Path) -> Path:
    """Resolve a path from config.json relative to config_path's parent if needed."""
    path = Path(raw_path)
    if not path.is_absolute() and config_path.parent != Path("."):
        return config_path.parent / path
    return path


def load_previous_promos(output_path: Path) -> list[Promo]:
    """Load previously saved promotions if the output file exists and is valid."""
    if not output_path.exists():
        return []
    try:
        with output_path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        raw_promos = payload.get("promos") if isinstance(payload, dict) else []
        if not isinstance(raw_promos, list):
            return []
        return [
            Promo.from_dict(item)
            for item in raw_promos
            if isinstance(item, dict) and "id" in item
        ]
    except Exception as exc:
        logger.warning("Could not load previous promos from %s: %s", output_path, exc)
        return []


def _parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def is_expired(promo: Promo, today: date) -> bool:
    """Return True if promo has a valid_until date strictly before today."""
    if not promo.valid_until:
        return False
    try:
        expiry = date.fromisoformat(promo.valid_until[:10])
    except ValueError:
        return False
    return expiry < today


def is_within_new_window(first_seen: str, now: datetime) -> bool:
    """Return True if first_seen falls within the last 24 hours relative to now."""
    seen_dt = _parse_iso_datetime(first_seen)
    if seen_dt is None:
        return False
    age = now - seen_dt
    return timedelta(seconds=-60) <= age <= NEW_WINDOW


def merge_promos(
    previous: list[Promo],
    fetched_by_source: dict[str, list[Promo] | None],
    now: datetime,
) -> tuple[list[Promo], list[Promo], dict[str, int]]:
    """Merge freshly fetched promos with previous data.

    - Preserves ``first_seen`` for promos already seen before.
    - Retains previous promos for any source whose fetch failed (value is ``None``).
    - Drops expired promos (``valid_until < now.date()``).
    - Marks ``is_new`` when ``first_seen`` is within the last 24 hours.

    Returns ``(merged_promos, newly_discovered_promos, counts_by_source)``.
    """
    now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    now_iso = now_utc.replace(microsecond=0).isoformat()
    today = now_utc.date()

    previous_by_id: dict[str, Promo] = {promo.id: promo for promo in previous}
    previous_by_source: dict[str, list[Promo]] = {}
    for promo in previous:
        previous_by_source.setdefault(promo.source, []).append(promo)

    merged: list[Promo] = []
    newly_discovered: list[Promo] = []
    counts_by_source: dict[str, int] = {}
    seen_ids: set[str] = set()

    for source_name, fetched in fetched_by_source.items():
        candidates = previous_by_source.get(source_name, []) if fetched is None else fetched
        source_count = 0

        for promo in candidates:
            if promo.id in seen_ids:
                continue
            if is_expired(promo, today):
                continue

            seen_ids.add(promo.id)
            prev = previous_by_id.get(promo.id)
            first_seen = prev.first_seen if prev is not None else now_iso
            updated = replace(
                promo,
                first_seen=first_seen,
                is_new=is_within_new_window(first_seen, now_utc),
            )
            merged.append(updated)
            source_count += 1

            if prev is None:
                newly_discovered.append(updated)

        counts_by_source[source_name] = source_count

    merged.sort(
        key=lambda p: (
            -(p.discount_pct or 0),
            -(p.installments or 0),
            p.source,
            p.zone or "",
            p.merchant.lower(),
            p.id,
        )
    )
    return merged, newly_discovered, counts_by_source


def annotate_location_flags(
    promos: list[Promo],
    all_brand_keys: set[str],
) -> list[Promo]:
    """Annotate ``is_online`` and ``location_inferred`` using the physical store directory.

    - Galicia/MODO promos whose canonical brand key does not appear in any physical
      store in Argentina are marked ``is_online=True`` ("Online / todo el país").
    - MODO promos that match physical chains are marked ``location_inferred=True``.
    - Carrefour promos are zone-priced (``is_online=False``).
    """
    if not all_brand_keys:
        return promos

    annotated: list[Promo] = []
    for promo in promos:
        if promo.source in ("galicia", "modo"):
            brand_key = locations.canonical_brand_key(promo.merchant)
            has_physical = bool(brand_key and brand_key in all_brand_keys)
            annotated.append(
                replace(
                    promo,
                    is_online=not has_physical,
                    location_inferred=(promo.source == "modo" and has_physical),
                )
            )
        else:
            annotated.append(promo)
    return annotated


def attach_galicia_cards(
    promos: list[Promo],
    cards_cache: dict[str, dict[str, Any]],
) -> list[Promo]:
    """Attach cached Galicia debit/credit card acceptance metadata to Galicia promos."""
    if not cards_cache:
        return promos

    enriched: list[Promo] = []
    for promo in promos:
        if promo.source == "galicia":
            pid = galicia.extract_numeric_promo_id(promo.id)
            entry = cards_cache.get(pid) if pid else None
            if entry is not None:
                enriched.append(
                    replace(
                        promo,
                        cards={
                            "debit": list(entry.get("debit") or []),
                            "credit": list(entry.get("credit") or []),
                            "premium": bool(entry.get("premium", False)),
                        },
                    )
                )
                continue
        enriched.append(promo)
    return enriched


def _home_city_brand_keys(
    directory: dict[str, Any],
    location_config: dict[str, Any],
) -> set[str]:
    """Return canonical brand keys present in configured home cities."""
    keys: set[str] = set()
    provinces = directory.get("provinces") or {}
    for entry in location_config.get("home_cities") or []:
        prov = " ".join(str(entry.get("province") or "").split()).upper()
        city = " ".join(str(entry.get("city") or "").split()).upper()
        stores = provinces.get(prov, {}).get("cities", {}).get(city, [])
        for store in stores:
            bk = store.get("brand_key")
            if bk:
                keys.add(bk)
    return keys


def write_output(output_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write the output JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    tmp_path.replace(output_path)


def _content_unchanged(output_path: Path, payload: dict[str, Any]) -> bool:
    """True when promos, metadata, and source statuses match the existing file.

    ``generated_at`` is ignored so scheduled runs without real changes
    do not produce a new commit.
    """
    try:
        previous = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        previous.get("promos") == payload["promos"]
        and previous.get("sources") == payload["sources"]
        and previous.get("profile") == payload.get("profile")
        and previous.get("location") == payload.get("location")
    )


def _combine_carrefour_zones(
    zone_results: dict[str, carrefour.ZoneFetchResult],
    previous_carrefour: list[Promo],
) -> tuple[list[Promo], dict[str, dict[str, Any]], str | None]:
    """Combine per-zone Carrefour results, retaining previous promos for failed zones."""
    previous_by_zone: dict[str, list[Promo]] = {}
    for promo in previous_carrefour:
        if promo.zone:
            previous_by_zone.setdefault(promo.zone, []).append(promo)

    combined: list[Promo] = []
    zone_statuses: dict[str, dict[str, Any]] = {}
    failed_zones: list[str] = []

    for zone_id, result in zone_results.items():
        status_entry = dict(result.status)
        if result.promos is None:
            preserved = previous_by_zone.get(zone_id, [])
            combined.extend(preserved)
            status_entry["count"] = len(preserved)
            failed_zones.append(zone_id)
        else:
            combined.extend(result.promos)
            status_entry["count"] = len(result.promos)
        zone_statuses[zone_id] = status_entry

    source_error: str | None = None
    if failed_zones and len(failed_zones) == len(zone_results):
        source_error = f"All Carrefour zones failed ({', '.join(failed_zones)})"

    return combined, zone_statuses, source_error


def run(
    config_path: Path = DEFAULT_CONFIG_PATH,
    *,
    sources: dict[str, SourceFetcher] | None = None,
    now: datetime | None = None,
    enrich_locations: bool | None = None,
    enrich_galicia_cards: bool | None = None,
    cards_limit: int | None = None,
) -> dict[str, Any]:
    """Run all configured sources, enrich locations & cards, merge, notify, and write JSON."""
    config = load_config(config_path)
    output_path = _resolve_config_path(
        config.get("output_path", "docs/data/promos.json"),
        config_path,
    )
    places_dir = _resolve_config_path(
        config.get("places_dir", "docs/data/places"),
        config_path,
    )
    galicia_cfg = config.get("galicia") or {}
    cards_cache_path = _resolve_config_path(
        galicia_cfg.get("cards_cache_path", "docs/data/galicia_cards.json"),
        config_path,
    )

    active_sources = sources if sources is not None else DEFAULT_SOURCES
    do_locations = (sources is None) if enrich_locations is None else enrich_locations
    do_cards = (sources is None) if enrich_galicia_cards is None else enrich_galicia_cards

    current_time = now or utc_now()
    previous = load_previous_promos(output_path)

    fetched_by_source: dict[str, list[Promo] | None] = {}
    errors_by_source: dict[str, str | None] = {}
    carrefour_zones_meta: dict[str, dict[str, Any]] | None = None
    carrefour_default_zone: str | None = None

    directory: dict[str, Any] | None = None
    home_promo_ids: set[int] = set()
    places_status: dict[str, Any] | None = None

    session = build_session(config.get("user_agent"))
    try:
        for source_name, fetcher in active_sources.items():
            try:
                logger.info("Fetching source '%s'...", source_name)
                if source_name == "carrefour" and fetcher is carrefour.fetch:
                    zone_results, default_zone = carrefour.fetch_zones(
                        config=config,
                        session=session,
                    )
                    carrefour_default_zone = default_zone
                    prev_cf = [p for p in previous if p.source == "carrefour"]
                    items, zone_statuses, cf_error = _combine_carrefour_zones(
                        zone_results,
                        prev_cf,
                    )
                    carrefour_zones_meta = zone_statuses
                    fetched_by_source[source_name] = items
                    errors_by_source[source_name] = cf_error
                    logger.info(
                        "Source 'carrefour' returned %d promo(s) across %d zone(s).",
                        len(items),
                        len(zone_statuses),
                    )
                else:
                    items = fetcher(config=config, session=session)
                    fetched_by_source[source_name] = items
                    errors_by_source[source_name] = None
                    logger.info("Source '%s' returned %d promo(s).", source_name, len(items))
            except Exception as exc:
                logger.exception("Source '%s' failed: %s", source_name, exc)
                fetched_by_source[source_name] = None
                errors_by_source[source_name] = str(exc)

        if do_locations:
            try:
                directory = locations.fetch_store_directory(config=config, session=session)
                home_details, home_promo_ids = locations.fetch_home_city_details(
                    directory=directory,
                    places_dir=places_dir,
                    config=config,
                    session=session,
                    now=current_time,
                )
                locations.write_places_files(
                    places_dir=places_dir,
                    directory=directory,
                    home_details=home_details,
                    location_config=config.get("location"),
                    now=current_time,
                )
                places_status = {
                    "status": "ok",
                    "stores": directory.get("total_stores", 0),
                    "provinces": len(directory.get("provinces") or {}),
                    "home_cities": sorted(home_details.keys()),
                }
            except Exception as exc:
                logger.exception("Location directory enrichment failed: %s", exc)
                places_status = {"status": "error", "error": str(exc)}

        merged, newly_discovered, counts_by_source = merge_promos(
            previous=previous,
            fetched_by_source=fetched_by_source,
            now=current_time,
        )

        if directory is not None:
            merged = annotate_location_flags(merged, directory["all_brand_keys"])

        if do_cards:
            galicia_catalog_ids = [
                pid
                for p in merged
                if p.source == "galicia"
                and (pid := galicia.extract_numeric_promo_id(p.id)) is not None
            ]
            priority_ids: set[str] = {str(pid) for pid in home_promo_ids}
            if directory is not None:
                home_keys = _home_city_brand_keys(directory, config.get("location") or {})
                for p in merged:
                    if p.source == "galicia" and locations.canonical_brand_key(p.merchant) in home_keys:
                        pid = galicia.extract_numeric_promo_id(p.id)
                        if pid:
                            priority_ids.add(pid)
            cards_cache = galicia.sync_cards_cache(
                galicia_catalog_ids + [str(pid) for pid in home_promo_ids],
                cache_path=cards_cache_path,
                priority_ids=priority_ids,
                config=config,
                session=session,
                now=current_time,
                max_per_run=cards_limit,
            )
            merged = attach_galicia_cards(merged, cards_cache)
        elif cards_cache_path.exists():
            cards_cache = galicia.load_cards_cache(cards_cache_path)
            merged = attach_galicia_cards(merged, cards_cache)
    finally:
        session.close()

    notify(newly_discovered)

    source_statuses: dict[str, dict[str, Any]] = {}
    for source_name in active_sources:
        error_msg = errors_by_source.get(source_name)
        entry: dict[str, Any] = {
            "status": "error" if error_msg else "ok",
            "count": counts_by_source.get(source_name, 0),
            "error": error_msg,
        }
        if source_name == "carrefour" and carrefour_zones_meta is not None:
            zone_counts: dict[str, int] = {}
            for promo in merged:
                if promo.source == "carrefour" and promo.zone:
                    zone_counts[promo.zone] = zone_counts.get(promo.zone, 0) + 1
            for zone_id, zmeta in carrefour_zones_meta.items():
                zmeta["count"] = zone_counts.get(zone_id, 0)
            entry["default_zone"] = carrefour_default_zone
            entry["zones"] = carrefour_zones_meta
        if source_name == "galicia":
            with_cards = sum(1 for p in merged if p.source == "galicia" and p.cards is not None)
            entry["cards_enriched"] = with_cards
        source_statuses[source_name] = entry

    generated_at = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    ).replace(microsecond=0).isoformat()

    profile_cfg = config.get("profile") or {}
    loc_cfg = config.get("location") or {}
    location_meta: dict[str, Any] = {
        "default_province": " ".join(str(loc_cfg.get("default_province") or "CORRIENTES").split()).upper(),
        "default_city": " ".join(str(loc_cfg.get("default_city") or "CORRIENTES").split()).upper(),
        "province_to_carrefour_zone": dict(loc_cfg.get("province_to_carrefour_zone") or {}),
        "places_index": "data/places/index.json",
    }
    if places_status is not None:
        location_meta["places"] = places_status

    payload: dict[str, Any] = {
        "generated_at": generated_at,
        "profile": {
            "galicia_cards": list(profile_cfg.get("galicia_cards") or []),
        },
        "location": location_meta,
        "sources": source_statuses,
        "promos": [promo.to_dict() for promo in merged],
    }

    if _content_unchanged(output_path, payload):
        logger.info("No promo changes; leaving %s untouched.", output_path)
    else:
        write_output(output_path, payload)
    logger.info(
        "Wrote %d total promo(s) (%d newly discovered) to %s",
        len(merged),
        len(newly_discovered),
        output_path,
    )
    return payload


def main() -> None:
    """CLI entrypoint for ``python -m scraper.main``."""
    parser = argparse.ArgumentParser(description="Run the personal discount radar scraper.")
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to config.json (default: config.json)",
    )
    parser.add_argument(
        "--cards-limit",
        type=int,
        default=None,
        help="Override max Galicia promo card fetches for this run (-1 for unlimited, 0 to skip).",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    run(config_path=args.config, cards_limit=args.cards_limit)


if __name__ == "__main__":
    main()
