"""Location model, brand normalization/aliases, and Galicia store directory helpers."""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from scraper.sources import DEFAULT_TIMEOUT_SECONDS, build_session

logger = logging.getLogger(__name__)

STORES_DIRECTORY_URL = (
    "https://loyalty.bff.bancogalicia.com.ar"
    "/api/portal/personalizacion/v1/locales/fisicos"
)
STORE_DETAIL_URL = (
    "https://loyalty.bff.bancogalicia.com.ar"
    "/api/portal/personalizacion/v1/promociones/local/{store_id}"
)
GALICIA_HEADERS = {
    "Origin": "https://beneficios.galicia.ar",
    "Referer": "https://beneficios.galicia.ar/",
    "Accept": "application/json",
}

DEFAULT_DETAILS_TTL_HOURS = 24
DEFAULT_DETAILS_DELAY_SECONDS = 0.5

# Canonical alias groups (all normalized keys). When any name normalizes to one
# member of a group, all members are treated as equivalent chain keys.
BRAND_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("changomas", "hiperchangomas", "superchangomas"),
    ("dia", "superdia", "supermercadosdia"),
    ("laanonima", "supermercadoslaanonima"),
    ("farmaplus", "farmaciasfarmaplus"),
    ("coto", "cotosupermercados"),
    ("jumbo", "supermercadosjumbo"),
    (
        "carrefour",
        "hipercarrefour",
        "carrefourmarket",
        "carrefourexpress",
        "carrefourmaxi",
        "carrefouronline",
        "carrefourcomar",
        "supermercadoscarrefour",
    ),
    ("disco", "supermercadosdisco"),
    ("vea", "supermercadosvea"),
    ("makro", "mayoristamakro"),
    ("fravega", "fravegamobile"),
    ("simmons", "simmonstandil"),
    ("farmacity", "farmacitylook"),
)

_ALIAS_LOOKUP: dict[str, frozenset[str]] = {}
for _group in BRAND_ALIAS_GROUPS:
    _frozen = frozenset(_group)
    for _key in _group:
        _ALIAS_LOOKUP[_key] = _frozen

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def normalize_brand(name: str | None) -> str:
    """Normalize a brand or merchant name (lowercase, no accents/punctuation)."""
    if not name:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(name))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM_RE.sub("", stripped.lower())


def expand_brand_keys(name: str | None) -> set[str]:
    """Return normalized brand key plus all known alias keys for matching."""
    base = normalize_brand(name)
    if not base:
        return set()
    aliases = _ALIAS_LOOKUP.get(base)
    if aliases:
        return set(aliases)
    if "carrefour" in base:
        return set(_ALIAS_LOOKUP["carrefour"]) | {base}
    return {base}


def canonical_brand_key(name: str | None) -> str:
    """Return a single canonical brand key for indexing."""
    base = normalize_brand(name)
    if not base:
        return ""
    for group in BRAND_ALIAS_GROUPS:
        if base in group:
            return group[0]
    if "carrefour" in base:
        return "carrefour"
    return base


def slugify(text: str | None) -> str:
    """Convert province or city name into a safe lowercase filename slug."""
    if not text:
        return "unknown"
    decomposed = unicodedata.normalize("NFKD", str(text))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _SLUG_RE.sub("-", stripped.lower()).strip("-") or "unknown"


def city_detail_slug(province: str, city: str) -> str:
    """Stable filename slug for a cached home-city store detail file."""
    return f"{slugify(province)}--{slugify(city)}"


def _clean_place_name(value: Any) -> str:
    """Normalize whitespace and casing for province/city names."""
    return " ".join(str(value or "").split()).upper()


def _format_address(calle: Any, numero: Any, aclaracion: Any = None) -> str | None:
    """Build a human-readable street address string from Galicia store detail fields."""
    street = " ".join(str(calle or "").split())
    if not street:
        return None
    # Title-case ALL CAPS street names cleanly
    if street.isupper():
        street = street.title()
    parts = [street]
    num_str = str(numero).strip() if numero not in (None, "", 0, "0") else ""
    if num_str:
        parts.append(num_str)
    extra = " ".join(str(aclaracion or "").split())
    if extra:
        parts.append(f"({extra})")
    return " ".join(parts)


