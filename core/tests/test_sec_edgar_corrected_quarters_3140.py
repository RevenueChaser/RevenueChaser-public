"""#3140: a quarter that the company corrects in its 10-K is served corrected, not as the 10-Q first reported it.

Synthetic companyfacts payloads, no network. The figures of the first test are Driven Brands' revenue of 2025, in
millions; the others are made up.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar as se

ENDS = (("2025-01-01", "2025-03-31"), ("2025-04-01", "2025-06-30"), ("2025-07-01", "2025-09-30"),
        ("2025-10-01", "2025-12-31"))
YEAR = ("2025-01-01", "2025-12-31")
FILED = ("2025-05-05", "2025-08-05", "2025-11-05")
REV, REV_ALT = "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"
M = 1e6


def _f(span, val, filed, form="10-Q", fp="Q1"):
    return {"start": span[0], "end": span[1], "val": val * M, "form": form, "fp": fp, "filed": filed,
            "accn": f"{filed}-{form}"}


def _ten_qs(values):
    return [_f(span, v, filed, fp=f"Q{i}") for i, (span, v, filed) in enumerate(zip(ENDS, values, FILED), 1)]


def _ten_k(values, year, filed="2026-02-20", form="10-K"):
    """A 10-K with its quarterly note; a None in ``values`` is a quarter the note leaves out."""
    return [_f(span, v, filed, form, "FY") for span, v in zip(ENDS, values) if v is not None] + [
        _f(YEAR, year, filed, form, "FY")]


def _served(field="revenue", **tags):
    facts = {"entityName": "Synthetic Co",
             "facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}}}
    return [None if (v := r.get(field)) is None else round(v / M, 6)
            for r in sorted(se.extract_quarterly(facts), key=lambda r: r["period"])]


def test_the_quarters_a_10k_corrects_are_served_and_add_up_to_its_year():
    later = (460.0, 470.0, 479.511, 452.927)
    rows = _ten_qs((516.0, 551.0, 535.684)) + _ten_k(later, 1862.438)
    assert _served(Revenues=rows) == list(later)


def test_a_corrected_quarter_names_the_filing_that_corrected_it():
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 110.0, 120.0, 130.0), 450.0)
    facts = {"facts": {"us-gaap": {REV: {"units": {"USD": rows}}}}}
    first, second = sorted(se.extract_quarterly(facts), key=lambda r: r["period"])[:2]
    assert (first["filed"]["revenue"], first["accn"]["revenue"]) == ("2026-02-20", "2026-02-20-10-K")
    assert second["filed"]["revenue"] == "2025-08-05"      # the same figure: the 10-Q stays its source


def test_a_later_quarter_that_breaks_the_year_is_not_taken():
    """Two tags of one filer: revenue adds up only with the later quarters, the cost only with the reported ones."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0)
    cost = _ten_qs((50.0, 55.0, 60.0)) + _ten_k((40.0, 55.0, 60.0, 65.0), 230.0)
    tags = {REV: revenue, "CostOfRevenue": cost}
    assert _served(**tags) == [90.0, 100.0, 110.0, 130.0]
    assert _served("cost_of_revenue", **tags) == [50.0, 55.0, 60.0, 65.0]


def test_later_quarters_are_not_taken_where_neither_set_adds_up():
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0)
    cost = _ten_qs((50.0, 55.0, 60.0)) + _ten_k((40.0, 55.0, 60.0, 65.0), 300.0)
    tags = {REV: revenue, "CostOfRevenue": cost}
    assert _served(**tags)[0] == 90.0
    assert _served("cost_of_revenue", **tags)[0] == 50.0


def test_a_fourth_quarter_nobody_files_is_the_year_less_the_corrected_quarters():
    """The nine months of the third 10-Q (330) hold the quarters as they were, so the year less them is no quarter."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [
        _f(("2025-01-01", "2025-09-30"), 330.0, FILED[2], fp="Q3")] + _ten_k((90.0, 100.0, 110.0, None), 430.0)
    assert _served(Revenues=rows) == [90.0, 100.0, 110.0, 130.0]


def test_a_second_quarter_nobody_files_is_not_computed_from_a_later_first_quarter():
    """Half a year of 210 less the first quarter it holds (100), not less the corrected one (90)."""
    rows = [_f(ENDS[0], 100.0, FILED[0]), _f(("2025-01-01", "2025-06-30"), 210.0, FILED[1], fp="Q2"),
            _f(ENDS[0], 90.0, "2025-12-01", "8-K", None)]
    assert _served(Revenues=rows) == [90.0, 110.0]


def test_a_half_year_recast_before_its_first_quarter_holds_the_corrected_one():
    """Johnson Controls' capex to March 2013: a 10-Q recasts the half year, an 8-K two weeks later the first quarter."""
    half = ("2025-01-01", "2025-06-30")
    rows = [_f(ENDS[0], 90.0, FILED[0]), _f(half, 192.0, FILED[1], fp="Q2"), _f(half, 140.0, "2026-08-05", fp="Q2"),
            _f(ENDS[0], 64.0, "2026-08-20", "8-K", None)]
    assert _served(Revenues=rows) == [64.0, 76.0]


@pytest.mark.parametrize("reported, later", [(110.4, 110.0), (110.0, 0.11), (-110.0, 110.0), (110.0, 0.0)],
                         ids=["rounded", "in thousands", "other sign", "nothing"])
def test_the_same_figure_written_less_well_corrects_nothing(reported, later):
    rows = _ten_qs((100.0, reported, 120.0)) + _ten_k((90.0, later, 120.0, None), 500.0)
    assert _served("ebit", OperatingIncomeLoss=rows, Revenues=_ten_qs((1.0, 1.0, 1.0)))[:2] == [90.0, reported]


