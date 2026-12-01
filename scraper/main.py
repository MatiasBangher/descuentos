"""Orchestrator for fetching, merging, filtering, and persisting promotions."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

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
        return [Promo.from_dict(item) for item in raw_promos if isinstance(item, dict) and "id" in item]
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
            p.merchant.lower(),
            p.id,
        )
    )
    return merged, newly_discovered, counts_by_source


def write_output(output_path: Path, payload: dict[str, Any]) -> None:
    """Atomically write the output JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    tmp_path.replace(output_path)


def _content_unchanged(output_path: Path, payload: dict[str, Any]) -> bool:
    """True when promos and source statuses match the existing file.

    ``generated_at`` is ignored so scheduled runs without real changes
    do not produce a new commit.
    """
    try:
        previous = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return previous.get("promos") == payload["promos"] and previous.get(
        "sources"
    ) == payload["sources"]


def run(
    config_path: Path = DEFAULT_CONFIG_PATH,
    *,
    sources: dict[str, SourceFetcher] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run all configured sources, merge results, notify, and write promos.json."""
    config = load_config(config_path)
    output_path = Path(config.get("output_path", "docs/data/promos.json"))
    if not output_path.is_absolute() and config_path.parent != Path("."):
        output_path = config_path.parent / output_path

    active_sources = sources if sources is not None else DEFAULT_SOURCES
    current_time = now or utc_now()
    previous = load_previous_promos(output_path)

    fetched_by_source: dict[str, list[Promo] | None] = {}
    errors_by_source: dict[str, str | None] = {}

    session = build_session(config.get("user_agent"))
    try:
        for source_name, fetcher in active_sources.items():
            try:
                logger.info("Fetching source '%s'...", source_name)
                items = fetcher(config=config, session=session)
                fetched_by_source[source_name] = items
                errors_by_source[source_name] = None
                logger.info("Source '%s' returned %d promo(s).", source_name, len(items))
            except Exception as exc:
                logger.exception("Source '%s' failed: %s", source_name, exc)
                fetched_by_source[source_name] = None
                errors_by_source[source_name] = str(exc)
    finally:
        session.close()

    merged, newly_discovered, counts_by_source = merge_promos(
        previous=previous,
        fetched_by_source=fetched_by_source,
        now=current_time,
    )

    notify(newly_discovered)

    source_statuses: dict[str, dict[str, Any]] = {}
    for source_name in active_sources:
        error_msg = errors_by_source.get(source_name)
        source_statuses[source_name] = {
            "status": "error" if error_msg else "ok",
            "count": counts_by_source.get(source_name, 0),
            "error": error_msg,
        }

    generated_at = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    ).replace(microsecond=0).isoformat()

    payload: dict[str, Any] = {
        "generated_at": generated_at,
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
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    run(config_path=args.config)


if __name__ == "__main__":
    main()