def parse_store_directory(raw: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    """Group Galicia physical stores by province and city.

    Returns a dictionary containing:
    - ``provinces``: mapping of province name -> ``{"slug", "store_count", "cities": {city: [stores]}}``
    - ``all_brand_keys``: set of all canonical brand keys present anywhere in the directory
    - ``total_stores``: total count of parsed stores
    """
    items = raw.get("data", {}).get("list", []) if isinstance(raw, dict) else raw

    provinces: dict[str, dict[str, Any]] = {}
    all_brand_keys: set[str] = set()
    seen_store_ids: set[int] = set()
    total_stores = 0

    for item in items or []:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        brand = " ".join(str(item.get("nombre") or "").split())
        province = _clean_place_name(item.get("provincia"))
        city = _clean_place_name(item.get("localidad"))
        if raw_id is None or not brand or not province or not city:
            continue

        try:
            store_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if store_id in seen_store_ids:
            continue
        seen_store_ids.add(store_id)

        brand_key = canonical_brand_key(brand)
        if not brand_key:
            continue

        category = " ".join(str(item.get("categoriaMarca") or "").split()) or None
        all_brand_keys.add(brand_key)
        total_stores += 1

        prov_entry = provinces.setdefault(
            province,
            {
                "province": province,
                "slug": slugify(province),
                "store_count": 0,
                "cities": {},
            },
        )
        prov_entry["store_count"] += 1
        prov_entry["cities"].setdefault(city, []).append(
            {
                "id": store_id,
                "brand": brand,
                "brand_key": brand_key,
                "category": category,
            }
        )

    # Sort cities and stores deterministically so JSON diffs stay minimal
    for prov_entry in provinces.values():
        sorted_cities: dict[str, list[dict[str, Any]]] = {}
        for city_name in sorted(prov_entry["cities"].keys()):
            stores = sorted(
                prov_entry["cities"][city_name],
                key=lambda s: (s["brand"].lower(), s["id"]),
            )
            sorted_cities[city_name] = stores
        prov_entry["cities"] = sorted_cities

    return {
        "provinces": dict(sorted(provinces.items())),
        "all_brand_keys": all_brand_keys,
        "total_stores": total_stores,
    }


def parse_store_detail(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Parse ``promociones/local/{storeId}`` payload into a compact store record."""
    data = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(data, dict):
        return None

    raw_id = data.get("idLocal")
    brand = " ".join(str(data.get("nombreMarca") or "").split())
    if raw_id is None or not brand:
        return None

    try:
        store_id = int(raw_id)
    except (TypeError, ValueError):
        return None

    address = _format_address(data.get("calle"), data.get("numero"), data.get("aclaracion"))
    promo_ids: list[int] = []
    promos_summary: list[dict[str, Any]] = []
    seen_pids: set[int] = set()

    for promo in data.get("promociones") or []:
        if not isinstance(promo, dict):
            continue
        pid = promo.get("id")
        if pid is None:
            continue
        try:
            pid_int = int(pid)
        except (TypeError, ValueError):
            continue
        if pid_int in seen_pids:
            continue
        seen_pids.add(pid_int)
        promo_ids.append(pid_int)
        promos_summary.append(
            {
                "id": pid_int,
                "benefit": " ".join(str(promo.get("leyendaAhorro") or "").split()),
                "days": " ".join(str(promo.get("leyendaDiasAplicacion") or "").split()) or None,
                "valid_until": promo.get("fechaHasta"),
                "pago_qr": bool(promo.get("pagoQR")),
            }
        )

    return {
        "id": store_id,
        "brand": brand,
        "brand_key": canonical_brand_key(brand),
        "address": address,
        "postal_code": str(data.get("codigoPostal") or "").strip() or None,
        "city": _clean_place_name(data.get("localidadNombre")),
        "province": _clean_place_name(data.get("provinciaNombre")),
        "promo_ids": promo_ids,
        "promos": promos_summary,
    }


def is_cache_fresh(path: Path, ttl: timedelta, now: datetime) -> bool:
    """Return True if JSON file exists and its ``generated_at`` is within ``ttl`` of ``now``."""
    if not path.exists():
        return False
    now_utc = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = payload.get("generated_at") if isinstance(payload, dict) else None
        if not ts:
            return False
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age = now_utc - parsed.astimezone(timezone.utc)
        return timedelta(seconds=-60) <= age < ttl
    except (OSError, ValueError, TypeError):
        return False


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

    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    tmp.replace(path)
    return True


def fetch_store_directory(
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch and parse all physical stores from Galicia's public directory."""
    cfg = config or {}
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))
    try:
        response = client.get(
            STORES_DIRECTORY_URL,
            headers=GALICIA_HEADERS,
            timeout=max(timeout, 30.0),
        )
        response.raise_for_status()
        parsed = parse_store_directory(response.json())
        logger.info(
            "Fetched Galicia store directory: %d stores across %d provinces.",
            parsed["total_stores"],
            len(parsed["provinces"]),
        )
        return parsed
    finally:
        if own_session:
            client.close()


