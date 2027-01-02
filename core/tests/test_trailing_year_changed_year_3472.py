"""#3472: a company that changed its fiscal year keeps a trailing year that ends on its newest quarter.

AnaptysBio (ANAB) closed its years in December until 2025, filed a 10-KT for the half year to 30 June 2026, and its
report of September 2026 opens the year 2027. Its last twelve months stood still at June: 237.6 m of revenue, where the
last four quarters are 191.6 m. The figures are the company's own, from its SEC filings, in dollars.

The guards stand inside the tests of the rule they guard, because ``scripts/red_on_base.py`` asks every new test to be
red on the merge-base and they hold there already.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import fundamentals_layer, trailing_year

FLOWS = ("revenue", "net_income")
# (end of the quarter, revenue, net income); a fourth quarter is the year less its nine months, as the store derives it.
QUARTERS = [
    ("2024-09-30", 30_017_000, -32_851_000), ("2024-12-31", 43_113_000, -21_784_000),
    ("2025-03-31", 27_771_000, -39_329_000), ("2025-06-30", 22_263_000, -38_630_000),
    ("2025-09-30", 76_320_000, 15_113_000), ("2025-12-31", 108_249_000, 49_614_000),
    ("2026-03-31", 25_556_000, -52_884_000), ("2026-06-30", 27_488_000, 183_880_000),
    ("2026-09-30", 30_274_000, 3_876_000)]
YEARS = [("2024-01-01", "2024-12-31", 91_280_000, -145_231_000), ("2025-01-01", "2025-12-31", 234_603_000, -13_232_000)]
CHANGE = "2026-06-30"           # the 10-KT gives a balance sheet on this day and no twelve months


def _row(field, start, end, value, **kw):
    return {"field": field, "period_start": start and date.fromisoformat(start), "period_end": date.fromisoformat(end),
            "value": value, "unit": "USD", **kw}


def _company(quarters=QUARTERS, years=YEARS, sheet=CHANGE, preliminary=()):
    """``(annual, quarterly)`` as the layer serves them, from rows of the store."""
    annual_rows = [_row(f, start, end, v, fiscal_year=int(end[:4]))
                   for start, end, *vals in years for f, v in zip(FLOWS, vals)]
    if sheet:
        annual_rows.append(_row("cash", None, sheet, 1.0, fiscal_year=int(sheet[:4])))
    rows = []
    for end, *vals in quarters:
        month = date.fromisoformat(end).replace(day=1)
        start = ((month - timedelta(days=1)).replace(day=1) - timedelta(days=1)).replace(day=1).isoformat()
        rows += [_row(f, start, end, v, preliminary=(end, f) in preliminary) for f, v in zip(FLOWS, vals)]
    return (fundamentals_layer._annual_records(annual_rows),
            fundamentals_layer._quarterly_records(rows, annual_rows)[0])


def _ttm(company, i=1, **kw):
    return trailing_year.trailing_year(*company, i, FLOWS, whole_years=FLOWS, **kw)


def test_after_a_change_of_the_year_the_last_four_quarters_are_the_trailing_year():
    got = _ttm(_company())
    assert (got["period"], got["revenue"], got["net_income"]) == ("2026-09-30", 191_567_000, 184_486_000)
    assert got["period_ends"] == {f: "2026-09-30" for f in FLOWS}
    # And so until the first full new year is filed: one quarter more, twelve months after the last full year.
    later = _ttm(_company([*QUARTERS, ("2026-12-31", 31_000_000, 4_000_000)]))
    assert (later["period"], later["revenue"]) == ("2026-12-31", 114_318_000)

    def stays_at_june(company):
        old = _ttm(company)
        assert (old["period"], old["months"], old["revenue"]) == ("2026-06-30", 6, 237_613_000)

    # A gap in the four quarters, or a figure of Unusual Whales ahead of the filing: the old answer, to the change.
    stays_at_june(_company([q for q in QUARTERS if q[0] != "2025-12-31"]))
    stays_at_june(_company(preliminary={("2026-09-30", "revenue")}))
    stays_at_june(_company(preliminary={("2026-09-30", "net_income")}))


def test_the_trailing_year_a_year_before_is_four_quarters_too():
    """Asymmetric Growth compares the trailing year with the one a year earlier, on the same ``months``."""
    company = _company()
    now = _ttm(company)
    before = _ttm(company, 0, months=now["months"], near=trailing_year.year_before(now["period"]))
    assert (before["period"], before["revenue"]) == ("2025-09-30", 169_467_000)
    why = []
    assert _ttm(company, 0, months=now["months"], near="2024-12-31", why=why) is None and why, "two quarters are no year"


def test_only_a_change_of_the_year_adds_up_four_quarters():
    assert _ttm(_company())["months"] == trailing_year.FOUR_QUARTERS
    # No change: September is the ninth month of the year, and the trailing year is the old rule's. The same twelve months.
    plain = _ttm(_company(sheet=None))
    assert (plain["period"], plain["months"], plain["revenue"]) == ("2026-09-30", 9, 191_567_000)
    # A whole year on, a balance sheet alone is a year whose figures are missing (Wolfspeed and WW, out of bankruptcy):
    # no sum runs over it. The last full year here is 2024, the sheet stands on 31 December 2025.
    missing = _ttm(_company(years=YEARS[:1], sheet="2025-12-31"), 0)
    assert missing is None or missing["months"] != trailing_year.FOUR_QUARTERS
    # A full year after the change ends it: the older year keeps the old rule.
    after = [*YEARS, ("2025-07-01", "2026-06-30", 237_613_000, 195_723_000)]
    done = _ttm(_company(years=after, sheet=None))
    assert done is None or done["months"] != trailing_year.FOUR_QUARTERS
