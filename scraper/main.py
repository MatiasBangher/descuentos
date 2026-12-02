"""Orchestrator for fetching, merging, filtering, and persisting promotions."""

from __future__ import annotations

import argparse
import json
import logging
import time
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from scraper import locations
from scraper.models import Promo, local_today, utc_now
from scraper.notify import notify
from scraper.sources import build_session, carrefour, galicia, modo

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("config.json")
NEW_WINDOW = timedelta(hours=24)
DEFAULT_SPLIT_THRESHOLD_BYTES = 4_000_000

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
    """Load previously saved promotions (including split Carrefour zone files if present)."""
    if not output_path.exists():
        return []
    try:
        with output_path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if not isinstance(payload, dict):
            return []

        promos: list[Promo] = []
        seen_ids: set[str] = set()

        def _extend(raw_items: Any) -> None:
            if not isinstance(raw_items, list):
                return
            for item in raw_items:
                if isinstance(item, dict) and "id" in item:
                    pid = str(item["id"])
                    if pid not in seen_ids:
                        seen_ids.add(pid)
                        promos.append(Promo.from_dict(item))

        _extend(payload.get("promos"))

        carrefour_files = payload.get("carrefour_files")
        if isinstance(carrefour_files, dict):
            docs_root = output_path.parent.parent  # docs/data/promos.json -> docs/
            for rel_path in carrefour_files.values():
                if not isinstance(rel_path, str):
                    continue
                zone_path = docs_root / rel_path
                if not zone_path.exists():
                    continue
                try:
                    zone_payload = json.loads(zone_path.read_text(encoding="utf-8"))
                    if isinstance(zone_payload, dict):
                        _extend(zone_payload.get("promos"))
                except (OSError, ValueError) as exc:
                    logger.warning("Could not load previous Carrefour zone file %s: %s", zone_path, exc)

        return promos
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
    """Return True if promo has a valid_until (or deal.ends) date strictly before today."""
    expiry_str = promo.valid_until
    if not expiry_str and isinstance(promo.deal, dict):
        expiry_str = promo.deal.get("ends")
    if not expiry_str:
        return False
    try:
        expiry = date.fromisoformat(str(expiry_str)[:10])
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
    - Ensures ``merchant_key`` and ``effective_pct`` are populated on all promos.

    Returns ``(merged_promos, newly_discovered_promos, counts_by_source)``.
    """
    now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    now_iso = now_utc.replace(microsecond=0).isoformat()
    today = local_today(now_utc)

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
            merchant_key = promo.merchant_key or locations.canonical_brand_key(promo.merchant) or None
            effective_pct = (
                promo.effective_pct if promo.effective_pct is not None else promo.discount_pct
            )
            updated = replace(
                promo,
                first_seen=first_seen,
                is_new=is_within_new_window(first_seen, now_utc),
                merchant_key=merchant_key,
                effective_pct=effective_pct,
            )
            merged.append(updated)
            source_count += 1

            if prev is None:
                newly_discovered.append(updated)

        counts_by_source[source_name] = source_count

    merged.sort(
        key=lambda p: (
            -(p.effective_pct or p.discount_pct or 0),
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
    - Carrefour promos keep their own ``is_online`` flag (e.g. "Exclusivo online").
    """
    if not all_brand_keys:
        return promos

    annotated: list[Promo] = []
    for promo in promos:
        if promo.source in ("galicia", "modo"):
            brand_key = promo.merchant_key or locations.canonical_brand_key(promo.merchant)
            has_physical = bool(brand_key and brand_key in all_brand_keys)
            annotated.append(
                replace(
                    promo,
                    merchant_key=brand_key or None,
                    is_online=not has_physical,
                    location_inferred=(promo.source == "modo" and has_physical),
                )
            )
        else:
            annotated.append(promo)
    return annotated


