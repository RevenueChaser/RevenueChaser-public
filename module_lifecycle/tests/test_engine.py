"""The Lifecycle rule (#65): who is listed, the chart state, the business stage and the column."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_lifecycle import engine

S = date(2026, 12, 23)


def _facts(**kw):
    return {"session_date": S, "bars": 2000, "close": 30.0, "peak": 100.0, "tr_ratio": 0.3, "trough": 15.0,
            "trough_session": date(2025, 6, 2), "sma150": 25.0, "sma200": 24.0, "sma200_before": 23.0,
            "high252": 32.0, **kw}


@pytest.mark.parametrize("day, months, out", [
    (date(2026, 12, 23), 12, date(2025, 12, 23)), (date(2028, 2, 29), 12, date(2027, 2, 28)),
    (date(2026, 3, 31), 1, date(2026, 2, 28)), (date(2026, 1, 15), 1, date(2025, 12, 15)),
])
def test_months_before(day, months, out):
    assert engine.months_before(day, months) == out


def test_months_between_counts_whole_months():
    assert engine.months_between(date(2025, 12, 23), S) == 12
    assert engine.months_between(date(2025, 12, 24), S) == 11


@pytest.mark.parametrize("change, reason", [
    ({}, None),
    ({"close": 40.0, "tr_ratio": 0.4}, None), ({"close": 40.1}, "not_fallen"),                # the 60 % line is in
    ({"tr_ratio": 0.41}, "paid_out"), ({"tr_ratio": None}, "paid_out"),
    ({"trough_session": date(2025, 12, 23)}, None), ({"trough_session": date(2025, 12, 24)}, "new_low"),
    ({"trough": None, "trough_session": None}, "new_low"),
    ({"bars": 251}, "short_bars"), ({"session_date": date(2026, 12, 22)}, "stale_bars"),
])
def test_who_is_listed(change, reason):
    assert engine.price_drop(_facts(**change), S) == reason


def test_no_history_is_no_bars():
    assert engine.price_drop(None, S) == "no_bars"


@pytest.mark.parametrize("change, state", [
    ({}, "breakout"),
    ({"high252": 30.0 / 0.85 + 0.01}, "turning"),                       # over 15 % under the year's high
    ({"sma200": 23.0}, "turning"),                                      # flat is not rising
    ({"sma200": 22.0}, "turning"),                                      # falling, but the close is over the 150-day
    ({"sma200": 22.0, "sma150": 31.0}, "desert"),
    ({"high252": 60.0, "trough": 26.0}, "desert"),                      # under 20 % off the trough
    ({"sma150": None, "sma200": None, "sma200_before": None}, "desert"),
])
def test_chart_state(change, state):
    assert engine.chart(_facts(**change)) == state


def _year(fy, income, shares=None, *, key="diluted_shares", accn="A", filed="2026-02-20", **kw):
    rec = {"fiscal_year": str(fy), "net_income": income, "revenue": 100.0,
           "period_ends": {"net_income": f"{fy}-12-31", "revenue": f"{fy}-12-31"},
           "accn": {"net_income": accn}, "filed": {"net_income": filed}, **kw}
    if shares is not None:
        rec[key] = shares
        rec["accn"][key], rec["filed"][key] = accn, filed
    return rec


def _stage(annual, splits=()):
    return engine.business(annual, [], splits, S)


@pytest.mark.parametrize("income, now, stage", [
    (5.0, 97.0, "confirmed"), (5.0, 98.0, "young"), (5.0, 110.0, "young"), (0.0, 90.0, "not_ignited"),
    (-5.0, 90.0, "not_ignited"),
])
def test_stage(income, now, stage):
    b = _stage([_year(2024, 1.0, 100.0), _year(2025, income, now)])
    assert b["stage"] == stage and b["share_change"] == pytest.approx(now / 100 - 1)
    assert (b["fy_end"], b["filed"]) == ("2025-12-31", "2026-02-20")


def test_a_year_and_quarters_on_two_bases_show_the_fiscal_year_3221():
    """The year says 100, its four quarters 60: a trailing year cut from both would mix two versions."""
    def quarter(end, start, value, ytd_start, months, ytd):
        return {"period": end, "revenue": value, "net_income": value,
                "period_starts": {"revenue": start, "net_income": start},
                "ytd": {f: {"start": ytd_start, "months": months, "val": ytd} for f in ("revenue", "net_income")}}

    def ttm(q1):
        year = _year(2025, 100.0, 90.0, period_starts={"net_income": "2025-01-01", "revenue": "2025-01-01"})
        quarters = [quarter("2025-03-31", "2025-01-01", q1, "2025-01-01", 3, q1),
                    quarter("2025-06-30", "2025-04-01", 25.0, "2025-01-01", 6, q1 + 25),
                    quarter("2025-09-30", "2025-07-01", 25.0, "2025-01-01", 9, q1 + 50),
                    quarter("2025-12-31", "2025-10-01", 25.0, "2025-01-01", 12, q1 + 75),
                    quarter("2026-03-31", "2026-01-01", 30.0, "2026-01-01", 3, 30.0)]
        b = engine.business([_year(2024, 1.0, 100.0), year], quarters, (), S)
        assert (b["stage"], b["net_income"]) == ("confirmed", 100.0)
        return b["ttm_net_income"], b["ttm_end"]

    assert ttm(25.0) == (105.0, "2026-03-31")
    assert ttm(-15.0) == (100.0, "2025-12-31")


def test_no_or_old_annual_report_is_no_data():
    assert _stage([])["stage"] == "no_data"
    assert _stage([_year(2024, 5.0, 100.0)])["stage"] == "no_data"      # ended more than 470 days before
    assert _stage([_year(2024, 1.0), {"fiscal_year": "2025", "revenue": 1.0}])["stage"] == "no_data"


def test_shares_are_never_compared_across_two_bases():
    mixed = [_year(2024, 1.0, 100.0, key="basic_shares"), _year(2025, 5.0, 90.0)]
    assert (_stage(mixed)["stage"], _stage(mixed)["share_note"]) == ("young", "no_common_count")
    gap = [_year(2023, 1.0, 100.0), _year(2025, 5.0, 90.0)]
    assert _stage(gap)["share_note"] == "no_year_before"


def test_a_split_between_two_filings_makes_the_share_change_unknown():
    """A 1-for-10 reverse split plus new shares reads as -87 % when the two counts come from two filings."""
    two = [_year(2024, 1.0, 100.0, accn="OLD", filed="2025-02-20"), _year(2025, 5.0, 60.0)]
    split = [date(2025, 7, 1)]
    assert _stage(two)["stage"] == "confirmed"
    assert (_stage(two, split)["stage"], _stage(two, split)["share_note"]) == ("young", "split_between_filings")
    one = [_year(2024, 1.0, 100.0), _year(2025, 5.0, 60.0)]             # one filing: the filer put both on one basis
    assert _stage(one, split)["stage"] == "confirmed"
    huge = [_year(2024, 1.0, 100.0), _year(2025, 5.0, 13.0)]
    assert _stage(huge)["share_note"] == "implausible"


@pytest.mark.parametrize("chart, stage, column", [
    ("breakout", "confirmed", "aligned"), ("breakout", "young", "aligned"), ("breakout", "not_ignited", "turning"),
    ("breakout", "no_data", "turning"), ("turning", "confirmed", "turning"), ("desert", "confirmed", "desert"),
])
def test_column(chart, stage, column):
    assert engine.column(chart, stage) == column


def test_order_is_column_then_distance_from_the_trough():
    rows = [{"ticker": t, "column": c, "x_trough": x} for t, c, x in
            (("D", "desert", 9.0), ("B", "turning", 1.5), ("A", "aligned", 1.2), ("C", "turning", 3.0))]
    assert [r["ticker"] for r in sorted(rows, key=engine.order)] == ["A", "C", "B", "D"]
