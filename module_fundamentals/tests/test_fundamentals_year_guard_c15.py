"""C15 (avo 12 Dec 2026 21:39 Amsterdam, "A"; Fundamentals code review H1, RC-public #2170): a fiscal year whose stored
quarters miss its annual figure by more than 2 % gives no trailing year; the card reads the fiscal years.

The figures are Fortive's (FTV, CIK 1659166) as the fundamentals store held them on 12 Dec 2026 (deploy backup before
the filer-YTD build), in millions. Fortive spun off Ralliant in June 2025: its FY2024 revenue was restated to 4,080.9
m in the FY2025 10-K, while Q1 and Q2 2024 (1,524.5 and 1,552.4 m) stay as first filed. The trailing year built from
those quarters gave the served card 44.76 % growth and a Rule of 40 of 69.5; the two fiscal years give 1.9 %. Records
are the layer's shape (``core/fundamentals_layer``): discrete quarters, each with its fiscal year to date.
"""
from __future__ import annotations

import pytest

from revenuechaser.core import trailing_year as ty
from revenuechaser.module_fundamentals import pipeline as fp

FIELDS = ("revenue", "operating_cash_flow", "capex")
YEARS = {2024: ("2024-01-01", "2024-12-31"), 2025: ("2025-01-01", "2025-12-31"), 2026: ("2026-01-01", "2026-12-31")}
ANNUAL = {2024: {"revenue": 4080.9, "operating_cash_flow": 1526.8, "capex": 86.1},
          2025: {"revenue": 4159.1, "operating_cash_flow": 1083.2, "capex": 105.1}}
# (start, end, revenue, operating cash flow, capex) per stored quarter
QUARTERS = [
    ("2024-01-01", "2024-03-29", 1524.5, 256.7, 26.4),
    ("2024-03-30", "2024-06-28", 1552.4, 308.9, 29.2),
    ("2024-06-29", "2024-09-27", 1003.7, 459.0, 7.9),
    ("2024-09-28", "2024-12-31", 1072.8, 502.2, 22.6),
    ("2025-01-01", "2025-03-28", 993.1, 241.7, 21.1),
    ("2025-03-29", "2025-06-27", 1016.4, 311.2, 25.0),
    ("2025-06-28", "2025-09-26", 1027.1, 164.4, 28.6),
    ("2025-09-27", "2025-12-31", 1122.5, 365.9, 30.4),
    ("2026-01-01", "2026-04-03", 1069.4, 234.8, 26.6),
    ("2026-04-04", "2026-07-03", 1096.8, 286.2, 28.1),
    ("2026-07-04", "2026-10-02", 1107.5, 313.2, 29.5),
]


def _records(quarters=QUARTERS):
    annual = [{"fiscal_year": y, **vals, "period_starts": {f: YEARS[y][0] for f in FIELDS},
               "period_ends": {f: YEARS[y][1] for f in FIELDS}} for y, vals in ANNUAL.items()]
    quarterly, run = [], {}
    for start, end, *vals in quarters:
        fy = next(y for y, (s, e) in YEARS.items() if s <= start <= e)
        run[fy] = run.get(fy, 0) + 1
        sums = [sum(q[2 + k] for q in quarters if YEARS[fy][0] <= q[0] <= start) for k in range(3)]
        rec = {"period": end, **dict(zip(FIELDS, vals)), "period_starts": {f: start for f in FIELDS}}
        if run[fy] <= 3:
            rec["ytd"] = {f: {"start": YEARS[fy][0], "months": 3 * run[fy], "val": v} for f, v in zip(FIELDS, sums)}
        quarterly.append(rec)
    return annual, quarterly


def _restated(quarters=QUARTERS, **by_end):
    """The quarters with the revenue of the named ends replaced."""
    return [(s, e, by_end.get(e, r), o, c) for s, e, r, o, c in quarters]


# Q1 and Q2 2024 as a restated filing would give them: the four quarters of 2024 then add up to 4,080.9 m.
CONSISTENT = _restated(**{"2024-03-29": 1002.2, "2024-06-28": 1002.2})


def test_a_year_whose_quarters_add_up_is_whole_and_one_that_does_not_is_not():
    annual, quarterly = _records()
    assert ty.year_adds_up(annual[1], quarterly, "revenue") is True            # 2025: 4,159.1 = its four quarters
    assert ty.year_adds_up(annual[0], quarterly, "revenue") is False           # 2024: 4,080.9 against 5,153.4
    assert ty.year_adds_up(annual[0], quarterly, "capex") is True              # the same year, a field that adds up
    # The year to date a trailing year reads: the summed nine months (4,080.6) leave 0.3 m for a fourth quarter of
    # 1,072.8 m; a filer's own restated nine months (3,008.1, C13) reconcile with it, whatever the early quarters say.
    assert ty.year_adds_up(annual[0], quarterly, "revenue", ("2024-09-27", 9, 4080.6)) is False
    assert ty.year_adds_up(annual[0], quarterly, "revenue", ("2024-09-27", 9, 3008.1)) is True
    assert ty.year_adds_up(annual[0], quarterly, "revenue", ("2024-09-27", 8, 3008.1)) is None     # no such length


