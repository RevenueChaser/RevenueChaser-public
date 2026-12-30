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


def test_a_year_is_judged_the_same_way_and_one_before_the_first_to_show_both_by_that_one():
    """Akanda had no minority owners until 2025, and its report of that year emptied every year to 2023."""
    facts = _facts(**{OWN: [_year(y, 10.0) for y in (2020, 2021, 2022, 2024)],
                      GROUP: [_year(y, 40.0 if y == 2021 else 10.0) for y in range(2019, 2025)]})
    assert _annual(facts) == {str(y): 10.0 for y in range(2019, 2025)}


def test_before_a_listing_a_year_and_a_quarter_stay_empty():
    """Before a listing only the group's profit exists: Westlake Chemical Partners' first quarter of 2014 is 143.9 m,
    its shareholders' part of that whole year 13.6 m. Its quarters show the two equal until the listing in August."""
    years = {OWN: [_year(y, 10.0) for y in (2014, 2015)], GROUP: [_year(y, 400.0) for y in (2013, 2014, 2015)]}
    assert _annual(_facts(**years)) == {"2014": 10.0, "2015": 10.0}
    quarters = _joined({GROUP: [_quarter(2014, 1, 143.9)]}, _both(2014, 2, 153.8, 153.8), _both(2014, 3, 9.0, 118.0))
    assert _quarterly(quarters) == {"2014-06-30": 153.8, "2014-09-30": 9.0}


def test_a_year_before_the_first_that_shows_both_is_less_the_minority_part_it_files_under_another_tag():
    """Global Partners 2013: the group's 41.1 m, its shareholders' 42.6 m."""
    facts = _facts(**{GROUP: [_year(2013, 41.1), _year(2014, 60.0), _year(2015, 70.0)],
                      OWN: [_year(2014, 60.0), _year(2015, 50.0)],
                      "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest": [_year(2013, -1.5)]})
    assert _annual(facts) == {"2013": 42.6, "2014": 60.0, "2015": 50.0}


def test_the_newer_periods_of_a_filer_that_stopped_filing_the_shareholders_part_stay_filled():
    facts = _facts(**{OWN: [_year(2023, 10.0)], GROUP: [_year(y, 40.0) for y in (2023, 2024, 2025)]})
    assert _annual(facts) == {"2023": 10.0, "2024": 40.0, "2025": 40.0}


# ── the minority owners' part under another tag (#3035) ─────────────────────

LINE, DIVIDENDS = "NetIncomeLossAvailableToCommonStockholdersBasic", "PreferredStockDividendsIncomeStatementImpact"
REDEEMABLE = "NetIncomeLossAttributableToRedeemableNoncontrollingInterest"
NONREDEEMABLE = "NetIncomeLossAttributableToNonredeemableNoncontrollingInterest"
UNITS = "NoncontrollingInterestInNetIncomeLossOperatingPartnerships"


def _of_2025(**values: float) -> tuple:
    rec, = se.extract_annual(_facts(**{tag: [_year(2025, val)] for tag, val in values.items()}))
    return rec["net_income"], rec["net_income_from"]


@pytest.mark.parametrize("parts", [
    {NONREDEEMABLE: 30.0},
    {REDEEMABLE: 32.0, NONREDEEMABLE: -2.0},
    {"IncomeLossAttributableToNoncontrollingInterest": 30.0},
    {UNITS + "Nonredeemable": 25.0, "NoncontrollingInterestInNetIncomeLossPreferredUnitHoldersNonredeemable": 5.0},
    {"MinorityInterestInNetIncomeLossOperatingPartnerships": 30.0},
    {"IncomeLossFromContinuingOperationsAttributableToNoncontrollingEntity": 30.0},
])
def test_the_minority_part_is_read_from_every_tag_filers_put_it_under(parts):
    assert _of_2025(**{GROUP: 40.0}, **parts) == (10.0, se.LESS_MINORITY)