def _fresh_carrefour_snapshot(
    output_path: Path,
    config: dict[str, Any],
    now: datetime,
    force: bool,
) -> dict[str, Any] | None:
    """Return the previous Carrefour status block when it is recent enough to reuse."""
    refresh_hours = float((config.get("carrefour") or {}).get("refresh_hours", 3))
    if force or refresh_hours <= 0:
        return None
    try:
        payload = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = (payload.get("sources") or {}).get("carrefour") or {}
    fetched_at = _parse_iso_datetime(entry.get("fetched_at"))
    if entry.get("status") != "ok" or not entry.get("zones") or fetched_at is None:
        return None
    current = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    age_hours = (current - fetched_at).total_seconds() / 3600
    if age_hours < 0 or age_hours >= refresh_hours:
        return None
    return {**entry, "age_hours": age_hours, "refresh_hours": refresh_hours}


def carry_location_flags(promos: list[Promo], previous: list[Promo]) -> list[Promo]:
    """Reuse the last known location flags when the store directory is unavailable.

    Without this, a transient directory failure would reset every Galicia/MODO
    promo to ``is_online=False`` and empty the "Online" view.
    """
    previous_by_id = {p.id: p for p in previous}
    carried: list[Promo] = []
    for promo in promos:
        prev = previous_by_id.get(promo.id)
        if prev is not None and promo.source in ("galicia", "modo"):
            promo = replace(
                promo,
                is_online=prev.is_online,
                location_inferred=prev.location_inferred,
                merchant_key=promo.merchant_key or prev.merchant_key,
            )
        carried.append(promo)
    return carried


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