@pytest.mark.parametrize("fp", [None, "Q1"])
@pytest.mark.parametrize("form", ["S-4", "S-1", "F-1/A", "10-12G"])
def test_a_registration_statement_corrects_nothing_and_an_8k_does(form, fp):
    """It can hold the figures of the other company of a merger."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [
        _f(ENDS[0], 90.0, "2026-01-05", "8-K", fp), _f(ENDS[1], 7.0, "2026-01-05", form, fp)]
    assert _served(Revenues=rows) == [90.0, 110.0, 120.0]


@pytest.mark.parametrize("fp", ["FY", "Q1"])
def test_another_reports_quarter_is_held_against_the_year_under_any_fp(fp):
    """Some 8-Ks and 10-Ks file their quarters under fp Q1 to Q4, like a 10-Q."""
    note = [_f(ENDS[2], 150.0, "2026-06-05", "8-K", fp), _f(ENDS[0], 90.0, "2026-06-05", "8-K", fp)]
    fits = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 480.0) + note
    breaks = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 460.0) + note
    assert (_served(Revenues=fits), _served(Revenues=breaks)) == (
        [90.0, 110.0, 150.0, 130.0], [100.0, 110.0, 120.0, 130.0])


def test_a_quarter_filed_twice_a_day_apart_does_not_switch_the_year_test_off():
    """NRG's 10-K for 2011 dates the quarters a year too early, and 2010 holds two fourth quarters."""
    twin = _f(("2025-10-02", "2025-12-30"), 129.0, "2026-02-20", "10-K", "FY")
    rows = _ten_qs((100.0, 110.0, 120.0)) + [twin] + _ten_k((100.0, 110.0, 150.0, 130.0), 460.0)
    good = _ten_qs((100.0, 110.0, 120.0)) + [twin] + _ten_k((90.0, 110.0, 120.0, 130.0), 450.0)
    assert (_served(Revenues=rows)[2], _served(Revenues=good)[0]) == (120.0, 90.0)


def test_a_week_and_a_day_between_two_quarters_does_not_switch_the_year_test_off():
    """Keurig Dr Pepper, 2017: one quarter ends on 24 December, the next starts on 1 January."""
    short = ("2025-01-01", "2025-03-24")
    tens = [_f(short, 100.0, FILED[0])] + _ten_qs((0.0, 110.0, 120.0))[1:] + _ten_k((None, None, None, 130.0), 460.0)
    note = [_f(short, 90.0, "2026-06-05", "8-K", None)]
    restated = _f(YEAR, 450.0, "2026-06-05", "8-K", None)
    assert (_served(Revenues=tens + note)[0], _served(Revenues=tens + note + [restated])[0]) == (100.0, 90.0)


def test_the_year_to_date_under_a_quarters_dates_corrects_nothing():
    """LiveWire's 10-K for 2024 gives the nine months to September 2022 the dates of the third quarter."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(("2025-01-01", "2025-09-30"), 330.0, FILED[2], fp="Q3"),
                                            _f(ENDS[0], 90.0, "2026-02-20", "10-K", "FY"),
                                            _f(ENDS[2], 330.0, "2026-02-20", "10-K", "FY")]
    assert _served(Revenues=rows) == [90.0, 110.0, 120.0]


def test_a_note_rounded_to_fit_its_year_corrects_nothing():
    """NLI's note in tenths of a million is off by more than half of one, so that its quarters add up. A real correction
    beside it (the second quarter) is taken."""
    rows = _ten_qs((9.21, 9.34, -1.538)) + _ten_k((9.2, 7.1, -1.6, None), 25.8)
    assert _served("ebit", OperatingIncomeLoss=rows, Revenues=_ten_qs((1.0, 1.0, 1.0)))[:3] == [9.21, 7.1, -1.538]


def test_a_rounded_figure_beside_an_exact_one_of_its_filing_corrects_nothing():
    """Repay's 10-K/A rounds the quarters of 2019 to thousands and gives those of 2020 exactly."""
    rows = _ten_qs((4.864386, 4.156093, 301.8)) + _ten_k((4.864, 4.256093, 300.0, None), 500.0, form="10-K/A")
    served = _served("ebit", OperatingIncomeLoss=rows, Revenues=_ten_qs((1.0, 1.0, 1.0)))
    assert served[:3] == [4.864386, 4.256093, 301.8]


def test_where_both_sets_add_up_two_10qs_outweigh_a_10k():
    """NewHydrogen's 10-K for 2023 mistypes two quarters of 2022, and they still add up to the year."""
    once = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 120.0, 120.0, 130.0), 460.0)
    again = [_f(ENDS[0], 100.0, "2026-05-05"), _f(ENDS[0], 90.0, "2027-02-20", "10-K", "FY"),
             _f(ENDS[1], 120.0, "2027-02-20", "10-K", "FY")]
    twice = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 460.0) + again
    assert _served(Revenues=once) == [90.0, 120.0, 120.0, 130.0]
    assert _served(Revenues=twice) == [100.0, 110.0, 120.0, 130.0]


def test_a_year_filed_anew_takes_its_quarters_along():
    """General Electric 2021: the old quarters add up to the year as first filed, the later ones to the year
    as restated; two 10-Qs gave the old ones."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 460.0) + [
        _f(ENDS[0], 100.0, "2026-05-05")] + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0, filed="2027-02-20")
    assert _served(Revenues=rows) == [90.0, 100.0, 110.0, 130.0]


def test_a_correction_that_a_later_filing_of_the_year_takes_back_is_dropped():
    """The 10-K's note adds up to its own year (430); the 10-K/A sets the year to what the 10-Qs say (460)."""
    k = _ten_k((90.0, 100.0, 110.0, 130.0), 430.0)
    back = _f(YEAR, 460.0, "2027-02-20", "10-K/A", "FY")
    assert _served(Revenues=_ten_qs((100.0, 110.0, 120.0)) + k) == [90.0, 100.0, 110.0, 130.0]
    assert _served(Revenues=_ten_qs((100.0, 110.0, 120.0)) + k + [back]) == [100.0, 110.0, 120.0, 130.0]