def fetch_home_city_details(
    directory: dict[str, Any],
    places_dir: Path,
    *,
    config: dict[str, Any] | None = None,
    session: requests.Session | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], set[int]]:
    """Fetch or load cached store-level details (addresses + promos) for configured home cities.

    Returns ``(details_by_city_slug, discovered_promo_ids)``.
    """
    cfg = config or {}
    loc_cfg = cfg.get("location") or {}
    home_cities = list(loc_cfg.get("home_cities") or [])
    ttl_hours = float(loc_cfg.get("details_cache_ttl_hours", DEFAULT_DETAILS_TTL_HOURS))
    delay = max(0.5, float(loc_cfg.get("details_request_delay_seconds", DEFAULT_DETAILS_DELAY_SECONDS)))
    timeout = float(cfg.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    current_time = now or datetime.now(timezone.utc)
    now_iso = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    ).replace(microsecond=0).isoformat()

    details_dir = places_dir / "details"
    details_dir.mkdir(parents=True, exist_ok=True)
    ttl = timedelta(hours=ttl_hours)

    own_session = session is None
    client = session or build_session(cfg.get("user_agent"))

    results: dict[str, dict[str, Any]] = {}
    all_promo_ids: set[int] = set()

    try:
        for entry in home_cities:
            province = _clean_place_name(entry.get("province"))
            city = _clean_place_name(entry.get("city"))
            if not province or not city:
                continue

            slug = city_detail_slug(province, city)
            cache_file = details_dir / f"{slug}.json"

            if is_cache_fresh(cache_file, ttl, current_time):
                try:
                    cached = json.loads(cache_file.read_text(encoding="utf-8"))
                    results[slug] = cached
                    for store in cached.get("stores") or []:
                        for pid in store.get("promo_ids") or []:
                            all_promo_ids.add(int(pid))
                    logger.info(
                        "Using cached store details for %s, %s (%d stores).",
                        city,
                        province,
                        len(cached.get("stores") or []),
                    )
                    continue
                except (OSError, ValueError):
                    pass

            city_stores = (
                directory.get("provinces", {})
                .get(province, {})
                .get("cities", {})
                .get(city, [])
            )
            if not city_stores:
                logger.warning("No stores found in directory for home city %s, %s.", city, province)
                continue

            logger.info(
                "Fetching exact store details for %s, %s (%d stores)...",
                city,
                province,
                len(city_stores),
            )
            detailed_stores: list[dict[str, Any]] = []
            for idx, store in enumerate(city_stores):
                if idx > 0:
                    time.sleep(delay)
                sid = store["id"]
                try:
                    resp = client.get(
                        STORE_DETAIL_URL.format(store_id=sid),
                        headers=GALICIA_HEADERS,
                        timeout=timeout,
                    )
                    resp.raise_for_status()
                    parsed_detail = parse_store_detail(resp.json())
                    if parsed_detail:
                        detailed_stores.append(parsed_detail)
                        for pid in parsed_detail["promo_ids"]:
                            all_promo_ids.add(pid)
                except Exception as exc:
                    logger.warning("Failed fetching detail for store %s (%s): %s", sid, store["brand"], exc)

            city_payload = {
                "generated_at": now_iso,
                "province": province,
                "city": city,
                "slug": slug,
                "store_count": len(detailed_stores),
                "stores": detailed_stores,
            }
            _write_json_if_changed(cache_file, city_payload, ignore_keys=())
            results[slug] = city_payload
            logger.info(
                "Saved store details for %s, %s: %d stores, %d unique promo IDs.",
                city,
                province,
                len(detailed_stores),
                len({pid for s in detailed_stores for pid in s["promo_ids"]}),
            )

        return results, all_promo_ids
    finally:
        if own_session:
            client.close()


def write_places_files(
    places_dir: Path,
    directory: dict[str, Any],
    home_details: dict[str, dict[str, Any]],
    *,
    location_config: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Write ``places/index.json`` and per-province ``places/<slug>.json`` files."""
    current_time = now or datetime.now(timezone.utc)
    now_iso = (
        current_time.astimezone(timezone.utc)
        if current_time.tzinfo
        else current_time.replace(tzinfo=timezone.utc)
    ).replace(microsecond=0).isoformat()

    loc_cfg = location_config or {}
    places_dir.mkdir(parents=True, exist_ok=True)

    index_provinces: list[dict[str, Any]] = []
    home_slug_set = set(home_details.keys())

    for prov_name, prov_data in directory.get("provinces", {}).items():
        slug = prov_data["slug"]
        cities_map = prov_data["cities"]

        # Compact per-province file
        prov_payload = {
            "generated_at": now_iso,
            "province": prov_name,
            "slug": slug,
            "store_count": prov_data["store_count"],
            "cities": cities_map,
        }
        _write_json_if_changed(places_dir / f"{slug}.json", prov_payload)

        city_entries = [
            {
                "name": city_name,
                "store_count": len(stores),
                "detail_slug": (
                    city_detail_slug(prov_name, city_name)
                    if city_detail_slug(prov_name, city_name) in home_slug_set
                    else None
                ),
            }
            for city_name, stores in cities_map.items()
        ]
        index_provinces.append(
            {
                "name": prov_name,
                "slug": slug,
                "store_count": prov_data["store_count"],
                "cities": city_entries,
            }
        )

    index_payload = {
        "generated_at": now_iso,
        "default_province": _clean_place_name(loc_cfg.get("default_province") or "CORRIENTES"),
        "default_city": _clean_place_name(loc_cfg.get("default_city") or "CORRIENTES"),
        "province_to_carrefour_zone": dict(loc_cfg.get("province_to_carrefour_zone") or {}),
        "total_stores": directory.get("total_stores", 0),
        "provinces": index_provinces,
    }
    _write_json_if_changed(places_dir / "index.json", index_payload)
    return index_payload
