"""#2894: ``net_income`` is the part of the company's own shareholders, in every period.

``NetIncomeLoss`` is their part; ``ProfitLoss`` also holds the minority owners'. The extraction took the tag with the
longer or newer series, so 313 filers got the group's profit in their newest year or quarter (SEC facts, 25 Dec 2026).
The group's profit has a field of its own, ``net_income_incl_minority``.

Synthetic companyfacts only, no network.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar as se
from revenuechaser.core.tests.test_sec_edgar_quarters_158 import _f, _facts, _q

OWN, GROUP, PART = "NetIncomeLoss", "ProfitLoss", "NetIncomeLossAttributableToNoncontrollingInterest"
ENDS = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
STARTS = {1: "01-01", 2: "04-01", 3: "07-01", 4: "10-01"}


def _year(year: int, val: float, **kw) -> dict:
    return _f(f"{year}-01-01", f"{year}-12-31", val, kw.pop("filed", f"{year + 1}-02-15"), kw.pop("accn", f"k-{year}"),
              form="10-K", fp="FY", **kw)


def _quarter(year: int, q: int, val: float, filed: str | None = None, accn: str | None = None) -> dict:
    return _f(f"{year}-{STARTS[q]}", f"{year}-{ENDS[q]}", val, filed or f"{year}-{3 * q + 1:02d}-28",
              accn or f"q-{year}-{q}", fp=f"Q{q}")


def _to_date(year: int, q: int, val: float) -> dict:
    return _f(f"{year}-01-01", f"{year}-{ENDS[q]}", val, f"{year}-{3 * q + 1:02d}-28", f"q-{year}-{q}", fp=f"Q{q}")


def _annual(facts: dict) -> dict:
    return {r["fiscal_year"]: r["net_income"] for r in se.extract_annual(facts) if r["net_income"] is not None}


def _quarterly(facts: dict) -> dict:
    return {p: r["net_income"] for p, r in _q(facts).items() if r["net_income"] is not None}


# ── which figure a period gets ──────────────────────────────────────────────

def test_the_shareholders_part_is_read_where_both_are_filed_though_the_group_series_is_longer():
    facts = _facts(**{OWN: [_year(y, 10.0) for y in (2024, 2025)], GROUP: [_year(y, 40.0) for y in range(2022, 2026)]})
    assert _annual(facts) == {"2024": 10.0, "2025": 10.0}
    facts = _facts(**{OWN: [_quarter(2026, q, 10.0) for q in (2, 3)],
                      GROUP: [_quarter(2026, q, 40.0) for q in (1, 2, 3)]})
    assert _quarterly(facts) == {"2026-06-30": 10.0, "2026-09-30": 10.0}


def test_without_it_the_minority_part_comes_off_the_groups_profit():
    facts = _facts(**{GROUP: [_year(2025, 40.0)], PART: [_year(2025, 30.0, filed="2026-04-01", accn="k-2025-a")]})
    rec, = se.extract_annual(facts)
    assert rec["net_income"] == 10.0 and rec["net_income_from"] == se.LESS_MINORITY
    # The later of the two filings, and no year-to-date difference.
    assert (rec["filed"]["net_income"], rec["accn"]["net_income"]) == ("2026-04-01", "k-2025-a")
    assert "derived" not in rec


def test_a_loss_of_the_shareholders_beside_a_profit_of_the_group():
    assert _annual(_facts(**{GROUP: [_year(2025, 5.0)], PART: [_year(2025, 8.0)]})) == {"2025": -3.0}


def test_only_the_minority_part_of_the_same_span_is_taken_off():
    other = _f("2025-02-01", "2025-12-31", 30.0, "2026-02-15", "k-2025", form="10-K", fp="FY")
    assert _annual(_facts(**{GROUP: [_year(2024, 40.0), _year(2025, 40.0)], PART: [_year(2024, 30.0), other]})) == {
        "2024": 10.0, "2025": 40.0}


def test_a_filer_with_no_minority_owners_keeps_its_only_figure_in_both_fields():
    for rec in se.extract_annual(_facts(**{GROUP: [_year(y, 40.0) for y in (2024, 2025)]})):
        assert (rec["net_income"], rec["net_income_incl_minority"], rec["net_income_from"]) == (40.0, 40.0, se.GROUP_ALONE)


@pytest.mark.parametrize("group, middle", [(40.0, {}), (10.05, {"2026-06-30": 10.05})])
def test_a_quarter_with_the_groups_figure_alone_is_filled_only_when_the_two_are_one_quantity(group, middle):
    facts = _facts(**{OWN: [_quarter(2026, q, 10.0) for q in (1, 3)],
                      GROUP: [_quarter(2026, q, group) for q in (1, 2, 3)]})
    assert _quarterly(facts) == {"2026-03-31": 10.0, **middle, "2026-09-30": 10.0}


def _both(year: int, q: int, own: float, group: float) -> dict:
    return {OWN: [_quarter(year, q, own)], GROUP: [_quarter(year, q, group)]}


def _joined(*parts: dict) -> dict:
    return _facts(**{tag: [f for part in parts for f in part.get(tag, [])] for tag in (OWN, GROUP, PART)})


def test_the_nearest_quarters_that_show_both_decide_not_a_gap_of_years_ago():
    """#2981: Parker-Hannifin files only the group's 845 m for the quarter to 31 Dec 2025, and the quarters around it
    show the two figures equal. A real minority part years earlier left it empty, and the trailing year with it."""
    filled = {}
    for before, after in ((808.0, 904.0), (820.0, 904.0), (830.0, 904.0), (808.0, 917.0), (808.0, 930.0)):
        facts = _joined(_both(2021, 1, 700.0, 900.0), _both(2025, 3, 808.0, before),
                        {GROUP: [_quarter(2025, 4, 845.0)]}, _both(2026, 1, 904.0, after))
        rec = _q(facts).get("2025-12-31") or {}
        filled[before, after] = (rec.get("net_income"), rec.get("net_income_from"))
    yes, no = (845.0, se.GROUP_ALONE), (None, None)
    # 2 % is the line: 820 and 917 are 1.5 % and 1.4 % off, 830 and 930 are 2.7 % and 2.8 %.
    assert filled == {(808.0, 904.0): yes, (820.0, 904.0): yes, (830.0, 904.0): no, (808.0, 917.0): yes,
                      (808.0, 930.0): no}


def test_a_neighbour_counts_through_the_minority_part_it_files():
    """Ball files no ``NetIncomeLoss``: its quarter to June 2026 shows 223 m less 2 m, so March's 205 m stands."""
    facts = _joined({GROUP: [_quarter(2025, 2, 215.0), _quarter(2025, 4, 200.0), _quarter(2026, 1, 205.0),
                             _quarter(2026, 2, 223.0)],
                     PART: [_quarter(2025, 2, 90.0), _quarter(2025, 4, 0.0), _quarter(2026, 2, 2.0)]})
    assert _quarterly(facts) == {"2025-06-30": 125.0, "2025-12-31": 200.0, "2026-03-31": 205.0, "2026-06-30": 221.0}