def test_the_notes_of_two_filings_do_not_prove_each_other():
    """An 8-K's first quarter (80), filed before the 10-Q that says 100, and a 10-K's second (130) fill the year (460)
    together; neither filing does alone. Without the 8-K's year the 10-K's own quarters are taken."""
    old = _f(ENDS[0], 80.0, "2025-04-01", "8-K", None)
    ten_qs = _ten_qs((100.0, 110.0, 120.0))
    assert _served(Revenues=ten_qs + [old] + _ten_k((None, 130.0, None, 130.0), 460.0)) == [100.0, 110.0, 120.0, 130.0]
    assert _served(Revenues=ten_qs + [old] + _ten_k((None, 130.0, None, 130.0), 480.0)) == [100.0, 130.0, 120.0, 130.0]


def test_a_later_filing_that_breaks_the_year_does_not_hide_the_10k_that_fills_it():
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0) + [
        _f(ENDS[0], 50.0, "2026-06-05", "8-K", "Q1")]
    assert _served(Revenues=rows) == [90.0, 100.0, 110.0, 130.0]
    # Of two filings that fill it, the newer one.
    rows += _ten_k((95.0, 95.0, 110.0, 130.0), 430.0, "2026-04-01", "10-K/A")
    assert _served(Revenues=rows) == [95.0, 95.0, 110.0, 130.0]


def test_a_quarter_filed_twice_does_not_undo_the_year_its_other_row_fills():
    """The second quarter is filed twice, a day apart, and an 8-K's figure (80) for the twin fills the year (430) beside
    the reported quarters. The 10-K's own row fills it already and stays."""
    twin = ("2025-04-02", "2025-06-29")
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0) + [
        _f(twin, 109.0, FILED[1], fp="Q2"), _f(twin, 80.0, "2026-03-15", "8-K", None)]
    assert _served(Revenues=rows) == [90.0, 109.0, 100.0, 110.0, 130.0]


def test_two_versions_of_a_year_do_not_mix():
    """Customers Bancorp, 2015: a 10-K restates the year and its quarters, a later one goes back to the first year."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 460.0) + _ten_k(
        (105.0, 115.0, 125.0, 135.0), 480.0, filed="2027-02-20") + _ten_k((None,) * 4, 460.0, "2027-11-30", "10-K/A")
    assert _served(Revenues=rows) == [100.0, 110.0, 120.0, 130.0]


def test_a_last_quarter_the_next_10k_mistags_is_the_one_that_fills_its_year():
    """Stanley Black & Decker: the next 10-K puts its own last quarter (150) under the dates of the year before. The
    rounded copies beside the right one correct nothing (Cryoport, 2014)."""
    rows = _ten_qs((100.0123, 110.0456, 119.9871)) + _ten_k((100.0, 110.0, 120.0, 130.0), 460.045) + _ten_k(
        (None, None, None, 150.0), 460.045, filed="2027-02-20")
    assert _served(Revenues=rows) == [100.0123, 110.0456, 119.9871, 130.0]
    # Elvictor, 2025: a 10-K a quarter off adds up as well, but not beside the quarters the next 10-Qs repeat.
    again = [_f(span, v, "2026-11-15", fp="Q3") for span, v in zip(ENDS, (100.0, 110.0, 120.0))]
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((110.0, 150.0, 100.0, 125.0), 485.0) + again + [
        _f(ENDS[3], 150.0, "2026-11-27", "S-1", None)]
    assert _served(Revenues=rows) == [100.0, 110.0, 120.0, 150.0]


def test_a_second_quarter_filed_twice_leaves_the_fourth_the_year_less_the_corrected_ones():
    twin = _f(("2025-04-02", "2025-06-29"), 109.0, FILED[1], fp="Q2")
    rows = _ten_qs((100.0, 110.0, 120.0)) + [twin, _f(("2025-01-01", "2025-09-30"), 330.0, FILED[2], fp="Q3")] + _ten_k(
        (90.0, 100.0, 110.0, None), 430.0)
    assert _served(Revenues=rows)[-1] == 130.0
    # A span eight days off is no part of the nine months, however often it was corrected.
    stray = ("2025-04-08", "2025-06-28")
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(("2025-01-01", "2025-09-30"), 330.0, FILED[2], fp="Q3"),
        _f(stray, 40.0, FILED[1], fp="Q2"), _f(stray, 10.0, "2026-02-20", "10-K", "FY")] + _ten_k(
        (90.0, None, 110.0, None), 430.0)
    assert _served(Revenues=rows)[-1] == 120.0


def test_the_next_years_10q_has_the_last_word():
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0) + [
        _f(ENDS[0], 95.0, "2026-05-05")]
    assert _served(Revenues=rows)[:2] == [95.0, 100.0]


def test_a_correction_of_one_tag_does_not_part_it_from_the_tag_that_fills_its_gaps():
    """The older tag agrees with the pick on the quarter both 10-Qs reported; the 10-K corrects the pick."""
    older = [_f(("2024-07-01", "2024-09-30"), 80.0, "2024-11-05", fp="Q3"),
             _f(("2024-10-01", "2024-12-31"), 85.0, "2025-02-20", "10-K", "Q4"), _f(ENDS[0], 100.0, FILED[0])]
    newer = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0)
    assert _served(**{REV: older, REV_ALT: newer}) == [80.0, 85.0, 90.0, 100.0, 110.0, 130.0]


def test_a_group_profit_corrected_alone_still_serves_as_the_net_income():
    """Driven Brands files only ``ProfitLoss`` in some quarters. Later filings correct that line and not
    ``NetIncomeLoss``; the two were equal when they were reported together, so there is no minority part."""
    next_q1 = ("2026-01-01", "2026-03-31")
    own = _ten_qs((100.0, 110.0, 120.0))[:2] + [_f(next_q1, 140.0, "2026-05-05")]
    group = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 105.0, None), 430.0) + [
        _f(next_q1, 140.0, "2026-05-05"), _f(next_q1, 130.0, "2026-06-05", "8-K", None)]
    assert _served("net_income", NetIncomeLoss=own, ProfitLoss=group)[2] == 105.0


def test_a_corrected_net_income_is_not_held_against_the_eps_of_the_old_report():
    """Flowserve, September 2015: the 10-K corrects ``NetIncomeLoss`` alone; the EPS still says the old figure."""
    old = _ten_qs((100.0, 110.0, 120.0))
    facts = {"facts": {"us-gaap": {
        "NetIncomeLoss": {"units": {"USD": old + _ten_k((None, None, 90.0, None), 430.0)}},
        "ProfitLoss": {"units": {"USD": old}},
        "NetIncomeLossAvailableToCommonStockholdersBasic": {"units": {"USD": old}},
        "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": _ten_qs((10.0, 10.0, 10.0))}},
        "EarningsPerShareBasic": {"units": {"USD/shares": [{**r, "val": r["val"] / 10 / M} for r in old]}}}}}
    served = {r["period"]: r["net_income"] / M for r in se.extract_quarterly(facts) if r.get("net_income")}
    assert served["2025-09-30"] == 90.0


NINE_MONTHS = ("2025-01-01", "2025-09-30")


def test_a_corrected_revenue_does_not_meet_the_cost_of_the_old_report():
    """XPO, 2021: the 10-K after a spin-off restates the revenue of the year before and gives no cost for it. Neither
    difference is a gross profit of the smaller group."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((50.0, 55.0, 60.0, 65.0), 230.0, filed="2027-02-20")
    tags = {REV: revenue, "CostOfRevenue": _ten_qs((60.0, 65.0, 70.0))}
    assert _served(**tags)[:3] == [50.0, 55.0, 60.0]
    assert _served("gross_profit", **tags)[:3] == [None, None, None]