@pytest.mark.parametrize("filed, expected", [
    # Highwoods 2025: the first tag has the wrong sign, and the line is after the preferred dividends.
    ({GROUP: 162.650, REDEEMABLE: -3.112, UNITS + "Redeemable": 3.112, LINE: 157.253, DIVIDENDS: 2.359},
     (159.538, se.LESS_MINORITY)),
    # CubeSmart's quarter to September 2021: the first tag holds a small piece of the part.
    ({GROUP: 90.569, NONREDEEMABLE: -0.230, UNITS + "Redeemable": 3.149, UNITS + "Nonredeemable": -0.230, LINE: 87.650},
     (87.650, se.LESS_MINORITY)),
    # A line of nothing says nothing.
    ({GROUP: 40.0, NONREDEEMABLE: 30.0, LINE: 0.0}, (10.0, se.LESS_MINORITY)),
])
def test_the_line_the_eps_stands_on_says_which_part_to_take(filed, expected):
    value, source = _of_2025(**filed)
    assert (pytest.approx(value), source) == expected


def test_dividends_declared_for_another_quarter_do_not_prove_the_groups_profit():
    """Edison, September 2023: its EPS stands on 155 m after 27 m of dividends, and it declared 53 m. 155 + 53 is near
    the group's 212 m by chance. A filer with the declared dividends alone is still proven by them."""
    declared, filed = "DividendsPreferredStock", {GROUP: 212.0, LINE: 155.0}
    assert _middle(**filed, **{DIVIDENDS: 27.0, declared: 53.0}) is None
    assert _middle(**filed, **{declared: 53.0}) == 212.0


def test_a_plain_part_of_nothing_gives_way_to_the_one_the_line_proves():
    """Estee Lauder's 10-K of 2024 files 0 under the plain tag and 19 m under the redeemable one; its EPS stands on 390 m.
    Without that line the 0 stands."""
    filed = {GROUP: 409.0, PART: 0.0, REDEEMABLE: 19.0}
    assert _of_2025(**filed, **{LINE: 390.0}) == (390.0, se.LESS_MINORITY)
    assert [_of_2025(**filed, **line) for line in ({}, {LINE: 409.0}, {LINE: 300.0})] == [(409.0, se.LESS_MINORITY)] * 3


def test_a_tag_that_is_no_part_of_the_profit_is_not_taken_off():
    other = "NoncontrollingInterestInNetIncomeLossOtherNoncontrollingInterestsRedeemable"
    diluted = "NetIncomeLossAvailableToCommonStockholdersDiluted"
    group = se.GROUP_ALONE
    # Avis Budget 2016: the line is the group's profit. With a line of 158 the same 5 m is a part.
    assert [_of_2025(**{GROUP: 163.0, other: 5.0, diluted: line}) for line in (163.0, 158.0)] == [
        (163.0, group), (158.0, se.LESS_MINORITY)]
    # Enovis 2024: the tag repeats the whole loss, and there is no line.
    assert _of_2025(**{GROUP: -824.8, NONREDEEMABLE: -824.8}) == (-824.8, group)
    # ManpowerGroup: 97.0 is its owners' profit and the group's in March 2018, with 1.2 m under a tag that is a cost.
    cost = "IncomeLossAttributableToNoncontrollingInterest"
    facts = _joined(_both(2018, 1, 97.0, 97.0), _both(2018, 2, 143.4, 143.4),
                    {GROUP: [_quarter(2015, 1, 65.7), _quarter(2017, 1, 74.4)]})
    facts["facts"]["us-gaap"][cost] = {"units": {"USD": [
        _quarter(2017, 1, 2.2), _quarter(2018, 1, 1.2), _quarter(2018, 2, 1.0)]}}
    assert _quarterly(facts) == {"2015-03-31": 65.7, "2017-03-31": 74.4, "2018-03-31": 97.0, "2018-06-30": 143.4}


def _middle(**filed: float) -> float | None:
    """The quarter to June 2026 of a filer whose quarters around it show 40 m for the group and 10 m for its owners."""
    facts = _joined(_both(2026, 1, 10.0, 40.0), _both(2026, 3, 10.0, 40.0))
    for tag, val in filed.items():
        facts["facts"]["us-gaap"].setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(_quarter(2026, 2, val))
    return _quarterly(facts).get("2026-06-30")


