"""Turnaround mode of the Fundamentals board (#67). Offline; the ledger store is a temp DuckDB."""
from __future__ import annotations

from datetime import date, datetime, timezone

from revenuechaser.core import calendar as cal
from revenuechaser.core import ledger, rawstore
from revenuechaser.core.tests.d01_seed import seed_d01
from revenuechaser.module_fundamentals import config, freeze, pipeline, turnaround

M = 1e6


def _year(fy, revenue, ocf, capex, ebit, net_income=None, end=None):
    end = end or f"{fy}-12-31"
    return {"fiscal_year": fy, "revenue": revenue, "operating_cash_flow": ocf, "capex": capex, "ebit": ebit,
            "net_income": net_income, "period_ends": {"revenue": end, "operating_cash_flow": end}}


def _turning(**fy0):
    """FY-1 burns cash at a -10 % margin; FY0 (overridable) turns: FCF positive, margin +5 points, RO40 up."""
    y0 = dict(fy=2025, revenue=110 * M, ocf=9 * M, capex=2 * M, ebit=-5.5 * M)
    y0.update(fy0)
    return [_year(2023, 90 * M, 1 * M, 2 * M, -12 * M), _year(2024, 100 * M, -3 * M, 2 * M, -10 * M), _year(**y0)]


# ── signals ──────────────────────────────────────────────────────────────────

def test_all_three_signals_fire_on_a_turning_year():
    s = turnaround.signals(_turning(), 1e9)
    assert (s["fcf_turn"], s["margin_up3"], s["ro40_up10"], s["signals"]) == (True, True, True, 3)
    assert s["ebit_margin_fy0"] == -5.5 / 110
    # RO40 FY-1: growth 11.1 % + FCF -5 % = 6.1; FY0: growth 10 % + FCF 6.4 % = 16.4
    assert round(s["ro40_change"], 6) == round((0.10 + 7 / 110) * 100 - (100 / 90 - 1 - 0.05) * 100, 6)
    assert s["flags"] == [] and s["fy0"] == 2025 and s["window"] == ["2023-12-28", "2025-12-31"]


def test_outside_the_mode_is_none():
    assert turnaround.signals(_turning(), 299e6) is None                      # under the cap band
    assert turnaround.signals(_turning(), 5.1e9) is None                      # over it
    assert turnaround.signals(_turning(), None) is None
    assert turnaround.signals(_turning(fy=2026), 1e9) is None                 # FY0 not consecutive
    assert turnaround.signals(_turning(revenue=0.0), 1e9) is None             # no positive FY0 revenue
    flat = [_year(2023, 100 * M, 5 * M, 1 * M, 5 * M), _year(2024, 100 * M, 5 * M, 1 * M, 5 * M),
            _year(2025, 100 * M, 5 * M, 1 * M, 5 * M)]
    assert turnaround.signals(flat, 1e9) is None                              # no signal fires



def test_three_years_are_read_by_period_end_not_by_key():
    # unknown-rules plan v2, E1: a 52/53-week filer keyed 2023, 2024, 2026 with ends a year apart is in the mode
    skipped = [_year(2023, 90 * M, 1 * M, 2 * M, -12 * M, end="2023-12-30"),
               _year(2024, 100 * M, -3 * M, 2 * M, -10 * M, end="2024-12-28"),
               _year(2026, 110 * M, 9 * M, 2 * M, -5.5 * M, end="2026-01-03")]
    assert turnaround.signals(skipped, 1e9)["fy0"] == 2026
    # a skipped key whose ends are not a year apart stays out
    skipped[1] = _year(2024, 100 * M, -3 * M, 2 * M, -10 * M, end="2024-06-30")
    assert turnaround.signals(skipped, 1e9) is None
    # consecutive keys keep the key rule: a shifted year stays in the mode and carries the flag
    gap = [_year(2023, 90 * M, 1 * M, 2 * M, -12 * M, end="2023-01-03"),
           _year(2024, 100 * M, -3 * M, 2 * M, -10 * M, end="2024-01-02"),
           _year(2025, 110 * M, 9 * M, 2 * M, -5.5 * M, end="2025-12-30")]
    assert "fyshift" in turnaround.signals(gap, 1e9)["flags"]

def test_fcf_is_unknown_without_capex_or_with_a_negative_one():
    no_capex = _turning(capex=None)
    s = turnaround.signals(no_capex, 1e9)
    assert (s["fcf_turn"], s["ro40_up10"], s["ro40_change"]) == (False, False, None)   # margin alone fires
    neg = _turning(ocf=-1 * M, capex=-3 * M)            # ocf - capex would read +2M, a false turn
    s = turnaround.signals(neg, 1e9)
    assert (s["fcf_turn"], s["ro40_up10"]) == (False, False)


def test_one_off_flags():
    assert turnaround.signals(_turning(revenue=160 * M), 1e9)["flags"] == ["base"]             # growth > 50 %
    assert "fyshift" in turnaround.signals(_turning(end="2025-09-30"), 1e9)["flags"]           # 273-day FY0
    assert turnaround.signals(_turning(ebit=2 * M, net_income=5 * M), 1e9)["flags"] == ["oneoff"]
    assert "oneoff" in turnaround.signals(_turning(revenue=75 * M, ebit=-2 * M), 1e9)["flags"]  # margin up, rev -25 %