@pytest.mark.parametrize("tags", [{}, {"CostOfRevenue": _ten_qs((60.0, 65.0, 70.0))}], ids=["no cost", "old cost"])
def test_a_corrected_revenue_does_not_stand_beside_the_reported_gross_profit_of_the_old_report(tags):
    """Jacobs, 2023: the 10-K after a spin-off restates the revenue of the year before and gives no gross profit."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((67.0, 72.0, 80.0, 86.0), 305.0, filed="2027-02-20")
    tags = {**tags, REV: revenue, "GrossProfit": _ten_qs((40.0, 45.0, 50.0))}
    assert _served(**tags)[:3] == [67.0, 72.0, 80.0]
    assert _served("gross_profit", **tags)[:3] == [None, None, None]
    # A report that repeats the gross profit gives it for the corrected revenue.
    tags["GrossProfit"] = tags["GrossProfit"] + _ten_k((40.0, 45.0, 50.0, 55.0), 190.0, filed="2027-02-20")
    assert _served("gross_profit", **tags) == [40.0, 45.0, 50.0, 55.0]


def test_a_gross_profit_from_a_report_with_the_corrected_revenue_stays():
    """Nocera, September 2019: the 10-K corrects the revenue, the next year's 10-Q repeats it under another tag and
    corrects the gross profit."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((67.0, 72.0, 80.0, 86.0), 305.0)
    gross = _ten_qs((40.0, 45.0, 50.0)) + [_f(ENDS[0], 25.0, "2026-05-05")]
    tags = {REV: revenue, "GrossProfit": gross}
    assert _served("gross_profit", **tags)[0] is None
    assert _served("gross_profit", **tags, SalesRevenueNet=[_f(ENDS[0], 67.0, "2026-05-05")])[:3] == [25.0, None, None]


def test_the_gross_profit_of_the_report_that_corrected_the_revenue_is_served():
    """CBIZ, March 2012: two 10-Qs gave the old gross profit, so the 10-K's note alone does not correct it; beside the
    10-K's revenue it is the right one. The half year still holds the old quarter and is left out."""
    half = ("2025-01-01", "2025-06-30")
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((67.0, 108.0, 118.0, 86.0), 379.0, filed="2027-02-20")
    gross = _ten_qs((40.0, 45.0, 50.0)) + [_f(half, 85.0, FILED[1], fp="Q2"), _f(ENDS[0], 40.0, "2026-05-05")]
    note = _f(ENDS[0], 26.0, "2027-02-20", "10-K", "FY")
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross})[:3] == [None, 45.0, 50.0]
    tags = {REV: revenue, "GrossProfit": gross + [note]}
    assert _served("gross_profit", **tags)[:3] == [26.0, 45.0, 50.0]
    gaap = {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}
    first, second = sorted(se.extract_quarterly({"facts": {"us-gaap": gaap}}), key=lambda r: r["period"])[:2]
    assert (first["filed"]["gross_profit"], first["accn"]["gross_profit"]) == ("2027-02-20", note["accn"])
    assert "gross_profit" not in {**first.get("ytd", {}), **second.get("ytd", {})}
    # Nothing, more than the revenue of 67, or the half year's figure under the quarter's dates.
    for wrong, longer in ((0.0, []), (90.0, []), (60.0, [_f(half, 60.0, "2027-02-20", "10-K", "FY")])):
        tags["GrossProfit"] = gross + [_f(ENDS[0], wrong, "2027-02-20", "10-K", "FY"), *longer]
        assert _served("gross_profit", **tags)[0] is None


