"""Unit tests for merge logic, expiry filtering, and source fault isolation."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from scraper import main
from scraper.models import Promo


def _make_promo(
    promo_id: str,
    *,
    source: str = "modo",
    discount_pct: int | None = 20,
    valid_until: str | None = "2027-01-31",
    first_seen: str = "2026-12-01T00:00:00+00:00",
) -> Promo:
    return Promo(
        id=promo_id,
        source=source,
        title=f"Promo {promo_id}",
        merchant="COTO",
        category="Supermercados",
        benefit=f"{discount_pct}% OFF" if discount_pct else "Cuotas",
        discount_pct=discount_pct,
        installments=None,
        payment_methods=["MODO"],
        days="Todos los días",
        valid_until=valid_until,
        url="https://example.com/promo",
        image=None,
        first_seen=first_seen,
    )


def test_is_expired_boundary_dates() -> None:
    today = date(2026, 12, 1)
    assert main.is_expired(_make_promo("modo:past", valid_until="2026-11-30"), today) is True
    assert main.is_expired(_make_promo("modo:today", valid_until="2026-12-01"), today) is False
    assert main.is_expired(_make_promo("modo:future", valid_until="2026-12-02"), today) is False
    assert main.is_expired(_make_promo("modo:none", valid_until=None), today) is False


def test_merge_preserves_first_seen_and_marks_is_new() -> None:
    now = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)
    previous = [
        _make_promo("modo:old", first_seen="2026-12-01T10:00:00+00:00"),
        _make_promo("modo:recent", first_seen="2026-12-03T06:00:00+00:00"),
    ]
    fetched = {
        "modo": [
            _make_promo("modo:old", first_seen="2026-12-03T12:00:00+00:00"),
            _make_promo("modo:recent", first_seen="2026-12-03T12:00:00+00:00"),
            _make_promo("modo:brandnew", first_seen="2026-12-03T12:00:00+00:00"),
        ]
    }

    merged, newly_discovered, counts = main.merge_promos(previous, fetched, now=now)
    by_id = {promo.id: promo for promo in merged}

    assert counts == {"modo": 3}
    assert by_id["modo:old"].first_seen == "2026-12-01T10:00:00+00:00"
    assert by_id["modo:old"].is_new is False

    assert by_id["modo:recent"].first_seen == "2026-12-03T06:00:00+00:00"
    assert by_id["modo:recent"].is_new is True

    assert by_id["modo:brandnew"].first_seen == "2026-12-03T12:00:00+00:00"
    assert by_id["modo:brandnew"].is_new is True
    assert [p.id for p in newly_discovered] == ["modo:brandnew"]


def test_merge_drops_expired_promos_including_preserved_ones() -> None:
    now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc)
    previous = [
        _make_promo("galicia:expired-prev", source="galicia", valid_until="2026-12-05"),
        _make_promo("galicia:active-prev", source="galicia", valid_until="2026-12-20"),
    ]
    fetched = {
        "modo": [
            _make_promo("modo:expired-now", source="modo", valid_until="2026-12-09"),
            _make_promo("modo:active-now", source="modo", valid_until="2026-12-10"),
        ],
        "galicia": None,  # simulated source failure
    }

    merged, _, counts = main.merge_promos(previous, fetched, now=now)
    ids = {promo.id for promo in merged}

    assert ids == {"modo:active-now", "galicia:active-prev"}
    assert counts == {"modo": 1, "galicia": 1}


def test_run_isolates_failing_source_and_preserves_previous_data(tmp_path: Path, monkeypatch: Any) -> None:
    output_path = tmp_path / "docs" / "data" / "promos.json"
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "payment_methods": ["MODO", "Galicia"],
                "carrefour_watchlist": ["cafe"],
                "request_delay_seconds": 1.0,
                "output_path": str(output_path),
            }
        ),
        encoding="utf-8",
    )

    # Seed previous output with one Galicia promo
    output_path.parent.mkdir(parents=True, exist_ok=True)
    seed_promo = _make_promo(
        "galicia:101",
        source="galicia",
        discount_pct=30,
        valid_until="2027-01-15",
        first_seen="2026-11-20T00:00:00+00:00",
    )
    output_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-11-20T00:00:00+00:00",
                "sources": {"galicia": {"status": "ok", "count": 1, "error": None}},
                "promos": [seed_promo.to_dict()],
            }
        ),
        encoding="utf-8",
    )

    notified: list[Promo] = []
    monkeypatch.setattr(main, "notify", lambda items: notified.extend(items))

    def ok_modo(**_: Any) -> list[Promo]:
        return [_make_promo("modo:coto", source="modo", discount_pct=25, valid_until="2027-02-01")]

    def broken_galicia(**_: Any) -> list[Promo]:
        raise RuntimeError("Upstream 503")

    payload = main.run(
        config_path=config_path,
        sources={"modo": ok_modo, "galicia": broken_galicia},
        now=datetime(2026, 12, 1, 18, 0, 0, tzinfo=timezone.utc),
    )

    assert payload["sources"]["modo"] == {"status": "ok", "count": 1, "error": None}
    assert payload["sources"]["galicia"]["status"] == "error"
    assert payload["sources"]["galicia"]["count"] == 1
    assert "Upstream 503" in payload["sources"]["galicia"]["error"]

    written = json.loads(output_path.read_text(encoding="utf-8"))
    ids = {item["id"] for item in written["promos"]}
    assert ids == {"modo:coto", "galicia:101"}
    assert [p.id for p in notified] == ["modo:coto"]
