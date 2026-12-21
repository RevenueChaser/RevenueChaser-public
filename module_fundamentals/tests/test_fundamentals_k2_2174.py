"""#2174 (K2, avo 14 Dec 2026 "K1 A, K2 A"): a stale name whose filing list holds a newer annual report than its newest
stored fact gets its own drop, ``annual_not_in_sec_data``, a data gap and not the by-design stale rule.

TSM, measured on the raw copies (research R1, 14 Dec 2026): newest stored `ifrs-full` fact filed 2025-04-17, its 20-F
of 2026-04-16 on the filing list, and no `ifrs-full` figure of it in the SEC answer.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import fiscal_year
from revenuechaser.core import screen_common as sc
from revenuechaser.module_fundamentals import config as fconfig
from revenuechaser.module_fundamentals import pipeline
from revenuechaser.module_fundamentals.report import render_fundamental_dashboard
from revenuechaser.module_fundamentals.tests.test_fundamental import _m
from revenuechaser.module_fundamentals.tests.test_fundamentals_w3_386 import _T3, AS_OF, _annual_pair, _compute, _row
from revenuechaser.rcdata import read as rc_read

TSM_20F = {"cik": "1046179", "accession": "0001628280-26-025362", "form": "20-F", "filing_date": date(2026, 4, 16),
           "item": None}


def _filing_list(monkeypatch, rows):
    seen = []

    def filing_items(ciks, form, since=None):
        seen.append((tuple(ciks), form, since))
        return [r for r in rows if r["cik"] in ciks and r["form"] == form and (since is None or r["filing_date"] >= since)]

    monkeypatch.setattr(rc_read, "filing_items", filing_items)
    return seen


def _stale_tsm(monkeypatch):
    monkeypatch.setattr(pipeline, "_today", lambda: AS_OF)
    annual = _annual_pair()
    annual[-1]["period_ends"] = {"revenue": (AS_OF - timedelta(days=500)).isoformat()}
    meta = {"cik": "1046179", "newest_filed": "2025-04-17"}
    return _compute(monkeypatch, annual, edgar=lambda *a, **k: (annual, [], meta))


def test_a_stale_name_with_a_newer_annual_report_on_its_filing_list_is_filed_not_in_sec_data(monkeypatch):
    seen = _filing_list(monkeypatch, [TSM_20F])
    row, drops = _stale_tsm(monkeypatch)
    assert row is None and drops == ["annual_not_in_sec_data"]
    # filed after the newest stored fact (2025-04-17) and inside the stale window (AS_OF - 470 days = 2025-07-03)
    assert ("1046179",) == seen[0][0] and seen[0][2] == date(2025, 7, 3)


def test_an_annual_report_filed_before_the_stale_window_keeps_the_stale_label(monkeypatch):
    # A report whose year could not lift the stale rule even with its figures: the name stopped, it is no data gap.
    old = AS_OF - timedelta(days=fiscal_year.STALE_DAYS + 10)
    seen = _filing_list(monkeypatch, [{**TSM_20F, "filing_date": old}])
    row, drops = _stale_tsm(monkeypatch)
    assert row is None and drops == ["stale_annual"]
    assert seen[0][2] == AS_OF - timedelta(days=fiscal_year.STALE_DAYS)


def test_a_stale_name_whose_filing_list_has_no_newer_annual_report_stays_stale(monkeypatch):
    seen = _filing_list(monkeypatch, [{**TSM_20F, "filing_date": date(2025, 4, 17)}])   # the report already stored
    row, drops = _stale_tsm(monkeypatch)
    assert row is None and drops == ["stale_annual"]
    assert [form for _, form, _ in seen] == ["10-K", "20-F", "40-F"]      # every annual form was looked for


def test_a_store_without_the_filing_list_keeps_the_stale_label(monkeypatch):
    asked = []

    def missing(*a, **k):
        asked.append(a)
        raise RuntimeError("Catalog Error: Table with name filing_item does not exist")

    monkeypatch.setattr(rc_read, "filing_items", missing)
    row, drops = _stale_tsm(monkeypatch)
    assert asked and row is None and drops == ["stale_annual"]


def test_the_drop_is_a_named_data_gap_in_the_funnel_and_the_summary():
    steps = {s["key"]: s for s in sc.funnel_steps(universe=10, excluded_types=0, prefiltered=sc.Prefiltered([], {}),
                                                    dropped={"annual_not_in_sec_data": ["TSM"]}, scored=9, passed=0,
                                                    shown=0, cfg=fconfig)}
    step = steps["annual_not_in_sec_data"]
    assert step["by_design"] is False
    assert step["label"] == "A newer annual report is filed, its figures are not in the SEC data"
    stats = {"regime": "RISK-ON", "data_short": 3, "dropped": {"stale_annual": 1, "annual_not_in_sec_data": 2}}
    p = pipeline.build_payload([_row("T3", _m(**_T3))], top_n=10, run_stats=stats)
    assert p["summary"]["health_drops"]["annual_not_in_sec_data"] == 2
    assert p["summary"]["data_short"] == 0                               # named on its own line, not "data<252d"
    assert "annual report filed, figures not in SEC data 2" in render_fundamental_dashboard(p)


def test_a_bar_gap_drop_is_its_own_funnel_step_beside_the_short_bars_2431():
    """#2431 BD-P10-D9 review: the 400-day gate's drop reads its threshold and stands with the bar-count reasons."""
    steps = sc.funnel_steps(universe=10, excluded_types=0, prefiltered=sc.Prefiltered([], {}),
                            dropped={"bar_gap": ["HQ"], "short_bars": ["NEW"], "compute_error": ["ERR"]}, scored=7,
                            passed=0, shown=0, cfg=fconfig)
    keys = [s["key"] for s in steps]
    step = steps[keys.index("bar_gap")]
    assert step["by_design"] is False and step["tickers"] == ["HQ"]
    assert step["label"] == "The newest 253 daily bars span more than 400 days (a gap in the series)"
    assert keys.index("short_bars") < keys.index("bar_gap") < keys.index("compute_error")