def test_a_last_quarter_that_rests_on_left_out_gross_profits_is_left_out():
    """Jacobs, 2023: the recast year less the nine months of the larger group is the gross profit of neither."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((67.0, 72.0, 80.0, 86.0), 305.0, filed="2027-02-20")
    gross = _ten_qs((40.0, 45.0, 50.0)) + [_f(NINE_MONTHS, 135.0, FILED[2], fp="Q3"),
                                           _f(YEAR, 150.0, "2027-02-20", "10-K", "FY")]
    assert _served("gross_profit", GrossProfit=gross) == [40.0, 45.0, 50.0, 15.0]
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross}) == [None] * 4
    # Weyerhaeuser, 2010: the next year's 10-Q recast the nine months, so the year less those is right.
    gross += [_f(NINE_MONTHS, 100.0, "2026-11-05", fp="Q3")]
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross}) == [None, None, None, 50.0]
    # SEACOR Marine, 2018: a year restated once more is again another group's.
    gross += [_f(YEAR, 140.0, "2028-02-20", "10-K", "FY")]
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross}) == [None] * 4


def test_a_gross_profit_without_a_first_day_follows_the_same_rule():
    """Alpha Pro Tech files some of its quarters without the day they start on."""
    revenue = _ten_qs((100.0, 110.0, 120.0))
    gross = [{k: v for k, v in f.items() if k != "start"} for f in _ten_qs((40.0, 45.0, 50.0))]
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross}) == [40.0, 45.0, 50.0]
    revenue += _ten_k((67.0, 72.0, 80.0, 86.0), 305.0, filed="2027-02-20")
    assert _served("gross_profit", **{REV: revenue, "GrossProfit": gross})[:3] == [None, None, None]


def test_the_corrected_gross_profits_of_a_year_are_taken_back_together():
    """Bunge, 2011: the 10-K's revenue of one quarter is another group's, and so are its gross profits of the others. The
    last quarter is the year as it was filed first less the old nine months, or it is left out."""
    gross = _ten_qs((40.0, 45.0, 50.0)) + [_f(NINE_MONTHS, 135.0, FILED[2], fp="Q3")] + _ten_k(
        (20.0, 22.0, 24.0, None), 150.0)
    old_year = _f(YEAR, 190.0, "2026-02-10", "8-K", "FY")
    tags = {REV: _ten_qs((100.0, 110.0, 120.0)) + [_f(ENDS[3], 130.0, "2026-02-10", "8-K", "Q4")], "GrossProfit": gross}
    smaller = [_f(ENDS[0], 60.0, "2026-02-20", "10-K", "FY")]
    assert _served("gross_profit", **tags) == [20.0, 22.0, 24.0, 84.0]
    assert _served("gross_profit", **tags, SalesRevenueNet=smaller) == [40.0, 45.0, 50.0, None]
    tags["GrossProfit"] = gross + [old_year]
    assert _served("gross_profit", **tags, SalesRevenueNet=smaller) == [40.0, 45.0, 50.0, 55.0]
    # The next 10-K repeats the recast year.
    tags["GrossProfit"] += [_f(YEAR, 150.0, "2027-02-20", "10-K", "FY")]
    assert _served("gross_profit", **tags, SalesRevenueNet=smaller) == [40.0, 45.0, 50.0, 55.0]


def test_of_two_corrections_the_gross_profit_beside_the_served_revenue_counts():
    """Hamilton Beach, September 2018: the 10-K corrects both; the 10-K/A's gross profit is that of a smaller group, whose
    revenue it files under another tag."""
    tags = {REV: _ten_qs((100.0, 110.0, 120.0)) + [_f(ENDS[0], 80.0, "2026-02-20", "10-K", "FY")],
            "GrossProfit": _ten_qs((40.0, 45.0, 50.0)) + [_f(ENDS[0], 30.0, "2026-02-20", "10-K", "FY"),
                                                          _f(ENDS[0], 20.0, "2026-07-20", "10-K/A", "FY")]}
    assert _served("gross_profit", **tags)[0] == 20.0
    smaller = [_f(ENDS[0], 60.0, "2026-07-20", "10-K/A", "FY")]
    assert _served("gross_profit", **tags, SalesRevenueNet=smaller)[0] == 30.0


def test_a_corrected_gross_profit_does_not_stand_beside_the_revenue_of_the_old_report():
    """Pentair, March 2017: the 8-K after a spin-off gives the smaller group's revenue under another tag, so the 10-Q's
    revenue stays, and so does its gross profit. A report with the served revenue corrects the gross profit alone."""
    tags = {REV: _ten_qs((100.0, 110.0, 120.0)),
            "GrossProfit": _ten_qs((40.0, 45.0, 50.0)) + _ten_k((20.0, None, None, None), 90.0)}
    smaller, same = ([_f(ENDS[0], value, "2026-02-20", "10-K", "FY")] for value in (60.0, 100.0))
    assert _served(**tags, SalesRevenueNet=smaller)[0] == 100.0
    assert _served("gross_profit", **tags, SalesRevenueNet=smaller)[0] == 40.0
    assert _served("gross_profit", **tags, SalesRevenueNet=same)[0] == 20.0
    gaap = {tag: {"units": {"USD": rows}} for tag, rows in {**tags, "SalesRevenueNet": smaller}.items()}
    first = min(se.extract_quarterly({"facts": {"us-gaap": gaap}}), key=lambda r: r["period"])
    assert (first["filed"]["gross_profit"], first["accn"]["gross_profit"]) == (FILED[0], f"{FILED[0]}-10-Q")


def test_a_small_correction_leaves_the_reported_gross_profit():
    """Best Buy, 2010: 10,674 m of revenue for 10,787 m, and no word on the gross profit."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((98.0, 108.0, 118.0, 130.0), 454.0)
    tags = {REV: revenue, "GrossProfit": _ten_qs((40.0, 45.0, 50.0))}
    assert _served("gross_profit", **tags)[:3] == [40.0, 45.0, 50.0]


def test_a_small_correction_leaves_the_gross_profit_of_the_old_report():
    cost = _ten_qs((60.0, 65.0, 70.0))
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((98.0, 108.0, 118.0, 130.0), 454.0)
    assert _served(Revenues=revenue)[:3] == [98.0, 108.0, 118.0]
    assert _served("gross_profit", **{REV: revenue, "CostOfRevenue": cost})[:3] == [40.0, 45.0, 50.0]
    # The year, 454 less 264, sides with it.
    cost += _ten_k((None, None, None, 75.0), 264.0)
    assert _served("gross_profit", **{REV: revenue, "CostOfRevenue": cost}) == [40.0, 45.0, 50.0, 55.0]
    # The same where only the cost is corrected.
    tags = {REV: _ten_qs((100.0, 110.0, 120.0)),
            "CostOfRevenue": _ten_qs((60.0, 65.0, 70.0)) + _ten_k((63.0, 68.0, 73.0, None), 279.0)}
    assert _served("gross_profit", **tags)[:3] == [40.0, 45.0, 50.0]


