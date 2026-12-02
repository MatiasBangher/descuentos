"""Unit tests for zone-aware Carrefour, unified locations, and Galicia card enrichment."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from scraper import locations, main as scraper_main
from scraper.models import Promo
from scraper.sources import carrefour, galicia

FIXTURES = Path(__file__).parent / "fixtures"


# ---------------------------------------------------------------------------
# Carrefour zone-aware regions & checkout simulation
# ---------------------------------------------------------------------------


def test_carrefour_parse_regions_picks_local_hiper() -> None:
    raw = json.loads((FIXTURES / "carrefour_regions_sample.json").read_text(encoding="utf-8"))
    sellers_by_id, local_branch = carrefour.parse_regions(raw)

    assert local_branch == "Hiper Corrientes"
    assert sellers_by_id["carrefourar0159"] == "Hiper Corrientes"
    assert sellers_by_id["carrefourar0899"] == "Hogar & Electro"
    assert carrefour.parse_regions([]) == ({}, None)


def test_carrefour_parse_simulation_converts_cents_skips_unavailable_and_adds_teaser() -> None:
    sim = json.loads((FIXTURES / "carrefour_simulation_sample.json").read_text(encoding="utf-8"))
    products_by_sku = {
        "279678": {
            "sku_id": "279678",
            "product_id": "279678",
            "title": "Café Instantáneo Nescafé Dolca 125g",
            "category": "Desayuno y merienda",
            "url": "https://www.carrefour.com.ar/cafe-dolca/p",
            "image": "https://cdn.example.com/dolca.jpg",
        },
        "88485": {
            "sku_id": "88485",
            "product_id": "88485",
            "title": "Yerba Mate Playadito 500g",
            "category": "Desayuno y merienda",
            "url": "https://www.carrefour.com.ar/yerba-playadito/p",
            "image": "https://cdn.example.com/yerba.jpg",
        },
        "999001": {
            "sku_id": "999001",
            "product_id": "999001",
            "title": "Producto sin descuento",
            "category": "Almacén",
            "url": "https://www.carrefour.com.ar/sin-desc/p",
            "image": None,
        },
        "3163": {
            "sku_id": "3163",
            "product_id": "3163",
            "title": "Yerba Amanda 500g",
            "category": "Desayuno y merienda",
            "url": "https://www.carrefour.com.ar/amanda/p",
            "image": None,
        },
    }

    promos = carrefour.parse_simulation(
        sim,
        products_by_sku,
        zone_id="corrientes",
        zone_label="Corrientes",
        default_store="Hiper Corrientes",
        fetched_at="2026-12-01T12:00:00+00:00",
    )

    # 999001 has no discount; 3163 is withoutStock -> only 2 promos kept
    assert len(promos) == 2

    cafe = promos[0]
    assert cafe.id == "carrefour:corrientes:279678"
    assert cafe.zone == "corrientes"
    assert cafe.store == "Hiper Corrientes"
    assert cafe.discount_pct == 35
    assert cafe.benefit == "35% OFF ($4.030 vs $6.200)"

    yerba = promos[1]
    assert yerba.id == "carrefour:corrientes:88485"
    assert yerba.zone == "corrientes"
    assert yerba.store == "Hiper Corrientes"
    # Multi-unit 2do al 50% deal: effective_pct = 25, structured deal & price fields
    assert yerba.promo_type == "second_unit"
    assert yerba.effective_pct == 25
    assert yerba.discount_pct == 25
    assert yerba.benefit == "2do al 50%"
    assert yerba.deal is not None and yerba.deal["label"] == "2do al 50%"
    assert yerba.price == 3289
    assert yerba.list_price == 3289
    assert yerba.merchant_key == "carrefour"


# ---------------------------------------------------------------------------
# Brand normalization, aliases, Galicia store directory & details cache
# ---------------------------------------------------------------------------


def test_brand_normalization_and_aliases() -> None:
    assert locations.canonical_brand_key("ChangoMás") == "changomas"
    assert locations.canonical_brand_key("Changomas") == "changomas"
    assert locations.canonical_brand_key("HiperChangomas") == "changomas"
    assert locations.canonical_brand_key("La Anónima") == "laanonima"
    assert locations.canonical_brand_key("Supermercados La Anonima") == "laanonima"
    assert "hiperchangomas" in locations.expand_brand_keys("ChangoMás")


def test_parse_store_directory_and_write_places_files(tmp_path: Path) -> None:
    raw = json.loads((FIXTURES / "galicia_stores_sample.json").read_text(encoding="utf-8"))
    directory = locations.parse_store_directory(raw)

    assert directory["total_stores"] == 6
    assert set(directory["provinces"].keys()) == {"CAPITAL FEDERAL", "CHACO", "CORRIENTES"}
    corrientes_stores = directory["provinces"]["CORRIENTES"]["cities"]["CORRIENTES"]
    assert len(corrientes_stores) == 4
    assert {"changomas", "freddo", "laanonima"} <= directory["all_brand_keys"]

    index = locations.write_places_files(
        tmp_path,
        directory,
        home_details={"corrientes--corrientes": {"stores": []}},
        location_config={
            "default_province": "CORRIENTES",
            "default_city": "CORRIENTES",
            "province_to_carrefour_zone": {"CORRIENTES": "corrientes", "CHACO": "resistencia"},
        },
        now=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc),
    )

    assert index["total_stores"] == 6
    assert (tmp_path / "index.json").exists()
    assert (tmp_path / "corrientes.json").exists()
    assert (tmp_path / "chaco.json").exists()

    corrientes_prov = next(p for p in index["provinces"] if p["name"] == "CORRIENTES")
    corrientes_city = corrientes_prov["cities"][0]
    assert corrientes_city["detail_slug"] == "corrientes--corrientes"


def test_parse_store_detail_formats_address_and_promos() -> None:
    raw = json.loads((FIXTURES / "galicia_store_detail_sample.json").read_text(encoding="utf-8"))
    detail = locations.parse_store_detail(raw)

    assert detail is not None
    assert detail["id"] == 1003
    assert detail["brand"] == "Freddo"
    assert detail["brand_key"] == "freddo"
    assert detail["address"] == "San Juan 855"
    assert detail["postal_code"] == "3400"
    assert detail["promo_ids"] == [191348, 191349]
    assert len(detail["promos"]) == 2


def test_details_cache_freshness_24h_ttl(tmp_path: Path) -> None:
    now = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    cache_file = tmp_path / "corrientes--corrientes.json"

    assert not locations.is_cache_fresh(cache_file, timedelta(hours=24), now)

    cache_file.write_text(
        json.dumps({"generated_at": (now - timedelta(hours=6)).isoformat()}),
        encoding="utf-8",
    )
    assert locations.is_cache_fresh(cache_file, timedelta(hours=24), now)

    cache_file.write_text(
        json.dumps({"generated_at": (now - timedelta(hours=25)).isoformat()}),
        encoding="utf-8",
    )
    assert not locations.is_cache_fresh(cache_file, timedelta(hours=24), now)


def test_annotate_location_flags_online_vs_physical_and_modo_inferred() -> None:
    all_brand_keys = {"changomas", "freddo", "laanonima"}
    promos = [
        Promo(
            id="modo:changomas",
            source="modo",
            title="20% en ChangoMás",
            merchant="ChangoMás",
            category="Supermercados",
            benefit="20%",
            discount_pct=20,
            installments=None,
            payment_methods=["MODO"],
            days=None,
            valid_until=None,
            url="https://www.modo.com.ar/promos/changomas",
            image=None,
            first_seen="2026-12-01T12:00:00+00:00",
        ),
        Promo(
            id="modo:online-shop",
            source="modo",
            title="10% en Tienda Online X",
            merchant="Tienda Online X",
            category="Online",
            benefit="10%",
            discount_pct=10,
            installments=None,
            payment_methods=["MODO"],
            days=None,
            valid_until=None,
            url="https://www.modo.com.ar/promos/online-x",
            image=None,
            first_seen="2026-12-01T12:00:00+00:00",
        ),
        Promo(
            id="galicia:191348",
            source="galicia",
            title="Freddo",
            merchant="Freddo",
            category="Gastronomía",
            benefit="20%",
            discount_pct=20,
            installments=None,
            payment_methods=["Galicia"],
            days=None,
            valid_until=None,
            url="https://www.galicia.ar/personas/buscador-de-promociones",
            image=None,
            first_seen="2026-12-01T12:00:00+00:00",
        ),
        Promo(
            id="galicia:900001",
            source="galicia",
            title="Tienda Virtual",
            merchant="Tienda Virtual",
            category="Online",
            benefit="15%",
            discount_pct=15,
            installments=None,
            payment_methods=["Galicia"],
            days=None,
            valid_until=None,
            url="https://www.galicia.ar/personas/buscador-de-promociones",
            image=None,
            first_seen="2026-12-01T12:00:00+00:00",
        ),
    ]

    annotated = scraper_main.annotate_location_flags(promos, all_brand_keys)
    by_id = {p.id: p for p in annotated}

    assert by_id["modo:changomas"].is_online is False
    assert by_id["modo:changomas"].location_inferred is True

    assert by_id["modo:online-shop"].is_online is True
    assert by_id["modo:online-shop"].location_inferred is False

    assert by_id["galicia:191348"].is_online is False
    assert by_id["galicia:191348"].location_inferred is False

    assert by_id["galicia:900001"].is_online is True
    assert by_id["galicia:900001"].location_inferred is False


# ---------------------------------------------------------------------------
# Galicia debit vs credit card normalization & incremental 7-day cache
# ---------------------------------------------------------------------------


def test_parse_promo_detail_cards_normalizes_debit_credit_and_premium() -> None:
    fixture = json.loads((FIXTURES / "galicia_promo_cards_sample.json").read_text(encoding="utf-8"))

    freddo_20 = galicia.parse_promo_detail_cards(fixture["191348"])
    assert freddo_20 == {
        "debit": ["debit_visa"],
        "credit": ["credit_visa"],
        "premium": False,
    }

    freddo_25 = galicia.parse_promo_detail_cards(fixture["191349"])
    assert freddo_25 == {
        "debit": [],
        "credit": ["credit_visa"],
        "premium": True,
    }

    colon = galicia.parse_promo_detail_cards(fixture["150672"])
    assert colon == {
        "debit": [],
        "credit": ["credit_visa", "credit_mastercard"],
        "premium": False,
    }

    black_only = galicia.parse_promo_detail_cards(fixture["199999"])
    assert black_only == {
        "debit": [],
        "credit": ["credit_visa", "credit_mastercard"],
        "premium": True,
    }


def test_sync_cards_cache_prioritizes_home_ids_respects_ttl_and_cap(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    fixture = json.loads((FIXTURES / "galicia_promo_cards_sample.json").read_text(encoding="utf-8"))
    now = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    cache_path = tmp_path / "galicia_cards.json"

    # Seed cache: 150672 is fresh (2 days old); 199999 is stale (10 days old)
    galicia.save_cards_cache(
        cache_path,
        {
            "150672": {
                "debit": [],
                "credit": ["credit_visa"],
                "premium": False,
                "fetched_at": (now - timedelta(days=2)).isoformat(),
            },
            "199999": {
                "debit": [],
                "credit": ["credit_visa"],
                "premium": False,
                "fetched_at": (now - timedelta(days=10)).isoformat(),
            },
        },
    )

    monkeypatch.setattr(galicia.time, "sleep", lambda _s: None)

    fetched_order: list[str] = []

    def fake_get(url: str, **_kwargs: Any) -> MagicMock:
        pid = url.rsplit("/", 1)[-1]
        fetched_order.append(pid)
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = fixture[pid]
        return resp

    mock_session = MagicMock()
    mock_session.get.side_effect = fake_get

    # Cap at 2 fetches: priority missing (191348) must run before other missing (191349),
    # and stale 199999 waits for the next run; fresh 150672 is not re-fetched.
    cache = galicia.sync_cards_cache(
        ["galicia:150672", "galicia:191349", "galicia:199999", "galicia:191348"],
        cache_path=cache_path,
        priority_ids=["191348"],
        session=mock_session,
        now=now,
        max_per_run=2,
    )

    assert fetched_order == ["191348", "191349"]
    assert cache["191348"]["debit"] == ["debit_visa"]
    assert cache["191349"]["debit"] == []
    assert cache["191349"]["premium"] is True
    assert cache_path.exists()

    # Next run refreshes the stale 199999 entry while skipping fresh entries
    fetched_order.clear()
    cache2 = galicia.sync_cards_cache(
        ["galicia:150672", "galicia:191349", "galicia:199999", "galicia:191348"],
        cache_path=cache_path,
        priority_ids=["191348"],
        session=mock_session,
        now=now,
        max_per_run=5,
    )
    assert fetched_order == ["199999"]
    assert cache2["199999"]["premium"] is True
    assert cache2["199999"]["credit"] == ["credit_visa", "credit_mastercard"]