def test_a_part_no_line_proves_opens_no_period_the_groups_figure_may_not_fill():
    # Janus Living's first quarter of 2026: 27.9 m less -3.5 m, and the line says -8.6 m.
    assert _middle(**{GROUP: 27.9, NONREDEEMABLE: -3.5, LINE: -8.6}) is None
    assert _middle(**{GROUP: 27.9, NONREDEEMABLE: -3.5}) is None
    assert _middle(**{GROUP: 27.9, NONREDEEMABLE: 20.0, LINE: 7.9}) == pytest.approx(7.9)


def test_a_line_that_equals_the_groups_profit_says_there_is_no_minority_part():
    assert _middle(**{GROUP: 40.0}) is None
    assert _middle(**{GROUP: 40.0, LINE: 39.9}) == 40.0
    # It does not empty a newer quarter without a line (Hudson Pacific Properties, June 2025).
    facts = _joined(_both(2025, 1, 10.0, 40.0), {GROUP: [_quarter(2025, 2, 50.0), _quarter(2025, 3, 60.0)]})
    facts["facts"]["us-gaap"][LINE] = {"units": {"USD": [_quarter(2025, 3, 60.0)]}}
    assert _quarterly(facts) == {"2025-03-31": 10.0, "2025-06-30": 50.0, "2025-09-30": 60.0}


def test_a_tag_that_repeats_the_whole_profit_with_the_sign_turned_round_is_no_part():
    """Calumet has no minority owners and files its own profit under the last tag, some quarters with the other sign:
    taken off, its -146.1 m of March 2021 became -292.2 m, and other quarters went empty."""
    turned = "IncomeLossFromContinuingOperationsAttributableToNoncontrollingEntity"
    profits = {1: -146.1, 2: -78.4, 3: 9.4}
    facts = _facts(**{GROUP: [_quarter(2026, q, val) for q, val in profits.items()],
                      turned: [_quarter(2026, q, val if q == 3 else -val) for q, val in profits.items()]})
    assert _quarterly(facts) == {"2026-03-31": -146.1, "2026-06-30": -78.4, "2026-09-30": 9.4}


def test_a_line_far_from_the_groups_profit_keeps_it_out_of_a_period_its_neighbours_open():
    """Bausch Health's 10-Qs of 2012 file 183.0 m as the profit of September 2011, and its EPS stands on 40.9 m."""
    def middle(line: float | None) -> float | None:
        facts = _joined(_both(2024, 1, 10.0, 40.0), {GROUP: [_quarter(2025, q, val) for q, val in (
            (1, 40.0), (2, 183.0), (3, 50.0))]}, _both(2026, 1, 10.0, 40.0))
        facts["facts"]["us-gaap"][LINE] = {"units": {"USD": [
            _quarter(2025, q, val) for q, val in ((1, 40.0), (2, line), (3, 50.0)) if val is not None]}}
        return _quarterly(facts).get("2025-06-30")
    assert [middle(line) for line in (40.9, 170.0, None)] == [None, 183.0, 183.0]


def test_a_mistyped_period_end_of_the_groups_profit_is_no_second_quarter():
    """#3091: Smith-Midland's 10-Q ends its half-year on 23 June 2025, a week before the quarter it reports."""
    facts = _joined(_both(2025, 1, 3.3, 3.3), _both(2025, 2, 4.2, 4.2), _both(2025, 3, 2.9, 2.9))
    rows = facts["facts"]["us-gaap"][GROUP]["units"]["USD"]
    rows.append(_f("2025-01-01", "2025-06-23", 0.0, "2025-08-14", "q-2025-2", fp="Q2"))
    assert _quarterly(facts) == {"2025-03-31": 3.3, "2025-06-30": 4.2, "2025-09-30": 2.9}
    # Eastern's quarter is the one of 30 December 2023, where its revenue stands; its own tag says the 31st.
    facts = _facts(**{OWN: [_f("2023-10-01", "2023-12-31", 3.5, "2024-03-14", "k-2023", fp="Q4")],
                      GROUP: [_f("2023-10-01", "2023-12-30", 3.5, "2024-03-14", "k-2023", fp="Q4")],
                      "Revenues": [_f("2023-10-01", "2023-12-30", 52.4, "2024-03-14", "k-2023", fp="Q4")]})
    assert _quarterly(facts) == {"2023-12-30": 3.5, "2023-12-31": 3.5}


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