def test_filing_flags_count_only_inside_the_window():
    s = turnaround.signals(_turning(), 1e9)
    assert turnaround.filing_flags(s, [("8-K", date(2023, 12, 28))]) == []                     # the open edge
    assert turnaround.filing_flags(s, [("8-K", date(2024, 6, 1))]) == ["event"]
    assert turnaround.filing_flags(s, [("10-KT", "2025-03-01")]) == ["fyshift"]
    assert turnaround.filing_flags(s, [("8-K", date(2026, 1, 5))]) == []                       # after FY0


# ── build: selection, floor, pool, rank ──────────────────────────────────────

def _row(ticker, annual, cap=1e9, sector="Technology"):
    return {"ticker": ticker, "name": ticker, "price": 10.0, "market_cap": cap, "sector": sector,
            "industry": "x", "turnaround": turnaround.signals(annual, cap)}


def test_build_selects_two_signals_above_the_floor_and_pools_the_rest():
    two = _turning(ocf=2.5 * M)                                  # FCF + margin; RO40 up only 4 points
    deep = _turning(ebit=-34 * M)                                # -31 % margin; FCF + RO40
    results = [_row("AAA", _turning()), _row("BBB", two, sector="Energy"), _row("CCC", deep),
               _row("DDD", _turning(ebit=None)), _row("EEE", _turning()),
               {"ticker": "ZZZ", "turnaround": None}]
    seen = {}

    def filings(tickers, since):
        seen["args"] = (sorted(tickers), since)
        return {"EEE": [("8-K", date(2025, 2, 1))]}

    out = turnaround.build(results, filings_of=filings)
    assert [x["ticker"] for x in out["turnaround"]] == ["AAA", "BBB"]
    assert out["turnaround"][1]["signals"] == 2 and out["turnaround"][1]["commodity"] is True
    assert {p["ticker"]: p["reasons"] for p in out["turnaround_pool"]} == {
        "CCC": ["ebit_floor"], "DDD": ["no_ebit"], "EEE": ["event"]}
    assert seen["args"] == (["AAA", "BBB", "CCC", "DDD", "EEE"], "2023-12-28")
    summary = out["turnaround_summary"]
    assert (summary["with_signal"], summary["enough_signals"], summary["selected"], summary["pool"]) == (5, 5, 2, 3)


def test_the_floor_is_inclusive_and_a_single_signal_is_not_listed():
    at_floor = _turning(ebit=-33 * M)                            # exactly -30 %; FCF + RO40
    one = _turning(revenue=120 * M, ocf=1 * M, ebit=-12 * M)    # RO40 up only (growth 20 %, FCF still negative)
    out = turnaround.build([_row("AAA", at_floor), _row("BBB", one)], filings_of=lambda t, s: {})
    assert [x["ticker"] for x in out["turnaround"]] == ["AAA"]
    assert out["turnaround_pool"] == [] and out["turnaround_summary"]["with_signal"] == 2


def test_build_payload_carries_the_mode_and_leaves_the_board_alone():
    out = pipeline.build_payload([])
    assert out["turnaround"] == [] and out["turnaround_pool"] == []
    assert out["candidates"] == []


# ── ledger: its own source and model version ─────────────────────────────────

GOLDEN_TURN_MODEL_VERSION = "3+20e423c8"


def test_the_turnaround_model_version_is_golden_and_apart_from_the_board():
    assert freeze.turnaround_model_version() == GOLDEN_TURN_MODEL_VERSION
    assert freeze.model_version() != freeze.turnaround_model_version()
    assert not set(freeze._TURN_HASHED) - set(dir(config))


def test_turnaround_picks_map_the_selected_names():
    rows = freeze.turnaround_picks([{"ticker": "AAA", "ro40_change": 12.5, "fcf_turn": True, "margin_up3": False,
                                     "ro40_up10": True, "market_cap": 1e9, "sector": "Technology", "price": 10.0}])
    assert rows == [{"subject": "AAA", "rank": 1, "score": 12.5, "bucket": "fcf_turn+ro40_up10", "market_cap": 1e9,
                     "sector": "Technology", "shown_price": 10.0, "stop": None, "target": None}]


D = date(2026, 10, 2)
POST_CLOSE = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)


def test_freeze_writes_its_own_source_never_the_boards():
    after_close = cal.session_close(D).timestamp() + 45 * 60
    for t in ("SPY", "AAA"):
        seed_d01(t, [D], after_close)
    payload = {"no_data": False, "data_quality": {"spy_stale": False}, "candidates": [],
               **turnaround.build([_row("AAA", _turning())], filings_of=lambda t, s: {})}
    out = freeze.freeze_turnaround(payload, run_id="t67", now=POST_CLOSE)
    assert out.frozen == 1
    rows = rawstore.query("SELECT source, subject, model_version FROM forecast_ledger", db="forecast")
    assert rows == [{"source": "fundamentals_turnaround", "subject": "AAA", "model_version": GOLDEN_TURN_MODEL_VERSION}]
    # #1834 N7: the Welcome "Turnaround kept" tile reads this freeze back as the run's own "Froze N" count
    assert ledger.newest_day(freeze.TURN_SOURCE) == {
        "forecast_date": D.isoformat(), "count": out.frozen, "model_version": GOLDEN_TURN_MODEL_VERSION}
