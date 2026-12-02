"""Tests for scraper resilience: Carrefour snapshot reuse, location flag carry-over, local dates."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from scraper.main import _fresh_carrefour_snapshot, carry_location_flags
from scraper.models import Promo, local_today


def _promo(pid: str, source: str = "modo", **kw) -> Promo:
    base = dict(
        id=pid,
        source=source,
        title="t",
        merchant="m",
        category=None,
        benefit="10%",
        discount_pct=10,
        installments=None,
        payment_methods=["MODO"],
        days=None,
        valid_until=None,
        url="https://example.com",
        image=None,
        first_seen="2026-12-01T00:00:00+00:00",
    )
    base.update(kw)
    return Promo(**base)


def _write(path, fetched_at, status="ok"):
    path.write_text(
        json.dumps(
            {
                "sources": {
                    "carrefour": {
                        "status": status,
                        "fetched_at": fetched_at,
                        "zones": {"corrientes": {"status": "ok"}},
                    }
                }
            }
        ),
        encoding="utf-8",
    )


NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


def test_fresh_snapshot_is_reused(tmp_path):
    out = tmp_path / "promos.json"
    _write(out, "2026-12-01T14:00:00+00:00")
    snap = _fresh_carrefour_snapshot(out, {"carrefour": {"refresh_hours": 3}}, NOW, force=False)
    assert snap is not None
    assert round(snap["age_hours"], 1) == 1.0


def test_stale_forced_or_failed_snapshot_is_refetched(tmp_path):
    out = tmp_path / "promos.json"
    cfg = {"carrefour": {"refresh_hours": 3}}
    _write(out, "2026-12-01T11:00:00+00:00")
    assert _fresh_carrefour_snapshot(out, cfg, NOW, force=False) is None
    _write(out, "2026-12-01T14:30:00+00:00")
    assert _fresh_carrefour_snapshot(out, cfg, NOW, force=True) is None
    _write(out, "2026-12-01T14:30:00+00:00", status="error")
    assert _fresh_carrefour_snapshot(out, cfg, NOW, force=False) is None
    assert _fresh_carrefour_snapshot(tmp_path / "missing.json", cfg, NOW, force=False) is None


def test_location_flags_survive_directory_outage():
    previous = [_promo("modo:a", is_online=True), _promo("modo:b", location_inferred=True, merchant_key="dia")]
    current = [_promo("modo:a"), _promo("modo:b"), _promo("modo:new")]
    carried = {p.id: p for p in carry_location_flags(current, previous)}
    assert carried["modo:a"].is_online is True
    assert carried["modo:b"].location_inferred is True
    assert carried["modo:b"].merchant_key == "dia"
    assert carried["modo:new"].is_online is False


def test_local_today_uses_argentina_calendar():
    # 01:30 UTC on Dec 2 is still Dec 1 in Argentina (UTC-3).
    assert local_today(datetime(2026, 12, 2, 1, 30, tzinfo=timezone.utc)) == date(2026, 12, 1)
    assert local_today(datetime(2026, 12, 2, 3, 30, tzinfo=timezone.utc)) == date(2026, 12, 2)
