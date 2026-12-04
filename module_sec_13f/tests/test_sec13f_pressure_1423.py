"""avo, 2 Dec 2026: the third and fourth unread ownership tables on a board. The 13F row's detail shows its short
pressure: the Reg SHO threshold list (on the newest list, days in a row) and the fails to deliver per SEC
half-month as % of shares outstanding, a spike at 0.5 % of the shares (#1423)."""
from __future__ import annotations

from revenuechaser.module_sec_13f import report

EVERY = ["2026-11-20", "2026-11-21", "2026-11-24", "2026-11-25"]


def _ftd(day, qty):
    return {"settlement_date": day, "quantity": qty}


def test_the_days_in_a_row_count_back_from_the_newest_list():
    v = report.short_pressure_view({"list_days": ["2026-11-20", "2026-11-24", "2026-11-25"], "every_list_day": EVERY,
                                    "ftd": [], "shares": None})
    assert v["regsho"] == {"on": True, "days": 2, "as_of": "2026-11-25", "seen": 3}   # 21 Nov breaks the run
    off = report.short_pressure_view({"list_days": ["2026-11-20"], "every_list_day": EVERY, "ftd": [],
                                      "shares": None})
    assert off["regsho"]["on"] is False and off["regsho"]["days"] == 0


def test_each_half_month_keeps_its_peak_and_a_spike_is_marked():
    ftd = [_ftd(f"2026-0{m}-{d:02d}", 100.0) for m in (6, 7, 8) for d in (3, 20)] + [
        _ftd("2026-09-04", 150.0), _ftd("2026-09-10", 9_000.0)]
    v = report.short_pressure_view({"list_days": [], "every_list_day": EVERY, "ftd": ftd, "shares": 1_000_000.0})
    assert [h["half"] for h in v["halves"]][:2] == ["2026-09a", "2026-08b"]
    assert v["halves"][0]["shares"] == 9_000.0 and v["halves"][0]["spike"] is True      # 0.9 % of the shares
    assert v["halves"][1]["spike"] is False and round(v["halves"][0]["pct"], 2) == 0.9