def test_a_year_is_judged_the_same_way_and_one_before_the_first_to_show_both_stays_empty():
    """Before a listing only the group's profit exists: Westlake Chemical Partners' first quarter of 2014 is 143.9 m,
    its shareholders' part of that whole year 13.6 m."""
    facts = _facts(**{OWN: [_year(y, 10.0) for y in (2020, 2021, 2022, 2024)],
                      GROUP: [_year(y, 40.0 if y == 2021 else 10.0) for y in range(2019, 2025)]})
    assert _annual(facts) == {"2020": 10.0, "2021": 10.0, "2022": 10.0, "2023": 10.0, "2024": 10.0}


def test_the_newer_periods_of_a_filer_that_stopped_filing_the_shareholders_part_stay_filled():
    facts = _facts(**{OWN: [_year(2023, 10.0)], GROUP: [_year(y, 40.0) for y in (2023, 2024, 2025)]})
    assert _annual(facts) == {"2023": 10.0, "2024": 40.0, "2025": 40.0}


# ── the minority owners' part under another tag (#3035) ─────────────────────

LINE = "NetIncomeLossAvailableToCommonStockholdersBasic"


@pytest.mark.parametrize("parts", [
    {"NetIncomeLossAttributableToNonredeemableNoncontrollingInterest": 30.0},
    {"NetIncomeLossAttributableToRedeemableNoncontrollingInterest": 32.0,
     "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest": -2.0},
    {"IncomeLossAttributableToNoncontrollingInterest": 30.0},
    {"NoncontrollingInterestInNetIncomeLossOperatingPartnershipsNonredeemable": 25.0,
     "NoncontrollingInterestInNetIncomeLossPreferredUnitHoldersNonredeemable": 5.0},
    {"MinorityInterestInNetIncomeLossOperatingPartnerships": 30.0},
    # Two sets say the same thing twice: only the first is taken off.
    {PART: 30.0, "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest": 30.0},
])
def test_the_minority_part_is_found_under_every_tag_filers_use_and_taken_off_once(parts):
    rec, = se.extract_annual(_facts(**{GROUP: [_year(2025, 40.0)], **{t: [_year(2025, v)] for t, v in parts.items()}}))
    assert (rec["net_income"], rec["net_income_from"]) == (10.0, se.LESS_MINORITY)