def test_a_cost_the_correcting_report_repeats_is_the_cost_of_the_corrected_revenue():
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 120.0), 420.0)
    cost = _ten_qs((60.0, 65.0, 70.0)) + _ten_k((60.0, 65.0, 70.0, 75.0), 270.0)[:4]
    assert _served("gross_profit", **{REV: revenue, "CostOfRevenue": cost}) == [30.0, 35.0, 40.0, 45.0]


def test_a_cost_derived_from_the_correcting_reports_longer_periods_is_its_cost():
    """eHealth, December 2017: a later 8-K restates the revenue of the last quarter, and of the cost only the nine
    months and the year."""
    later = {"filed": "2026-12-03", "form": "8-K"}
    revenue = _ten_qs((100.0, 110.0, 120.0)) + [_f(ENDS[3], 130.0, "2026-02-10", "8-K", "Q4")] + _ten_k(
        (50.0, 60.0, 70.0, 80.0), 260.0, **later)
    cost = _ten_qs((60.0, 65.0, 70.0)) + [_f(NINE_MONTHS, 30.0, "2026-12-03", "8-K", "FY")] + _ten_k(
        (None,) * 4, 45.0, **later)
    assert _served("gross_profit", **{REV: revenue, "CostOfRevenue": cost})[3] == 65.0


def test_a_cost_that_was_right_all_along_shows_in_the_years_gross_profit():
    """Amazon, 2011: only the revenue is corrected, and with it the four quarters give the year's 380 less 270."""
    revenue = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((80.0, 90.0, 100.0, 110.0), 380.0)
    cost = _ten_qs((60.0, 65.0, 70.0)) + _ten_k((None, None, None, 75.0), 270.0)
    assert _served("gross_profit", **{REV: revenue, "CostOfRevenue": cost}) == [20.0, 25.0, 30.0, 35.0]


def test_a_superseded_year_does_not_take_the_quarters_further_from_the_year_as_it_stands():
    """General Motors, 2016: the notes add up to a year that a later 10-K files anew, and the 10-Qs are closer to it."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((50.0, 60.0, 70.0, 80.0), 260.0)
    anew = {year: _ten_k((None, None, None, None), year, filed="2027-02-20") for year in (280.0, 440.0)}
    assert _served(Revenues=rows + anew[440.0]) == [100.0, 110.0, 120.0, 80.0]
    assert _served(Revenues=rows + anew[280.0]) == [50.0, 60.0, 70.0, 80.0]
    level = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 80.0), 380.0) + _ten_k(
        (None,) * 4, 395.0, filed="2027-02-20")      # 380 and 410 are both 15 off
    assert _served(Revenues=level) == [90.0, 100.0, 110.0, 80.0]


def test_the_years_figure_under_the_first_quarters_dates_corrects_nothing():
    """LabCorp's 10-K dates the year's cash flow as January to March, and its last quarter was gone."""
    rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(NINE_MONTHS, 330.0, "2025-11-05", fp="Q3")]
    assert _served(Revenues=rows + _ten_k((450.0, None, None, None), 450.0)) == [100.0, 110.0, 120.0, 120.0]
    assert _served(Revenues=rows + _ten_k((90.0, None, None, None), 450.0)) == [90.0, 110.0, 120.0, 130.0]


def test_an_amended_8k_corrects_a_quarter_only_where_the_year_proves_it():
    """Neuronetics' 8-K/A holds the statements of the company it bought. An 8-K restates the company's own."""
    for form, third in (("8-K/A", 120.0), ("8-K", 60.0)):
        rows = _ten_qs((100.0, 110.0, 120.0)) + [_f(ENDS[2], 60.0, "2026-06-01", form)]
        assert _served(Revenues=rows) == [100.0, 110.0, third], form
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((None, None, None, 130.0), 400.0) + [
        _f(ENDS[2], 60.0, "2026-06-01", "8-K/A")]
    assert _served(Revenues=rows) == [100.0, 110.0, 60.0, 130.0]


def test_a_correction_the_cumulative_facts_do_not_follow_stays_out_of_a_year_that_adds_up_without_it():
    """Groupon's 10-K of 2012 moves its buybacks of March 2011; the half year and the year still hold the old figure."""
    rows = [_f(ENDS[0], 100.0, FILED[0]), _f(("2025-01-01", "2025-06-30"), 210.0, FILED[1], fp="Q2"),
            _f(NINE_MONTHS, 330.0, FILED[2], fp="Q3")]
    moved, year = _ten_k((90.0, None, None, None), 460.0)
    assert _served(Revenues=rows + [moved]) == [90.0, 110.0, 120.0]
    assert _served(Revenues=rows + [moved, year]) == [100.0, 110.0, 120.0, 130.0]
    facts = {"facts": {"us-gaap": {REV: {"units": {"USD": rows + [moved, year]}}}}}
    first = min(se.extract_quarterly(facts), key=lambda r: r["period"])
    assert (first["filed"]["revenue"], first["accn"]["revenue"]) == (FILED[0], f"{FILED[0]}-10-Q")


def test_a_correction_one_year_stands_on_is_not_undone_by_an_overlapping_one():
    """BRT Apartments moved its year end in 2018: the year to September still holds the quarters as first reported."""
    next_q1 = _f(("2026-01-01", "2026-03-31"), 140.0, "2026-05-05")
    overlapping = _f(("2025-04-01", "2026-03-31"), 500.0, "2026-05-30", "10-KT", "FY")
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0) + [next_q1, overlapping]
    assert _served(Revenues=rows) == [90.0, 100.0, 110.0, 130.0, 140.0]


def _first_quarter(later, *rows, year=460.0):
    """The first quarter as served: nobody files the fourth, and the next year's 10-K gives ``later`` for the first,
    beside the year itself once more, as every next 10-K does."""
    rows = [*_ten_qs((100.0, 110.0, 120.0)), _f(NINE_MONTHS, 330.0, FILED[2], fp="Q3"), *_ten_k((None,) * 4, year),
            _f(ENDS[0], later, "2027-02-20", "10-K", "FY"), _f(YEAR, year, "2027-02-20", "10-K", "FY"), *rows]
    return _served("ebit", OperatingIncomeLoss=rows, Revenues=_ten_qs((1.0, 1.0, 1.0)))[0]


