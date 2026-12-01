"""Unit tests for MODO, Galicia, and Carrefour offline parsers."""

from __future__ import annotations

import json
from pathlib import Path

from scraper.sources import carrefour, galicia, modo

FIXTURES = Path(__file__).parent / "fixtures"


def test_modo_parse_fixture() -> None:
    raw_html = (FIXTURES / "modo_sample.html").read_text(encoding="utf-8")
    promos = modo.parse(raw_html, fetched_at="2026-12-01T12:00:00+00:00")

    assert len(promos) == 5

    coto = promos[0]
    assert coto.id == "modo:coto-noviembre26"
    assert coto.source == "modo"
    assert coto.title == "25% en COTO"
    assert coto.merchant == "COTO"
    assert coto.category == "Supermercados"
    assert coto.benefit == "25% de reintegro"
    assert coto.discount_pct == 25
    assert coto.installments is None
    assert coto.payment_methods == ["MODO"]
    assert coto.valid_until == "2027-02-28"
    assert coto.url == "https://www.modo.com.ar/promos/coto-noviembre26"

    transport = promos[4]
    assert transport.id == "modo:transportevqrinterior-nov26"
    assert transport.discount_pct == 50
    assert transport.category == "Transporte"
    assert transport.valid_until == "2027-01-31"


def test_modo_parse_handles_entities_and_duplicates() -> None:
    sample = (
        '<ul>'
        '<li><a href="/promos/a-b">15% en Café &amp; Té</a>: 15% y 3 cuotas · Café &amp; Té · vigente hasta 2027-05-01</li>'
        '<li><a href="/promos/a-b">15% en Café &amp; Té</a>: 15% y 3 cuotas · Café &amp; Té · vigente hasta 2027-05-01</li>'
        '</ul>'
    )
    promos = modo.parse(sample, fetched_at="2026-12-01T12:00:00+00:00")

    assert len(promos) == 1
    assert promos[0].merchant == "Café & Té"
    assert promos[0].discount_pct == 15
    assert promos[0].installments == 3


def test_galicia_parse_fixture() -> None:
    raw_payload = json.loads((FIXTURES / "galicia_sample.json").read_text(encoding="utf-8"))
    promos = galicia.parse(raw_payload, fetched_at="2026-12-01T12:00:00+00:00")

    assert len(promos) == 4

    fiter = promos[0]
    assert fiter.id == "galicia:170215"
    assert fiter.source == "galicia"
    assert fiter.merchant == "Fiter"
    assert fiter.category == "Salud y Bienestar"
    assert fiter.discount_pct == 10
    assert fiter.installments == 12
    assert fiter.days == "Todos los días"
    assert fiter.valid_until == "2026-12-31"
    assert fiter.payment_methods == ["Galicia", "Visa", "Mastercard", "Amex", "MODO"]
    assert fiter.url == galicia.PUBLIC_PROMOS_URL
    assert fiter.image is None  # bare filename ignored

    golf = promos[1]
    assert golf.id == "galicia:169550"
    assert golf.discount_pct == 25
    assert golf.installments is None
    assert "MODO" not in golf.payment_methods

    colon = promos[2]
    assert colon.id == "galicia:150672"
    assert colon.discount_pct is None
    assert colon.installments == 6
    assert colon.valid_until == "2026-12-27"
    assert colon.payment_methods == ["Galicia", "Visa", "Mastercard"]


def test_carrefour_parse_fixture() -> None:
    raw_products = json.loads((FIXTURES / "carrefour_sample.json").read_text(encoding="utf-8"))
    promos = carrefour.parse(raw_products, fetched_at="2026-12-01T12:00:00+00:00")

    # 4 products in fixture: 2 discounted & available, 1 full-price, 1 unavailable
    assert len(promos) == 2

    grinder = promos[0]
    assert grinder.id == "carrefour:1760638"
    assert grinder.source == "carrefour"
    assert grinder.merchant == "Carrefour"
    assert grinder.title == "Molinillo De Café Eléctrico Ariete"
    assert grinder.category == "Electro y tecnología"
    assert grinder.discount_pct == 30
    assert grinder.benefit == "30% OFF ($149.999 vs $214.284)"
    assert grinder.payment_methods == ["Todos los medios"]
    assert grinder.url == "https://www.carrefour.com.ar/molinillo-de-cafe-electrico-ariete-1760638/p"
    assert grinder.image is not None and grinder.image.startswith("https://")

    nescafe = promos[1]
    assert nescafe.id == "carrefour:775666"
    assert nescafe.discount_pct == 35
    assert nescafe.category == "Desayuno y merienda"


def test_ids_are_stable_and_source_prefixed() -> None:
    modo_html = (FIXTURES / "modo_sample.html").read_text(encoding="utf-8")
    galicia_json = json.loads((FIXTURES / "galicia_sample.json").read_text(encoding="utf-8"))
    carrefour_json = json.loads((FIXTURES / "carrefour_sample.json").read_text(encoding="utf-8"))

    run1 = (
        modo.parse(modo_html, fetched_at="2026-12-01T00:00:00+00:00")
        + galicia.parse(galicia_json, fetched_at="2026-12-01T00:00:00+00:00")
        + carrefour.parse(carrefour_json, fetched_at="2026-12-01T00:00:00+00:00")
    )
    run2 = (
        modo.parse(modo_html, fetched_at="2026-12-02T15:30:00+00:00")
        + galicia.parse(galicia_json, fetched_at="2026-12-02T15:30:00+00:00")
        + carrefour.parse(carrefour_json, fetched_at="2026-12-02T15:30:00+00:00")
    )

    assert [p.id for p in run1] == [p.id for p in run2]
    assert all(p.id.startswith(f"{p.source}:") for p in run1)
