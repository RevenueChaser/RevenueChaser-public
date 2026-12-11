"""Sector Rotation: strongest / weakest 4 and the "differs from quadrant" ring (NorthStar N4, page 07).

The lists rank the sector funds by the RS-Ratio the board already stores (``rs_ratio_z``, the chart's x axis and the
table's RS-Ratio column); there is no second formula. The ring marks a fund whose own position is in another quadrant
than the one the hysteresis band (#597) still holds it in.
"""
from __future__ import annotations

import json
import re
from datetime import date

from revenuechaser.module_sector_rotation.models import ETFRotationSnapshot
from revenuechaser.module_sector_rotation.report import differs_from_quadrant, strongest_weakest

SECTORS = ["XLK", "XLE", "XLF", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB"]


def _snap(ticker, rz, mz=0.3, quadrant=None, group="sector"):
    if quadrant is None:
        quadrant = ("LEADING" if mz >= 0 else "WEAKENING") if rz >= 0 else ("IMPROVING" if mz >= 0 else "LAGGING")
    return ETFRotationSnapshot(as_of_date=date(2026, 12, 4), ticker=ticker, group_name=group, close_price=100.0,
                               rs_1w=0.1, rs_1m=0.2, rs_3m=0.3, rs_ratio_z=rz, rs_momentum_z=mz,
                               rrg_quadrant=quadrant)


def _board():
    # XLK strongest .. XLB weakest; a theme fund and a macro series stronger than all, which the lists leave out
    snaps = [_snap(t, 2.0 - i * 0.5) for i, t in enumerate(SECTORS)]
    snaps.append(_snap("SMH", 9.0, group="theme"))
    snaps.append(_snap("US10Y", 9.5, group="sector"))
    return snaps


def test_the_lists_follow_the_stored_rs_ratio_and_only_sectors():
    strong, weak = strongest_weakest(_board())
    assert [s.ticker for s in strong] == ["XLK", "XLE", "XLF", "XLV"]
    assert [s.ticker for s in weak] == ["XLB", "XLU", "XLP", "XLY"]


def test_a_fund_is_never_in_both_lists_and_missing_values_are_left_out():
    snaps = [_snap(t, 1.0 - i) for i, t in enumerate(SECTORS[:6])] + [_snap("XLU", None, quadrant="")]
    strong, weak = strongest_weakest(snaps)
    assert [s.ticker for s in strong] == ["XLK", "XLE", "XLF", "XLV"]
    assert [s.ticker for s in weak] == ["XLY", "XLI"]


def test_differs_names_the_position_quadrant_only_when_the_band_holds_another():
    assert differs_from_quadrant(_snap("XLK", 0.3, 0.2, quadrant="LAGGING")) == "LEADING"
    assert differs_from_quadrant(_snap("XLK", -0.2, -0.1, quadrant="WEAKENING")) == "LAGGING"
    assert differs_from_quadrant(_snap("XLK", 0.3, 0.2, quadrant="LEADING")) == ""
    assert differs_from_quadrant(_snap("XLK", None, 0.2, quadrant="LEADING")) == ""


def _page(tmp_path, monkeypatch, snaps) -> str:
    import revenuechaser.module_sector_rotation.report as rd
    monkeypatch.setattr(rd, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(rd, "coarse_theme_catalog", lambda: {})
    return rd.export_rotation_dashboard(snaps, filename="n4.html", uw=None).read_text(encoding="utf-8")


def test_the_page_shows_four_rows_each_with_the_table_figures(tmp_path, monkeypatch, rawstore_tmp_db):
    snaps = _board()
    snaps[1] = _snap("XLE", 1.5, 0.2, quadrant="WEAKENING")     # position Leading, the band still says Weakening
    html = _page(tmp_path, monkeypatch, snaps)
    cards = re.findall(r'<div class="sum-card"><div class="sc-title">(Strongest|Weakest) 4[^<]*</div>(.*?)</div></div>'
                       r'(?=<div class="sum-card">|</div>)', html, re.S)
    assert [c[0] for c in cards] == ["Strongest", "Weakest"]
    for kind, body in cards:
        assert body.count('class="rank-row"') == 4
    strong = re.findall(r'<b class="ticker">([^<]+)</b>.*?class="rk-v[^"]*">([^<]+)<', cards[0][1], re.S)
    weak = re.findall(r'<b class="ticker">([^<]+)</b>.*?class="rk-v[^"]*">([^<]+)<', cards[1][1], re.S)
    assert strong == [("XLK", "102.0"), ("XLE", "101.5"), ("XLF", "101.0"), ("XLV", "100.5")]
    assert weak == [("XLB", "98.0"), ("XLU", "98.5"), ("XLP", "99.0"), ("XLY", "99.5")]
    # the same figure the table's RS-Ratio cell shows for that fund
    assert re.search(r'data-ticker="XLE".*?data-col="rs_ratio_z" data-val="1.5000">101.5<', html, re.S)
    # the ring sits on XLE only, in the list and in the chart's data
    assert cards[0][1].count('class="rk-ring"') == 1 and "Its position is in Leading" in cards[0][1]
    rrg = json.loads(re.search(r"var RRG = (\{.*?\});", html, re.S).group(1))
    assert {e["ticker"]: e["differs"] for e in rrg["etfs"] if e["differs"]} == {"XLE": "LEADING"}


def test_a_short_board_keeps_four_rows_with_dashes(tmp_path, monkeypatch, rawstore_tmp_db):
    html = _page(tmp_path, monkeypatch, [_snap("XLK", 1.0), _snap("XLE", -1.0)])
    assert html.count('class="rank-row"') == 8
    assert html.count('<span class="rk-id">—</span>') == 6


def _row(s, benchmark="SPY"):
    return {"as_of_date": s.as_of_date.isoformat(), "ticker": s.ticker, "group": s.group_name,
            "close_price": s.close_price, "rs_1w": s.rs_1w, "rs_1m": s.rs_1m, "rs_3m": s.rs_3m, "rs_ratio": None,
            "rs_momentum": None, "rs_ratio_z": s.rs_ratio_z, "rs_momentum_z": s.rs_momentum_z,
            "quadrant": s.rrg_quadrant, "benchmark": benchmark}


def test_the_strongest_sector_is_the_boards_first_strong_row_with_the_boards_figure(monkeypatch):
    """#1834 N7: the Welcome tile reads this; same rows, same ranking, same printed RS-Ratio as the N4 card."""
    from revenuechaser.module_sector_rotation import report, store_reads
    rows = [_row(s) for s in _board()]
    monkeypatch.setattr(store_reads, "newest_snapshot_date", lambda: "2026-12-04")
    monkeypatch.setattr(store_reads, "snapshot_rows", lambda as_of: rows if as_of == date(2026, 12, 4) else [])
    top = report.strongest_sector()
    strong, _ = strongest_weakest(report._rows_to_snapshots(rows))
    assert top["ticker"] == strong[0].ticker == "XLK"
    assert top["rs_ratio"] == report.rs_ratio_text(strong[0].rs_ratio_z) == "102.0"
    assert (top["as_of"], top["benchmark"]) == ("2026-12-04", "SPY")


def test_no_stored_session_is_no_strongest_sector(monkeypatch):
    from revenuechaser.module_sector_rotation import report, store_reads
    monkeypatch.setattr(store_reads, "newest_snapshot_date", lambda: None)
    assert report.strongest_sector() is None


def test_a_session_with_no_sector_fund_is_no_strongest_sector(monkeypatch):
    from revenuechaser.module_sector_rotation import report, store_reads
    rows = [_row(_snap("SMH", 9.0, group="theme")), _row(_snap("US10Y", 9.5))]
    monkeypatch.setattr(store_reads, "newest_snapshot_date", lambda: "2026-12-04")
    monkeypatch.setattr(store_reads, "snapshot_rows", lambda as_of: rows)
    assert report.strongest_sector() is None


def test_a_row_without_a_benchmark_says_spy_as_the_board_does(monkeypatch):
    from revenuechaser.module_sector_rotation import report, store_reads
    rows = [_row(s, benchmark=None) for s in _board()]
    monkeypatch.setattr(store_reads, "newest_snapshot_date", lambda: "2026-12-04")
    monkeypatch.setattr(store_reads, "snapshot_rows", lambda as_of: rows)
    assert report.strongest_sector()["benchmark"] == "SPY"