def test_a_figure_far_from_the_one_two_10qs_gave_corrects_nothing_alone():
    """LabCorp's 10-K of 2017 has 904 m under the first quarter of 2014, two 10-Qs 203 m; the year stayed as it was."""
    again = _f(ENDS[0], 100.0, "2026-05-05")
    assert _first_quarter(400.0, again) == 100.0
    assert _first_quarter(130.0, again) == 100.0
    assert _first_quarter(95.0, again) == 95.0          # within a tenth: a small correction
    assert _first_quarter(130.0) == 130.0               # one 10-Q gave the old figure


def test_a_far_figure_is_taken_where_a_longer_period_was_restated_with_it():
    again = _f(ENDS[0], 100.0, "2026-05-05")
    nine_months = lambda value: _f(NINE_MONTHS, value, "2026-11-05", fp="Q3")
    assert _first_quarter(130.0, again, nine_months(360.0)) == 130.0
    assert _first_quarter(130.0, again, nine_months(331.0)) == 100.0    # DTE's year 2011 moved by 1 m, the note by 111


def test_the_second_10q_may_date_the_quarter_a_day_off():
    """Independent Bank's tax of the second quarter of 2013 stands under 31 March and under 1 April."""
    assert _first_quarter(130.0, _f(("2024-12-31", "2025-03-31"), 100.0, "2026-05-05")) == 100.0


def test_a_figure_several_times_off_may_not_break_the_last_quarter():
    """Albany's 10-K has 15.8 m under the second quarter of 2017, for 152.4 m; the last quarter would hold the rest."""
    assert _first_quarter(10.0) == 100.0                # the last quarter would be 220, beside 10, 110 and 120
    assert _first_quarter(10.0, year=300.0) == 10.0     # here it is 60, and -30 with the old figure


def test_a_far_figure_that_a_10q_has_overtaken_does_not_come_back_with_the_next_10k():
    """Darling's 10-Ks for 2014 and 2015 both have 14.9 m of cost, the 10-Q between them restates 755 to 775 m."""
    between = _f(ENDS[0], 104.0, "2026-05-05")
    restated = _f(NINE_MONTHS, 350.0, "2026-11-05", fp="Q3")
    assert _first_quarter(10.0, _f(ENDS[0], 10.0, "2026-02-20", "10-K", "FY"), between, restated) == 104.0


def test_a_reports_table_of_quarters_is_taken_whole():
    """Post Holdings' 10-K of 2026 restates three quarters of 2025: two by 6 m, the first by 19 m."""
    again = _f(ENDS[0], 100.0, "2026-05-05")
    table = [_f(ENDS[1], 105.0, "2027-02-20", "10-K", "FY"), _f(ENDS[2], 125.0, "2027-02-20", "10-K", "FY")]
    assert _first_quarter(80.0, again, *table) == 80.0
    assert _first_quarter(80.0, again, *table[:1]) == 100.0


def test_a_restated_period_of_any_length_speaks_for_the_figure():
    """Concrete Pumping's year began on 6 December 2018: its 10-K/A restates 237 days, no nine months."""
    again = _f(ENDS[0], 100.0, "2026-05-05")
    five_months = [_f(("2025-01-01", "2025-06-05"), v, d, form, "FY") for v, d, form in (
        (170.0, "2025-08-05", "10-Q"), (200.0, "2027-02-20", "10-K"))]
    assert _first_quarter(130.0, again, *five_months) == 130.0


def test_a_longer_periods_figure_in_the_same_report_is_no_quarter():
    """TIC Solutions' 10-K has the loss of the five months to December 2024 under the two months to September too."""
    five_months = _f(("2025-01-02", "2025-06-05"), 170.0, "2027-02-20", "10-K", "FY")
    assert _first_quarter(170.0, five_months) == 100.0
    assert _first_quarter(170.0) == 170.0


def test_a_lost_minus_sign_corrects_nothing():
    """Cyclacel's 10-K/A of 2023 has a tax of 0.934 m for the -0.998 m of September 2021."""
    assert _first_quarter(-95.0) == 100.0


def test_a_profit_that_becomes_a_loss_of_its_size_is_taken_with_its_table():
    """Compass Diversified's 10-K/A of 2025 restates March 2022 from 28.4 m to -25.7 m, and the next two quarters."""
    table = [_f(ENDS[1], 105.0, "2027-02-20", "10-K", "FY"), _f(ENDS[2], 125.0, "2027-02-20", "10-K", "FY")]
    assert _first_quarter(-95.0, *table) == -95.0


@pytest.mark.parametrize("later_year", [[], [_f(YEAR, 374.0, "2027-02-20", "10-K", "FY")]], ids=["not yet", "restated"])
def test_a_quarter_corrected_after_its_half_year_stays_beside_a_fourth_from_before_the_restatement(later_year):
    """The half year and the nine months are filed anew without a sold business, the first quarter after them, the year
    not yet: the fourth quarter is 400 less the old 300. The other three add up to the new nine months (#3140, #2973)."""
    half = ("2025-01-01", "2025-06-30")
    rows = [_f(ENDS[0], 90.0, FILED[0]), _f(half, 200.0, FILED[1], fp="Q2"), _f(NINE_MONTHS, 300.0, FILED[2], fp="Q3"),
            _f(YEAR, 400.0, "2026-02-20", "10-K", "FY"), _f(half, 174.0, "2026-08-05", fp="Q2"),
            _f(NINE_MONTHS, 274.0, "2026-11-05", fp="Q3"), _f(ENDS[0], 64.0, "2026-12-01", "8-K", None)]
    assert _served(Revenues=rows + later_year) == [64.0, 110.0, 100.0, 100.0]