def _serialize_compact(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def write_output(output_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write the output JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    tmp_path.write_text(_serialize_compact(payload), encoding="utf-8")
    tmp_path.replace(output_path)


def _write_json_if_changed(path: Path, payload: dict[str, Any], *, ignore_keys: tuple[str, ...] = ("generated_at",)) -> bool:
    """Atomically write compact JSON only when non-ignored fields changed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                old_cmp = {k: v for k, v in existing.items() if k not in ignore_keys}
                new_cmp = {k: v for k, v in payload.items() if k not in ignore_keys}
                if old_cmp == new_cmp:
                    return False
        except (OSError, ValueError):
            pass
    write_output(path, payload)
    return True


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
        and previous.get("payment_methods") == payload.get("payment_methods")
        and previous.get("location") == payload.get("location")
        and previous.get("carrefour_files") == payload.get("carrefour_files")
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


def _write_carrefour_zone_files(
    split_dir: Path,
    output_path: Path,
    carrefour_promos: list[Promo],
    zone_statuses: dict[str, dict[str, Any]] | None,
    generated_at: str,
) -> dict[str, str]:
    """Write per-zone Carrefour promo JSON files and return web-relative ``carrefour_files`` map."""
    by_zone: dict[str, list[dict[str, Any]]] = {}
    for promo in carrefour_promos:
        if promo.zone:
            by_zone.setdefault(promo.zone, []).append(promo.to_dict())

    zone_ids = sorted(set(by_zone.keys()) | set((zone_statuses or {}).keys()))
    docs_root = output_path.parent.parent
    carrefour_files: dict[str, str] = {}

    for zone_id in zone_ids:
        zmeta = (zone_statuses or {}).get(zone_id) or {}
        zone_promos = by_zone.get(zone_id, [])
        zone_path = split_dir / f"{zone_id}.json"
        zone_payload = {
            "generated_at": generated_at,
            "zone": zone_id,
            "label": zmeta.get("label") or zone_id,
            "postal_code": zmeta.get("postal_code"),
            "store": zmeta.get("store"),
            "count": len(zone_promos),
            "promos": zone_promos,
        }
        _write_json_if_changed(zone_path, zone_payload)
        try:
            rel = zone_path.relative_to(docs_root).as_posix()
        except ValueError:
            rel = f"data/carrefour/{zone_id}.json"
        carrefour_files[zone_id] = rel

    return carrefour_files


def run(
    config_path: Path = DEFAULT_CONFIG_PATH,
    *,
    sources: dict[str, SourceFetcher] | None = None,
    now: datetime | None = None,
    enrich_locations: bool | None = None,
    enrich_galicia_cards: bool | None = None,
    cards_limit: int | None = None,
    force_carrefour: bool = False,
) -> dict[str, Any]:
    """Run all configured sources, enrich locations & cards, merge, notify, and write JSON."""
    run_t0 = time.monotonic()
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
    cf_cfg = config.get("carrefour") or {}
    carrefour_catalog_path = _resolve_config_path(
        cf_cfg.get("catalog_cache_path", "docs/data/carrefour_catalog.json"),
        config_path,
    )
    carrefour_split_dir = _resolve_config_path(
        cf_cfg.get("split_dir", "docs/data/carrefour"),
        config_path,
    )
    split_threshold = int(cf_cfg.get("split_threshold_bytes", DEFAULT_SPLIT_THRESHOLD_BYTES))

    active_sources = sources if sources is not None else DEFAULT_SOURCES
    do_locations = (sources is None) if enrich_locations is None else enrich_locations
    do_cards = (sources is None) if enrich_galicia_cards is None else enrich_galicia_cards

    current_time = now or utc_now()
    previous = load_previous_promos(output_path)

    fetched_by_source: dict[str, list[Promo] | None] = {}
    errors_by_source: dict[str, str | None] = {}
    carrefour_zones_meta: dict[str, dict[str, Any]] | None = None
    carrefour_default_zone: str | None = None
    carrefour_sku_count: int | None = None
    carrefour_snapshot_fetched_at: str | None = None
    timings: dict[str, float] = {}

    directory: dict[str, Any] | None = None
    home_promo_ids: set[int] = set()
    places_status: dict[str, Any] | None = None

    session = build_session(config.get("user_agent"))
    try:
        for source_name, fetcher in active_sources.items():
            src_t0 = time.monotonic()
            try:
                logger.info("Fetching source '%s'...", source_name)
                fresh = (
                    _fresh_carrefour_snapshot(output_path, config, current_time, force_carrefour)
                    if source_name == "carrefour" and fetcher is carrefour.fetch
                    else None
                )
                if fresh is not None:
                    # Prices change slowly; re-simulating ~300 requests every 30 min
                    # gets us throttled. Reuse the last snapshot until it is stale.
                    carrefour_zones_meta = fresh["zones"]
                    carrefour_snapshot_fetched_at = fresh["fetched_at"]
                    carrefour_default_zone = fresh.get("default_zone")
                    carrefour_sku_count = fresh.get("catalog_skus")
                    fetched_by_source[source_name] = [p for p in previous if p.source == "carrefour"]
                    errors_by_source[source_name] = None
                    timings[source_name] = round(time.monotonic() - src_t0, 2)
                    logger.info(
                        "Source 'carrefour' skipped: snapshot is %.1fh old (refresh every %sh).",
                        fresh["age_hours"],
                        fresh["refresh_hours"],
                    )
                elif source_name == "carrefour" and fetcher is carrefour.fetch:
                    zone_results, default_zone, sku_count = carrefour.fetch_zones(
                        config=config,
                        session=session,
                        catalog_cache_path=carrefour_catalog_path,
                        now=current_time,
                    )
                    carrefour_default_zone = default_zone
                    carrefour_sku_count = sku_count
                    prev_cf = [p for p in previous if p.source == "carrefour"]
                    items, zone_statuses, cf_error = _combine_carrefour_zones(
                        zone_results,
                        prev_cf,
                    )
                    carrefour_zones_meta = zone_statuses
                    fetched_by_source[source_name] = items
                    errors_by_source[source_name] = cf_error
                    timings[source_name] = round(time.monotonic() - src_t0, 2)
                    logger.info(
                        "Source 'carrefour' finished in %.1fs: %d promo(s) across %d zone(s) (%d catalog SKUs).",
                        timings[source_name],
                        len(items),
                        len(zone_statuses),
                        sku_count,
                    )
                else:
                    items = fetcher(config=config, session=session)
                    fetched_by_source[source_name] = items
                    errors_by_source[source_name] = None
                    timings[source_name] = round(time.monotonic() - src_t0, 2)
                    logger.info(
                        "Source '%s' finished in %.1fs: %d promo(s).",
                        source_name,
                        timings[source_name],
                        len(items),
                    )
            except Exception as exc:
                timings[source_name] = round(time.monotonic() - src_t0, 2)
                logger.exception("Source '%s' failed in %.1fs: %s", source_name, timings[source_name], exc)
                fetched_by_source[source_name] = None
                errors_by_source[source_name] = str(exc)

        if do_locations:
            loc_t0 = time.monotonic()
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
                timings["locations"] = round(time.monotonic() - loc_t0, 2)
                logger.info("Location directory enrichment finished in %.1fs.", timings["locations"])
            except Exception as exc:
                timings["locations"] = round(time.monotonic() - loc_t0, 2)
                logger.exception("Location directory enrichment failed in %.1fs: %s", timings["locations"], exc)
                places_status = {"status": "error", "error": str(exc)}

        merged, newly_discovered, counts_by_source = merge_promos(
            previous=previous,
            fetched_by_source=fetched_by_source,
            now=current_time,
        )

        if directory is not None:
            merged = annotate_location_flags(merged, directory["all_brand_keys"])
        else:
            merged = carry_location_flags(merged, previous)

        if do_cards:
            cards_t0 = time.monotonic()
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
            timings["galicia_cards"] = round(time.monotonic() - cards_t0, 2)
            logger.info("Galicia cards enrichment finished in %.1fs.", timings["galicia_cards"])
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
            zone_by_type: dict[str, dict[str, int]] = {}
            for promo in merged:
                if promo.source == "carrefour" and promo.zone:
                    zone_counts[promo.zone] = zone_counts.get(promo.zone, 0) + 1
                    zt = zone_by_type.setdefault(promo.zone, {})
                    zt[promo.promo_type] = zt.get(promo.promo_type, 0) + 1
            for zone_id, zmeta in carrefour_zones_meta.items():
                zmeta["count"] = zone_counts.get(zone_id, 0)
                zmeta["by_type"] = zone_by_type.get(zone_id, {})
            entry["default_zone"] = carrefour_default_zone
            if carrefour_sku_count is not None:
                entry["catalog_skus"] = carrefour_sku_count
            entry["zones"] = carrefour_zones_meta
            entry["fetched_at"] = (
                carrefour_snapshot_fetched_at
                or current_time.astimezone(timezone.utc).replace(microsecond=0).isoformat()
            )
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
            "payment_methods": list(profile_cfg.get("payment_methods") or []),
        },
        "payment_methods": list(config.get("payment_methods") or []),
        "location": location_meta,
        "sources": source_statuses,
        "carrefour_files": None,
        "promos": [promo.to_dict() for promo in merged],
    }

    # Keep promos.json under ~4 MB: split zone-priced Carrefour promos into
    # docs/data/carrefour/<zone>.json when the combined payload exceeds threshold.
    inline_size = len(_serialize_compact(payload).encode("utf-8"))
    zoned_carrefour = [p for p in merged if p.source == "carrefour" and p.zone]
    if inline_size > split_threshold and zoned_carrefour:
        carrefour_files = _write_carrefour_zone_files(
            split_dir=carrefour_split_dir,
            output_path=output_path,
            carrefour_promos=zoned_carrefour,
            zone_statuses=carrefour_zones_meta,
            generated_at=generated_at,
        )
        payload["carrefour_files"] = carrefour_files
        payload["promos"] = [
            promo.to_dict()
            for promo in merged
            if not (promo.source == "carrefour" and promo.zone)
        ]
        split_size = len(_serialize_compact(payload).encode("utf-8"))
        logger.info(
            "Inline promos.json was %.2f MB (> %.2f MB); split %d Carrefour promos across %d zone files -> promos.json is %.2f MB.",
            inline_size / 1_000_000,
            split_threshold / 1_000_000,
            len(zoned_carrefour),
            len(carrefour_files),
            split_size / 1_000_000,
        )

    if _content_unchanged(output_path, payload):
        logger.info("No promo changes; leaving %s untouched.", output_path)
    else:
        write_output(output_path, payload)

    total_elapsed = round(time.monotonic() - run_t0, 2)
    logger.info(
        "Run finished in %.1fs (timings=%s): %d total promo(s) (%d inline, %d newly discovered) -> %s",
        total_elapsed,
        timings,
        len(merged),
        len(payload["promos"]),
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
    parser.add_argument(
        "--force-carrefour",
        action="store_true",
        help="Re-simulate Carrefour prices even if the last snapshot is still fresh.",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    run(config_path=args.config, cards_limit=args.cards_limit, force_carrefour=args.force_carrefour)


if __name__ == "__main__":
    main()