@pytest.mark.parametrize("more, net_income, source", [
    ({}, 10.0, se.COMMON),
    # The tagged part is not the whole: a redemption adjustment, as FirstService files.
    ({"NetIncomeLossAttributableToRedeemableNoncontrollingInterest": [_year(2025, 20.0)]}, 10.0, se.COMMON),
    # The plain tag is the whole part, so the line's difference is something else.
    ({PART: [_year(2025, 20.0)]}, 20.0, se.LESS_MINORITY),
    # Preferred dividends are off the line, and net income is before them.
    ({"PreferredStockDividendsIncomeStatementImpact": [_year(2025, 5.0)]}, 40.0, se.GROUP_ALONE),
])
def test_the_line_the_eps_stands_on_is_the_shareholders_part_of_a_filer_without_preferred_stock(more, net_income, source):
    rec, = se.extract_annual(_facts(**{GROUP: [_year(2025, 40.0)], LINE: [_year(2025, 10.0)], **more}))
    assert (rec["net_income"], rec["net_income_from"]) == (net_income, source)


def test_an_eps_line_that_equals_the_groups_profit_says_there_is_no_minority_part():
    facts = _joined(_both(2026, 1, 10.0, 40.0), {GROUP: [_quarter(2026, 2, 40.0)]}, _both(2026, 3, 10.0, 40.0))
    assert "2026-06-30" not in _quarterly(facts)
    facts["facts"]["us-gaap"][LINE] = {"units": {"USD": [_quarter(2026, 2, 39.9)]}}
    assert _quarterly(facts)["2026-06-30"] == 40.0


# ── the fourth quarter, and the year to date beside a quarter ───────────────

def test_a_fourth_quarter_comes_from_the_shareholders_year_less_their_nine_months():
    facts = _facts(**{OWN: [_to_date(2025, 3, 30.0), _year(2025, 45.0)],
                      GROUP: [_to_date(2025, 3, 120.0), _year(2025, 170.0)]})
    rec = _q(facts)["2025-12-31"]
    assert (rec["net_income"], rec["net_income_incl_minority"]) == (15.0, 50.0)
    assert {"net_income", "net_income_incl_minority"} <= set(rec["derived"])


def test_a_computed_fourth_quarter_is_derived_and_its_year_to_date_is_computed_too():
    facts = _facts(**{GROUP: [_to_date(2025, 3, 120.0), _year(2025, 170.0)],
                      PART: [_to_date(2025, 3, 90.0), _year(2025, 125.0)]})
    rec = _q(facts)["2025-12-31"]
    assert rec["net_income"] == 50.0 - 35.0 and "net_income" in rec["derived"]
    assert rec["ytd"]["net_income"] == {"months": 12, "start": "2025-01-01", "val": 45.0}


@pytest.mark.parametrize("form", ["DEF 14A", "PRE 14A", "DEFM14A", "DEF 14C"])
def test_a_fourth_quarter_never_comes_from_a_proxy_statements_pay_table(form):
    """#2897: Medline's proxy of April 2026 tags the year's 1,157 m as 1,157 bn: the fourth quarter came out at 1,156 bn."""
    proxy = {**_year(2025, 45_000.0, filed="2026-04-23", accn="proxy"), "form": form, "fp": None}
    facts = _facts(**{OWN: [_to_date(2025, 3, 30.0), _year(2025, 45.0), proxy]})
    rec = _q(facts)["2025-12-31"]
    assert (rec["net_income"], rec["filed"]["net_income"]) == (15.0, "2026-02-15")
    assert rec["ytd"]["net_income"]["val"] == 45.0


def test_a_computed_quarter_of_two_reported_ones_is_reported_and_has_no_year_to_date_of_one_part_only():
    facts = _facts(**{GROUP: [_quarter(2025, 2, 40.0), _to_date(2025, 2, 75.0)], PART: [_quarter(2025, 2, 30.0)]})
    rec = _q(facts)["2025-06-30"]
    assert rec["net_income"] == 10.0 and "net_income" not in rec.get("derived", [])
    assert "net_income" not in rec["ytd"]


# ── the group's profit, a field of its own ──────────────────────────────────

def test_the_groups_profit_is_its_own_field_and_absent_where_none_is_filed():
    facts = _facts(**{OWN: [_year(2024, 10.0), _year(2025, 11.0)], GROUP: [_year(2025, 40.0)]})
    old, new = se.extract_annual(facts)
    assert "net_income_incl_minority" not in old
    assert (new["net_income"], new["net_income_incl_minority"]) == (11.0, 40.0)


def test_the_groups_profit_opens_no_record_and_moves_no_period_end():
    facts = _facts(**{OWN: [_quarter(2026, q, 10.0) for q in (1, 3)],
                      GROUP: [_quarter(2026, q, 40.0) for q in (1, 2, 3)]})
    assert list(_q(facts)) == ["2026-03-31", "2026-09-30"]
    rec, = se.extract_annual(_facts(**{OWN: [_year(2025, 10.0)], GROUP: [_year(2025, 40.0)]}))
    assert rec["period_ends"] == {"net_income": "2025-12-31"}