def test_a_year_older_than_the_correction_of_its_quarters_goes_with_the_old_nine_months():
    """The same with all three quarters filed alone: the fourth is never the old year less the corrected ones."""
    rows = [*_ten_qs((90.0, 110.0, 100.0)), _f(NINE_MONTHS, 300.0, FILED[2], fp="Q3"),
            _f(YEAR, 400.0, "2026-02-20", "10-K", "FY"), _f(ENDS[0], 64.0, "2026-12-01", "8-K", None)]
    # Not 400 - 274 = 126. Nothing else moved, so the correction does not stand either.
    assert _served(Revenues=rows) == [90.0, 110.0, 100.0, 100.0]
    nine = _f(NINE_MONTHS, 274.0, "2026-11-05", fp="Q3")
    assert _served(Revenues=[*rows, nine])[-1] == 100.0
    moved = _f(YEAR, 374.0, "2026-06-01", "10-K/A", "FY")
    assert _served(Revenues=[*rows, moved]) == [64.0, 110.0, 100.0, 100.0]


def test_a_year_that_moved_with_the_old_quarters_does_not_speak_for_a_later_correction():
    """Intellicheck, 2021: its 10-K/A and 10-Q/As restate the year with all its quarters, on one day. Two years later a
    10-K gives another March quarter alone: the fourth would be a profit of 2.391 m."""
    half = ("2025-01-01", "2025-06-30")
    rows = [_f(YEAR, -4.146, "2026-03-24", "10-K", "FY"), _f(YEAR, -7.478, "2026-06-09", "10-K/A", "FY")]
    for filed, form, quarters in ((FILED, "10-Q", (-1.06, -0.738, -0.952)),
                                  (("2026-06-09",) * 3, "10-Q/A", (-4.624, -0.836, -1.026))):
        for i, (span, value, day) in enumerate(zip(ENDS, quarters, filed), 1):
            rows.append(_f(span, value, day, form, f"Q{i}"))
        rows.append(_f(half, sum(quarters[:2]), filed[1], form, "Q2"))
        rows.append(_f(NINE_MONTHS, sum(quarters), filed[2], form, "Q3"))
    later = _f(ENDS[0], -8.007, "2028-04-01", "10-K", "FY")
    assert _served("ebit", OperatingIncomeLoss=[*rows, later]) == [-4.624, -0.836, -1.026, -0.992]


def test_a_10ks_quarter_a_day_off_is_the_same_quarter_where_the_year_says_so():
    """Twin Disc's 10-K of September 2026 gives December 2025 14.909 m from 28 September on, its 10-Q 22.371 m from 27."""
    spans = [("2025-07-01", "2025-09-26"), ("2025-09-27", "2025-12-26"), ("2025-12-27", "2026-03-27")]
    rows = [_f(span, value, day, fp=f"Q{i}") for i, (span, value, day) in enumerate(zip(
        spans, (-0.518, 22.371, 3.325), ("2025-11-05", "2026-02-04", "2026-05-06")), 1)]
    rows += [_f(("2025-07-01", "2026-03-27"), 25.178, "2026-05-06", fp="Q3"),
             *(_f(span, value, "2026-09-04", "10-K", "FY") for span, value in (
                 (("2025-07-01", "2026-06-30"), 27.077), (("2026-03-28", "2026-06-30"), 9.36)))]
    a_day_off = _f(("2025-09-28", "2025-12-26"), 14.909, "2026-09-04", "10-K", "FY")
    assert _served("ebit", OperatingIncomeLoss=[*rows, a_day_off]) == [-0.518, 14.909, 3.325, 9.36]
    # Invented: a figure that does not make the year is another span's.
    a_day_off["val"] = 18.0 * M
    assert _served("ebit", OperatingIncomeLoss=[*rows, a_day_off])[1] == 22.371


def test_a_gross_profit_above_the_revenue_is_the_larger_group_its_own_report_has():
    """DuPont, June 2018: 6,271 m of the group before the split, beside the 5,857 m of today's. Jazz's report of 2012
    has the served revenue and gives 36.726 m, the next one 60.094 m on a revenue of 64.567 m."""
    june = ("2018-04-01", "2018-06-30")
    revenue = [_f(june, 24245.0, "2019-02-11", "10-K", "FY"), _f(june, 5857.0, "2019-08-06", fp="Q2")]
    gross = [_f(june, 6271.0, "2019-02-11", "10-K", "FY")]
    assert _served("gross_profit", SalesRevenueNet=[_f(june, 24245.0, "2018-08-03", fp="Q2")], Revenues=revenue,
                   GrossProfit=gross) == [None]
    # Invented: a cost above the revenue says that the revenue is one line of the sales, not the gross profit too much.
    cost = [_f(june, 17974.0, "2019-08-06", fp="Q2")]
    assert _served("gross_profit", Revenues=revenue, GrossProfit=gross, CostOfRevenue=cost) == [6271.0]
    june = ("2010-04-01", "2010-06-30")
    assert _served("gross_profit", GrossProfit=[_f(june, 36.726, "2012-02-28", "10-K", "FY"),
                                                _f(june, 60.094, "2013-02-26", "10-K", "FY")],
                   Revenues=[_f(june, 40.486, "2011-08-03", fp="Q2"), _f(june, 40.486, "2012-02-28", "10-K", "FY"),
                             _f(june, 64.567, "2013-02-26", "10-K", "FY")]) == [36.726]


def test_the_gross_profit_of_the_older_larger_group_gives_way_to_the_difference_of_the_newer_report():
    """Honeywell, September 2025: the 10-K's 3,233 m belongs to its revenue of 9,437 m; the 10-Q a year later restates
    the quarter without the business spun off, 4,929 m less a cost of 3,155 m. Without that cost nothing is served."""
    quarter = ("2025-07-01", "2025-09-30")
    tags = {REV: [_f(quarter, 10408.0, "2025-10-23", fp="Q3"), _f(quarter, 9437.0, "2026-02-17", "10-K", "FY"),
                  _f(quarter, 4929.0, "2026-10-22", fp="Q3")],
            "GrossProfit": [_f(quarter, 3233.0, "2026-02-17", "10-K", "FY")]}
    cost = [_f(quarter, 6861.0, "2025-10-23", fp="Q3"), _f(quarter, 3155.0, "2026-10-22", fp="Q3")]
    assert _served("gross_profit", **tags, CostOfGoodsAndServicesSold=cost) == [1774.0]
    assert _served("gross_profit", **tags) == [None]
