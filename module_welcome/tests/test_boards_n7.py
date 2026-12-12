"""The Welcome boards tiles (#1834 N7): each tile is its owner's stored number for its own day, nothing else."""
from __future__ import annotations

from revenuechaser.core import ledger
from revenuechaser.module_sector_rotation import report as rotation_report
from revenuechaser.module_swing_potential import head as swing_head
from revenuechaser.module_welcome import widgets

# The live stagger of 11 Dec 2026: Swing's last scan is a session older than the other three.
SWING = {"regime": "RISK-OFF", "spy_price": 724.36, "spy_sma200": 732.84, "spy_stale": False, "spy_missing": False,
         "data_as_of": "2026-12-08"}
DAYS = {"fundamentals_turnaround": {"forecast_date": "2026-12-10", "count": 54, "model_version": "1+20e423c8"},
        "earnings_radar": {"forecast_date": "2026-12-10", "count": 51, "model_version": "3+c6264de5"}}
SECTOR = {"ticker": "XLY", "name": "Consumer Cyclical", "rs_ratio": "102.3", "as_of": "2026-12-10",
          "benchmark": "SPY"}


def _owners(monkeypatch, swing=SWING, days=DAYS, sector=SECTOR):
    monkeypatch.setattr(swing_head, "read", lambda *a, **k: swing)
    monkeypatch.setattr(ledger, "newest_day", lambda source: days.get(source))
    monkeypatch.setattr(rotation_report, "strongest_sector", lambda: sector)


def test_each_tile_is_its_owners_number_for_its_own_day(monkeypatch):
    _owners(monkeypatch)
    part = widgets.boards_part()
    tiles = part["tiles"]
    assert tiles["swing"] == {"as_of": "2026-12-08", **{k: SWING[k] for k in swing_head.SUMMARY_KEYS}}
    assert tiles["turnaround"] == {"as_of": "2026-12-10", "count": 54, "model_version": "1+20e423c8"}
    assert tiles["earnings"] == {"as_of": "2026-12-10", "count": 51, "model_version": "3+c6264de5"}
    assert tiles["sector"] == SECTOR
    assert part["as_of"] == "2026-12-10"            # the newest tile day; each tile keeps its own
    assert widgets.parts()[widgets.BOARDS] == part


def test_a_missing_swing_head_costs_only_its_tile(monkeypatch):
    _owners(monkeypatch, swing=None)
    tiles = widgets.boards_part()["tiles"]
    assert "swing" not in tiles and set(tiles) == {"turnaround", "earnings", "sector"}


def test_a_failing_owner_costs_only_its_tile(monkeypatch):
    _owners(monkeypatch)

    def boom():
        raise RuntimeError("store busy")
    monkeypatch.setattr(rotation_report, "strongest_sector", boom)
    assert set(widgets.boards_part()["tiles"]) == {"swing", "turnaround", "earnings"}


def test_nothing_stored_is_no_part(monkeypatch):
    _owners(monkeypatch, swing=None, days={}, sector=None)
    assert widgets.boards_part() is None
    assert widgets.BOARDS not in widgets.parts()