def test_a_gap_below_one_percent_of_revenue_is_no_restated_year():
    # C53 (avo 26 Dec 2026, "A"): Box's capital expenditure of the year to January 2026 misses its four quarters by
    # 0.25 m, 4 % of the line and 0.02 % of the revenue; Kontoor's revenue misses them by 552 m, 18 %.
    spans = (("2025-02-01", "2025-04-30"), ("2025-05-01", "2025-07-31"),
             ("2025-08-01", "2025-10-31"), ("2025-11-01", "2026-01-31"))

    def adds_up(field, total, parts, revenue):
        year = {"revenue": revenue, field: total,
                "period_starts": {field: spans[0][0]}, "period_ends": {field: spans[3][1]}}
        quarters = [{"period": e, field: v, "period_starts": {field: s}} for (s, e), v in zip(spans, parts)]
        return ty.year_adds_up(year, quarters, field)

    box = (0.311, 1.863, 1.726, 1.922)
    assert adds_up("capex", 6.074, box, 1177.253) is True
    assert adds_up("capex", 6.074, box, 20.0) is False                    # the same gap, over 1 % of the revenue
    assert adds_up("capex", 6.074, box, None) is False                              # no revenue: 2 % of the line alone
    assert adds_up("revenue", 3152.456, (423.001, 492.632, 666.472, 1018.081), 3152.456) is False


def test_a_year_that_cannot_be_told_is_none():
    annual, quarterly = _records()
    assert ty.year_adds_up(annual[0], quarterly[1:], "revenue") is None         # three quarters of 2024
    quarterly[0]["preliminary"] = ["revenue"]
    assert ty.year_adds_up(annual[0], quarterly, "revenue") is None             # a UW preliminary quarter is no quarter
    assert ty.year_adds_up({"revenue": 0.0, "period_starts": {"revenue": "2024-01-01"},
                            "period_ends": {"revenue": "2024-12-31"}}, quarterly, "revenue") is None


def test_ftv_reads_the_fiscal_years_not_the_mixed_trailing_year():
    annual, quarterly = _records()
    point, growth, why = fp._ro40_point(quarterly, annual)
    assert (point, growth, why) == (None, None, "prior_year_inconsistent")
    t = fp._ttm_metrics(quarterly, annual)
    assert t["ro40_basis"] == "FY"
    assert t["rev_growth_ttm"] == pytest.approx(4159.1 / 4080.9 - 1)                # 1.92 %, not 44.76 %
    assert t["fcf_margin"] == pytest.approx((1083.2 - 105.1) / 4159.1)
    assert t["ro40"] == pytest.approx(25.43, abs=0.01)                              # under the line: no Rule of 40 card


def test_the_same_quarters_restated_keep_the_trailing_year():
    annual, quarterly = _records(CONSISTENT)
    assert ty.year_adds_up(annual[0], quarterly, "revenue") is True                  # 2024 now adds up to 4,080.9
    point, growth, why = fp._ro40_point(quarterly, annual)
    assert why is None and point is not None
    # TTM 4,159.1 + 3,273.7 - 3,036.6 = 4,396.2 against 4,080.9 + 3,036.6 - 3,008.1 = 4,109.4
    assert growth == pytest.approx(4396.2 / 4109.4 - 1)                             # 6.98 %
    assert fp._ttm_metrics(quarterly, annual)["ro40_basis"] == "TTM"


def test_an_anchor_year_that_does_not_add_up_gives_no_trailing_year():
    # Q1 2025 as first filed (1,474.2 m, before the spin-off): the 2025 quarters no longer add up to 4,159.1 m.
    annual, quarterly = _records(_restated(CONSISTENT, **{"2025-03-28": 1474.2}))
    assert fp._ro40_point(quarterly, annual)[2] == "year_inconsistent"


def test_only_the_boards_that_ask_check_the_year():
    # Asymmetric Growth and the watchlists call ``trailing_year`` without ``whole_years``: they keep today's record.
    annual, quarterly = _records(_restated(CONSISTENT, **{"2025-03-28": 1474.2}))
    assert ty.trailing_year(annual, quarterly, 1, ("revenue",)) is not None
    assert ty.trailing_year(annual, quarterly, 1, ("revenue",), whole_years=("revenue",)) is None
    annual, quarterly = _records(CONSISTENT)
    assert ty.trailing_year(annual, quarterly, 1, ("revenue",), whole_years=("revenue",)) is not None


def test_fundamentals_quality_year_asks_for_whole_years():
    # Grok review of PR 2178: lock the Fundamentals call itself, not only the helper. Q1 2025 as first filed: the
    # anchor year no longer adds up, so Quality's trailing year is refused; restated, it is built.
    annual, quarterly = _records(_restated(CONSISTENT, **{"2025-03-28": 1474.2}))
    assert fp._quality_ttm(annual, quarterly, 1) is None
    annual, quarterly = _records(CONSISTENT)
    assert fp._quality_ttm(annual, quarterly, 1)["revenue"] == pytest.approx(4396.2)
