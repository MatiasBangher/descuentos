"""Unit tests for Carrefour deal parsing, category discovery, payment promos, and auto-split."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from scraper import locations, main as scraper_main
from scraper.models import Promo
from scraper.sources import carrefour, galicia, modo

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 1)


# ---------------------------------------------------------------------------
# Teaser parsing table (all verified examples + Copia de + edge cases)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_name", "expected_type", "expected_deal", "expected_eff_pct", "expected_benefit"),
    [
        (
            "PROMO-Exclusivo online 3x2 Iguales-Reg-3-100-26/11 al 6/12",
            "multibuy",
            {
                "label": "3x2",
                "buy": 3,
                "pay": 2,
                "second_unit_pct": None,
                "max_units": None,
                "combinable": False,
                "online_only": True,
                "requires_loyalty": False,
                "starts": "2026-11-26",
                "ends": "2026-12-06",
            },
            33,
            "3x2 · solo online · hasta 6/12",
        ),
        (
            "PROMO-2do al 70% Max 8 unidades Combinable PANTENE-Reg-2-70-Gigante25 al 1.12",
            "second_unit",
            {
                "label": "2do al 70%",
                "buy": 2,
                "pay": None,
                "second_unit_pct": 70,
                "max_units": 8,
                "combinable": True,
                "online_only": False,
                "requires_loyalty": False,
                "starts": None,
                "ends": "2026-12-01",
            },
            35,
            "2do al 70% · máx. 8 un. · hasta 1/12",
        ),
        (
            "PROMO-3x2 Mi Crf Max 48 unidades Combinable MIRINDA-Reg-3-100-Gigante25 al 1.12",
            "multibuy",
            {
                "label": "3x2",
                "buy": 3,
                "pay": 2,
                "second_unit_pct": None,
                "max_units": 48,
                "combinable": True,
                "online_only": False,
                "requires_loyalty": True,
                "starts": None,
                "ends": "2026-12-01",
            },
            33,
            "3x2 · máx. 48 un. · Mi Carrefour · hasta 1/12",
        ),
        (
            "PROMO-Exclusivo online 2do al 50% Iguales-Reg-2-50-1/12 al 9/12",
            "second_unit",
            {
                "label": "2do al 50%",
                "buy": 2,
                "pay": None,
                "second_unit_pct": 50,
                "max_units": None,
                "combinable": False,
                "online_only": True,
                "requires_loyalty": False,
                "starts": "2026-12-01",
                "ends": "2026-12-09",
            },
            25,
            "2do al 50% · solo online · hasta 9/12",
        ),
        (
            "Copia de PROMO-3x2 Mi Crf Max 48 unidades Combinable MIRINDA-Reg-3-100-Gigante25 al 1.12",
            "multibuy",
            {
                "label": "3x2",
                "buy": 3,
                "pay": 2,
                "second_unit_pct": None,
                "max_units": 48,
                "combinable": True,
                "online_only": False,
                "requires_loyalty": True,
                "starts": None,
                "ends": "2026-12-01",
            },
            33,
            "3x2 · máx. 48 un. · Mi Carrefour · hasta 1/12",
        ),
        (
            "PROMO-Exclusivo online 2x1 Iguales-Reg-2-100-26/11 al 6/12",
            "multibuy",
            {
                "label": "2x1",
                "buy": 2,
                "pay": 1,
                "second_unit_pct": None,
                "max_units": None,
                "combinable": False,
                "online_only": True,
                "requires_loyalty": False,
                "starts": "2026-11-26",
                "ends": "2026-12-06",
            },
            50,
            "2x1 · solo online · hasta 6/12",
        ),
        (
            "PROMO-4x3 Max 12 unidades Combinable-Reg-4-100-GiganteKingfood",
            "multibuy",
            {
                "label": "4x3",
                "buy": 4,
                "pay": 3,
                "second_unit_pct": None,
                "max_units": 12,
                "combinable": True,
                "online_only": False,
                "requires_loyalty": False,
                "starts": None,
                "ends": None,
            },
            25,
            "4x3 · máx. 12 un.",
        ),
        (
            "PROMO-Exclusivo online 2do al 80% Iguales-Reg-2-80-2/12 al 7/12",
            "second_unit",
            {
                "label": "2do al 80%",
                "buy": 2,
                "pay": None,
                "second_unit_pct": 80,
                "max_units": None,
                "combinable": False,
                "online_only": True,
                "requires_loyalty": False,
                "starts": "2026-12-02",
                "ends": "2026-12-07",
            },
            40,
            "2do al 80% · solo online · hasta 7/12",
        ),
    ],
)
def test_parse_promo_teaser_table(
    raw_name: str,
    expected_type: str,
    expected_deal: dict[str, Any],
    expected_eff_pct: int,
    expected_benefit: str,
) -> None:
    parsed = carrefour.parse_promo_teaser(raw_name, today=TODAY)
    assert parsed is not None
    assert parsed.promo_type == expected_type
    assert parsed.deal == expected_deal
    assert carrefour.compute_effective_pct(1000, 1000, parsed.deal) == expected_eff_pct
    assert carrefour.format_deal_benefit(parsed.deal) == expected_benefit


def test_parse_promo_teaser_year_rollover_and_single_unit() -> None:
    # Dec -> Jan range resolves cleanly across year boundary
    parsed = carrefour.parse_promo_teaser(
        "PROMO-3x2 Iguales-Reg-3-100-26/12 al 5/1",
        today=date(2026, 12, 28),
    )
    assert parsed is not None and parsed.deal is not None
    assert parsed.deal["starts"] == "2026-12-26"
    assert parsed.deal["ends"] == "2027-01-05"

    # Single-unit Reg-1-45 is parsed as price_drop, NOT multi-unit deal
    single = carrefour.parse_promo_teaser(
        "PROMO-Exclusivo online 45% Off -Reg-1-45-26/11 al 6/12",
        today=TODAY,
    )
    assert single is not None
    assert single.is_multi_unit is False
    assert single.promo_type == "price_drop"
    assert single.deal is None
    assert single.ends == "2026-12-06"
    assert single.online_only is True


def test_extract_offer_teasers_dedupes_copia_de_and_backing_fields() -> None:
    offer = {
        "PromotionTeasers": [
            {
                "Name": "PROMO-3x2 Max 48 unidades Combinable PEPSI-Reg-3-100-Gigante25 al 1.12",
                "Conditions": {"MinimumQuantity": 3},
            },
            {
                "Name": "Copia de PROMO-3x2 Max 48 unidades Combinable PEPSI-Reg-3-100-Gigante25 al 1.12",
                "Conditions": {"MinimumQuantity": 3},
            },
            {
                "Name": "Tarjeta Carrefour 20% Off Martes",
                "Effects": {"Parameters": [{"Name": "PercentualDiscount", "Value": "20"}]},
            },
        ],
        "Teasers": [
            {
                "<Name>k__BackingField": "Tarjeta Carrefour 15%",
                "<Effects>k__BackingField": {
                    "<Parameters>k__BackingField": [
                        {"<Name>k__BackingField": "PercentualDiscount", "<Value>k__BackingField": "15"}
                    ]
                },
            }
        ],
    }

    promo_teasers, pay_teasers = carrefour.extract_offer_teasers(offer)
    assert len(promo_teasers) == 1
    assert promo_teasers[0]["min_qty"] == 3
    assert {t["name"] for t in pay_teasers} == {"Tarjeta Carrefour 20% Off Martes", "Tarjeta Carrefour 15%"}


# ---------------------------------------------------------------------------
# effective_pct math & deal expiry
# ---------------------------------------------------------------------------


def test_effective_pct_math_single_and_combined() -> None:
    assert carrefour.compute_effective_pct(800, 1000, None) == 20
    assert carrefour.compute_effective_pct(1000, 1000, {"buy": 3, "pay": 2, "second_unit_pct": None}) == 33
    assert carrefour.compute_effective_pct(1000, 1000, {"buy": 2, "pay": 1, "second_unit_pct": None}) == 50
    assert carrefour.compute_effective_pct(1000, 1000, {"buy": 4, "pay": 3, "second_unit_pct": None}) == 25
    assert carrefour.compute_effective_pct(1000, 1000, {"buy": 2, "pay": None, "second_unit_pct": 70}) == 35
    # Combined: 20% price drop (0.80) then 2do al 70% (0.65) => 0.52 => 48% saving
    assert carrefour.compute_effective_pct(800, 1000, {"buy": 2, "pay": None, "second_unit_pct": 70}) == 48
    # Combined: 45% price drop (0.55) then 2do al 80% (0.60) => 0.33 => 67% saving
    assert carrefour.compute_effective_pct(550, 1000, {"buy": 2, "pay": None, "second_unit_pct": 80}) == 67


def test_simulation_expiry_zone_preference_and_no_double_count() -> None:
    products_by_sku = {
        "sku_pepsi": {
            "sku_id": "sku_pepsi",
            "title": "Gaseosa Pepsi 1.5L",
            "category": "Bebidas",
            "url": "https://www.carrefour.com.ar/pepsi/p",
            "image": None,
            # Catalog has a weaker deal, but simulation triggers zone-specific 3x2
            "teasers": [{"name": "PROMO-2do al 50% Iguales-Reg-2-50-1/12 al 9/12", "min_qty": 2}],
        },
        "sku_expired_only": {
            "sku_id": "sku_expired_only",
            "title": "Producto vencido",
            "category": "Almacén",
            "url": "https://www.carrefour.com.ar/vencido/p",
            "image": None,
            "teasers": [{"name": "PROMO-3x2 Iguales-Reg-3-100-20/11 al 30/11", "min_qty": 3}],
        },
        "sku_expired_plus_drop": {
            "sku_id": "sku_expired_plus_drop",
            "title": "Aceite con rebaja",
            "category": "Almacén",
            "url": "https://www.carrefour.com.ar/aceite/p",
            "image": None,
            "teasers": [{"name": "PROMO-3x2 Iguales-Reg-3-100-20/11 al 30/11", "min_qty": 3}],
        },
        "sku_both": {
            "sku_id": "sku_both",
            "title": "Shampoo Dove 400ml",
            "category": "Perfumería y farmacia",
            "url": "https://www.carrefour.com.ar/dove/p",
            "image": None,
            "teasers": [{"name": "PROMO-2do al 80% Mi Crf Max 8 unidades Combinable DOVE-Reg-2-80-Gigante25 al 1.12", "min_qty": 2}],
        },
    }

    sim = {
        "items": [
            {
                # Cart-triggered 3x2: sellingPrice dropped because 3 items shared the chunk;
                # must NOT double-count sellingPrice drop + 3x2 deal!
                "id": "sku_pepsi",
                "seller": "1",
                "listPrice": 380000,
                "price": 380000,
                "sellingPrice": 253346,
                "availability": "available",
                "priceTags": [
                    {
                        "name": "discount@price-edd87afb-1ed8-4a65-8e0f-1270920c5038#1",
                        "value": -126654,
                    }
                ],
            },
            {
                "id": "sku_expired_only",
                "seller": "1",
                "listPrice": 200000,
                "price": 200000,
                "sellingPrice": 200000,
                "availability": "available",
                "priceTags": [],
            },
            {
                "id": "sku_expired_plus_drop",
                "seller": "1",
                "listPrice": 500000,
                "price": 400000,
                "sellingPrice": 400000,
                "availability": "available",
                "priceTags": [],
            },
            {
                # Genuine single-unit 45% OFF via Reg-1-45 + catalog 2do al 80% Mi Crf (valid on 1/12)
                "id": "sku_both",
                "seller": "1",
                "listPrice": 1000000,
                "price": 1000000,
                "sellingPrice": 550000,
                "availability": "available",
                "priceTags": [
                    {
                        "name": "discount@price-7cb7c363-38d0-42dc-b9b7-9dda50e50db9#1",
                        "value": -450000,
                    }
                ],
            },
        ],
        "ratesAndBenefitsData": {
            "rateAndBenefitsIdentifiers": [
                {
                    "id": "edd87afb-1ed8-4a65-8e0f-1270920c5038",
                    "name": "PROMO-3x2 Max 48 unidades Combinable PEPSI-Reg-3-100-Gigante25 al 1.12",
                },
                {
                    "id": "7cb7c363-38d0-42dc-b9b7-9dda50e50db9",
                    "name": "PROMO-Exclusivo online 45% Off -Reg-1-45-26/11 al 6/12",
                },
            ],
            "teaser": [
                {
                    "name": "Tarjeta Carrefour 20% Off Martes",
                    "conditions": {"minimumQuantity": 0, "parameters": []},
                    "effects": {"parameters": [{"name": "PercentualDiscount", "value": "20"}]},
                }
            ],
        },
    }

    captured_payment: list[dict[str, Any]] = []
    promos = carrefour.parse_simulation(
        sim,
        products_by_sku,
        zone_id="corrientes",
        zone_label="Corrientes",
        default_store="Hiper Corrientes",
        today=TODAY,
        payment_teasers_out=captured_payment,
    )
    by_id = {p.id: p for p in promos}

    assert "carrefour:corrientes:sku_expired_only" not in by_id

    pepsi = by_id["carrefour:corrientes:sku_pepsi"]
    assert pepsi.promo_type == "multibuy"
    assert pepsi.deal is not None and pepsi.deal["label"] == "3x2"
    assert pepsi.price == 3800
    assert pepsi.list_price == 3800
    assert pepsi.effective_pct == 33  # NOT double-counted!

    aceite = by_id["carrefour:corrientes:sku_expired_plus_drop"]
    assert aceite.promo_type == "price_drop"
    assert aceite.deal is None
    assert aceite.effective_pct == 20
    assert aceite.price == 4000
    assert aceite.list_price == 5000

    dove = by_id["carrefour:corrientes:sku_both"]
    assert dove.promo_type == "second_unit"
    assert dove.deal is not None and dove.deal["label"] == "2do al 80%"
    assert dove.deal["requires_loyalty"] is True
    assert dove.price == 5500
    assert dove.list_price == 10000
    assert dove.effective_pct == 67  # 45% drop + 2do al 80% combined
    assert "+45% OFF" in dove.benefit

    # Store-wide payment_method promo parsed from simulation teasers
    pay_promos = carrefour.build_payment_method_promos(
        captured_payment + [{"name": "Tarjeta Carrefour 15%", "pct": 15}],
        zone_id="corrientes",
        zone_label="Corrientes",
        store="Hiper Corrientes",
    )
    pay_by_id = {p.id: p for p in pay_promos}
    martes = pay_by_id["carrefour:corrientes:tarjeta_carrefour_20_martes"]
    assert martes.promo_type == "payment_method"
    assert martes.merchant == "Carrefour"
    assert martes.merchant_key == "carrefour"
    assert martes.payment_methods == ["tarjeta_carrefour"]
    assert martes.days == "Martes"
    assert martes.benefit == "20% con Tarjeta Carrefour los martes"
    assert martes.effective_pct == 20

    daily = pay_by_id["carrefour:corrientes:tarjeta_carrefour_15"]
    assert daily.days == "Todos los días"
    assert daily.benefit == "15% con Tarjeta Carrefour"
    assert daily.effective_pct == 15


# ---------------------------------------------------------------------------
# Category tree discovery, pagination, 12h cache & SKU cap
# ---------------------------------------------------------------------------


def _fake_product(sku: str, *, price: float = 1000, list_price: float = 1000, teaser: str | None = None) -> dict[str, Any]:
    pt = []
    if teaser:
        pt.append({"Name": teaser, "Conditions": {"MinimumQuantity": 2}})
    return {
        "productId": sku,
        "productName": f"Producto {sku}",
        "link": f"https://www.carrefour.com.ar/prod-{sku}/p",
        "categories": ["/Almacén/Aceites/"],
        "items": [
            {
                "itemId": sku,
                "images": [],
                "sellers": [
                    {
                        "commertialOffer": {
                            "Price": price,
                            "ListPrice": list_price,
                            "IsAvailable": True,
                            "PromotionTeasers": pt,
                        }
                    }
                ],
            }
        ],
    }


def test_category_tree_matching_and_discovery_pagination_with_cache(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    tree = json.loads((FIXTURES / "carrefour_category_tree_sample.json").read_text(encoding="utf-8"))
    cats = carrefour.parse_category_tree(
        tree,
        ["Almacén", "Bebidas", "Perfumería", "Bebés"],
    )
    fqs = [c["fq"] for c in cats]
    assert fqs == ["C:/161/162/", "C:/161/168/", "C:/255/277/", "C:/402/403/", "C:/451/452/"]
    assert "C:/3/4/" not in fqs  # Electro excluded

    monkeypatch.setattr(carrefour.time, "sleep", lambda _s: None)
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_get(url: str, **kwargs: Any) -> MagicMock:
        params = kwargs.get("params") or {}
        calls.append((url, dict(params)))
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.headers = {}

        if url == carrefour.CATEGORY_TREE_URL:
            resp.json.return_value = tree
            return resp

        if "ft" in params:
            resp.json.return_value = [
                _fake_product("wl_1", price=800, list_price=1000),
                _fake_product("wl_fullprice", price=1000, list_price=1000),  # dropped!
            ]
            return resp

        fq = params.get("fq")
        offset = int(params.get("_from", 0))
        if fq == "C:/161/162/" and offset == 0:
            # Simulate a full 50-item page so pagination advances to offset=50
            resp.headers = {"resources": "0-49/60"}
            page0 = [_fake_product("c162_p0", teaser="PROMO-3x2 Iguales-Reg-3-100-1/12 al 9/12")]
            page0 += [_fake_product(f"filler_{i}", price=500, list_price=500) for i in range(49)]
            resp.json.return_value = page0
            return resp
        if fq == "C:/161/162/" and offset == 50:
            resp.headers = {"resources": "50-59/60"}
            resp.json.return_value = [_fake_product("c162_p1", price=700, list_price=1000)]
            return resp
        if fq == "C:/255/277/" and offset == 0:
            resp.headers = {"resources": "0-0/1"}
            resp.json.return_value = [_fake_product("c277_p0", price=900, list_price=1200)]
            return resp

        resp.headers = {"resources": "0-0/0"}
        resp.json.return_value = []
        return resp

    mock_session = MagicMock()
    mock_session.get.side_effect = fake_get

    cache_path = tmp_path / "carrefour_catalog.json"
    now = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    cfg = {
        "carrefour_watchlist": ["cafe"],
        "carrefour": {
            "departments": ["Almacén", "Bebidas"],
            "catalog_max_skus": 2500,
            "catalog_cache_ttl_hours": 12,
        },
    }

    products, _ = carrefour.discover_catalog(cfg, session=mock_session, cache_path=cache_path, now=now)
    assert set(products.keys()) == {"wl_1", "c162_p0", "c162_p1", "c277_p0"}
    assert "wl_fullprice" not in products
    assert cache_path.exists()

    # Second run within 12h TTL uses cache with ZERO HTTP calls
    calls.clear()
    products_cached, _ = carrefour.discover_catalog(
        cfg,
        session=mock_session,
        cache_path=cache_path,
        now=now + timedelta(hours=6),
    )
    assert calls == []
    assert set(products_cached.keys()) == {"wl_1", "c162_p0", "c162_p1", "c277_p0"}

    # After 12h TTL expires, cache is stale
    assert not carrefour.is_catalog_cache_fresh(cache_path, timedelta(hours=12), now + timedelta(hours=13))


# ---------------------------------------------------------------------------
# merchant_key normalization & promos.json auto-split
# ---------------------------------------------------------------------------


def test_merchant_key_carrefour_on_galicia_and_modo() -> None:
    gal_promos = galicia.parse(
        [
            {
                "id": 9991,
                "titulo": "Hiper Carrefour",
                "subtitulo": "Supermercados",
                "promocion": "25% de ahorro",
                "mediosDePago": ["Visa.png"],
                "pagoQR": True,
            }
        ]
    )
    assert gal_promos[0].merchant_key == "carrefour"
    assert gal_promos[0].effective_pct == 25

    modo_html = '<li><a href="/promos/carrefour-exp">20% en Carrefour Express</a>: 20% de reintegro · Carrefour Express · vigente hasta 2027-02-28</li>'
    modo_promos = modo.parse(modo_html)
    assert modo_promos[0].merchant_key == "carrefour"
    assert locations.canonical_brand_key("Carrefour Market") == "carrefour"
    assert locations.canonical_brand_key("Carrefour.com.ar") == "carrefour"


def test_main_auto_splits_carrefour_when_exceeding_threshold_and_reloads(tmp_path: Path) -> None:
    output_path = tmp_path / "docs" / "data" / "promos.json"
    split_dir = tmp_path / "docs" / "data" / "carrefour"
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "profile": {"galicia_cards": ["debit_visa"], "payment_methods": ["MODO", "Galicia"]},
                "payment_methods": ["MODO", "Galicia", "tarjeta_carrefour"],
                "carrefour": {
                    "split_threshold_bytes": 200,  # force split
                    "split_dir": str(split_dir),
                },
                "output_path": str(output_path),
            }
        ),
        encoding="utf-8",
    )

    cf_promo = Promo(
        id="carrefour:corrientes:279678",
        source="carrefour",
        title="Café Nescafé",
        merchant="Carrefour",
        category="Desayuno",
        benefit="3x2 · hasta 9/12",
        discount_pct=33,
        installments=None,
        payment_methods=["Todos los medios"],
        zone="corrientes",
        store="Hiper Corrientes",
        promo_type="multibuy",
        deal={"label": "3x2", "buy": 3, "pay": 2, "second_unit_pct": None, "max_units": None, "combinable": False, "online_only": False, "requires_loyalty": False, "starts": None, "ends": "2026-12-09"},
        effective_pct=33,
        price=4000,
        list_price=4000,
        merchant_key="carrefour",
    )
    modo_promo = Promo(
        id="modo:coto",
        source="modo",
        title="25% en COTO",
        merchant="COTO",
        category="Supermercados",
        benefit="25% de reintegro",
        discount_pct=25,
        installments=None,
        payment_methods=["MODO"],
        promo_type="payment_method",
        effective_pct=25,
        merchant_key="coto",
    )

    payload = scraper_main.run(
        config_path=config_path,
        sources={
            "modo": lambda **_: [modo_promo],
            "carrefour": lambda **_: [cf_promo],
        },
        now=datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc),
    )

    assert payload["carrefour_files"] == {"corrientes": "data/carrefour/corrientes.json"}
    assert [p["id"] for p in payload["promos"]] == ["modo:coto"]
    assert payload["payment_methods"] == ["MODO", "Galicia", "tarjeta_carrefour"]
    assert payload["profile"]["payment_methods"] == ["MODO", "Galicia"]

    zone_file = split_dir / "corrientes.json"
    assert zone_file.exists()
    zone_data = json.loads(zone_file.read_text(encoding="utf-8"))
    assert zone_data["count"] == 1
    assert zone_data["promos"][0]["id"] == "carrefour:corrientes:279678"

    # load_previous_promos reloads BOTH inline promos.json AND split carrefour files
    reloaded = scraper_main.load_previous_promos(output_path)
    assert {p.id for p in reloaded} == {"modo:coto", "carrefour:corrientes:279678"}
