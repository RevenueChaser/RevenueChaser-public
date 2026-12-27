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
    return [None if (v := r.get(field)) is None else round(v / M, 3)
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


@pytest.mark.parametrize("reported, later", [(110.4, 110.0), (110.0, 0.11), (-110.0, 110.0), (110.0, 0.0)],
                         ids=["rounded", "in thousands", "other sign", "nothing"])
def test_the_same_figure_written_less_well_corrects_nothing(reported, later):
    rows = _ten_qs((100.0, reported, 120.0)) + _ten_k((90.0, later, 120.0, None), 500.0)
    assert _served("ebit", OperatingIncomeLoss=rows, Revenues=_ten_qs((1.0, 1.0, 1.0)))[:2] == [90.0, reported]


def test_a_mergers_s4_corrects_nothing_and_an_8k_does():
    rows = _ten_qs((100.0, 110.0, 120.0)) + [
        _f(ENDS[0], 90.0, "2026-01-05", "8-K", None), _f(ENDS[1], 7.0, "2026-01-05", "S-4", None)]
    assert _served(Revenues=rows) == [90.0, 110.0, 120.0]


def test_the_next_years_10q_has_the_last_word():
    rows = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0) + [
        _f(ENDS[0], 95.0, "2026-05-05")]
    assert _served(Revenues=rows)[:2] == [95.0, 100.0]


def test_a_correction_of_one_tag_does_not_part_it_from_the_tag_that_fills_its_gaps():
    """The older tag holds 2024 and agrees with the pick on the quarter both 10-Qs reported; the 10-K corrects the pick."""
    older = [_f(("2024-07-01", "2024-09-30"), 80.0, "2024-11-05", fp="Q3"),
             _f(("2024-10-01", "2024-12-31"), 85.0, "2025-02-20", "10-K", "Q4"), _f(ENDS[0], 100.0, FILED[0])]
    newer = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 110.0, 130.0), 430.0)
    assert _served(**{REV: older, REV_ALT: newer}) == [80.0, 85.0, 90.0, 100.0, 110.0, 130.0]


def test_a_group_profit_corrected_alone_still_serves_as_the_net_income():
    """Driven Brands files only ``ProfitLoss`` in some quarters. Its 10-K corrects that line and not ``NetIncomeLoss``;
    the two were equal when they were reported together, so there is no minority part."""
    own = _ten_qs((100.0, 110.0, 120.0))[:2] + [_f(("2026-01-01", "2026-03-31"), 140.0, "2026-05-05")]
    group = _ten_qs((100.0, 110.0, 120.0)) + _ten_k((90.0, 100.0, 105.0, None), 430.0) + [
        _f(("2026-01-01", "2026-03-31"), 140.0, "2026-05-05")]
    served = _served("net_income", NetIncomeLoss=own, ProfitLoss=group)
    assert served[2] == 105.0
