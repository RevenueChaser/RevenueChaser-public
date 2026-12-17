"""#2172 (K1, avo 14 Dec 2026 "K1 A"): a year's ``depreciation`` narrower than its four quarters takes the wider line
the annual report itself tags on the year, one way only. Figures are the filers' own (research R3, 14 Dec 2026, on the
raw companyfacts copies): JAZZ FY2025, LFUS, CMTL, AAL."""
from __future__ import annotations

from datetime import date

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

M = 1e6
K10, Q = "0001232524-26-000013", "0001232524-25-0000{}"
START, END = date(2025, 1, 1), date(2025, 12, 31)
QUARTER_ENDS = (date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), date(2025, 12, 31))


def _index(year_tags: dict[str, float], form: str = "10-K", filed: str = "2026-02-25") -> facts._Index:
    """The annual report's tags on the year's span (USD)."""
    gaap = {c: {"units": {"USD": [fx._fact(v, END.isoformat(), K10, filed, form, "FY", 2025, START.isoformat())]}}
            for c, v in year_tags.items()}
    return facts._Index({"facts": {"us-gaap": gaap}})


def _rows(year: float, quarters: list[float]) -> list[dict]:
    row = {"field": "depreciation", "unit": "USD", "derived": False, "fiscal_year": None}
    out = [{**row, "period_type": facts.ANNUAL, "fiscal_year": 2025, "period_start": START, "period_end": END,
            "value": year, "accn": K10, "filed": date(2026, 2, 25), "form": "10-K", "first_value": year,
            "first_accn": K10, "first_filed": date(2026, 2, 25)}]
    out += [{**row, "period_type": facts.QUARTERLY, "period_start": None, "period_end": e, "value": v,
             "accn": Q.format(i), "filed": e, "form": "10-Q"} for i, (e, v) in enumerate(zip(QUARTER_ENDS, quarters))]
    return out


def _year(rows):
    return next(r for r in rows if r["period_type"] == facts.ANNUAL)


def test_jazz_takes_the_depreciation_and_amortization_sum_its_10k_tags_on_the_year():
    # The served year was `DepreciationDepletionAndAmortization` 41.6 m; the 10-K also tags `Depreciation` 41.636 m and
    # `AmortizationOfIntangibleAssets` 654.661 m on the year, and the four quarters add up to 696.3 m.
    index = _index({"DepreciationDepletionAndAmortization": 41.6 * M, "Depreciation": 41.636 * M,
                    "AmortizationOfIntangibleAssets": 654.661 * M})
    rows = _rows(41.6 * M, [164.8 * M, 174.0 * M, 178.3 * M, 179.2 * M])
    facts._widen_year_da(rows, index)
    year = _year(rows)
    assert year["value"] == 41.636 * M + 654.661 * M
    assert (year["accn"], year["form"], year["derived"]) == (K10, "10-K", False)
    assert year["first_value"] is None                                    # a sum has no first-reported value
    assert [r["value"] for r in rows if r["period_type"] == facts.QUARTERLY] == [164.8 * M, 174.0 * M, 178.3 * M,
                                                                                 179.2 * M]


def test_a_single_wider_tag_keeps_its_own_first_reported_value():
    index = _index({"DepreciationDepletionAndAmortization": 1_200 * M, "DepreciationAndAmortization": 3_631 * M})
    rows = _rows(1_200 * M, [843 * M, 817 * M, 851 * M, 1_120 * M])           # CRM FY2026's shape
    facts._widen_year_da(rows, index)
    year = _year(rows)
    assert year["value"] == 3_631 * M and year["first_value"] == 3_631 * M


def test_wide_quarters_with_no_wide_line_on_the_10k_leave_the_year_alone():
    # LFUS: three 10-Qs tag a wide line; the year (134.7 m) is right and the 10-K tags nothing near the quarters.
    index = _index({"Depreciation": 73.0 * M, "AmortizationOfIntangibleAssets": 61.7 * M})
    rows = _rows(134.7 * M, [475.6 * M, 516.6 * M, 523.9 * M, 34.0 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 134.7 * M


def test_a_line_that_overshoots_the_quarters_is_not_taken():
    # CMTL: year 9.8 m, quarters 22.6 m, the 10-K's `DepreciationAndAmortization` 24.5 m is 8 % above them.
    index = _index({"DepreciationDepletionAndAmortization": 9.8 * M, "DepreciationAndAmortization": 24.5 * M})
    rows = _rows(9.8 * M, [5.6 * M, 5.7 * M, 5.6 * M, 5.7 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 9.8 * M


def test_a_year_wider_than_its_quarters_is_never_lowered():
    # AAL: year 2,200 m, quarters 1,890 m, and the 10-K tags the quarters' narrower line too.
    index = _index({"DepreciationDepletionAndAmortization": 2_200 * M, "DepreciationAndAmortization": 1_890 * M})
    rows = _rows(2_200 * M, [470 * M, 470 * M, 475 * M, 475 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 2_200 * M


def test_no_change_without_four_quarters_or_on_a_line_only_a_10q_tags():
    index = _index({"Depreciation": 41.636 * M, "AmortizationOfIntangibleAssets": 654.661 * M})
    rows = _rows(41.6 * M, [338.8 * M, 178.3 * M, 179.2 * M])                # three quarters that add up to the line
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 41.6 * M
    quarterly_form = _index({"Depreciation": 41.636 * M, "AmortizationOfIntangibleAssets": 654.661 * M}, form="10-Q")
    rows = _rows(41.6 * M, [164.8 * M, 174.0 * M, 178.3 * M, 179.2 * M])
    facts._widen_year_da(rows, quarterly_form)
    assert _year(rows)["value"] == 41.6 * M


def test_a_line_filed_before_the_served_year_is_not_taken():
    # A restated year (served from the 2026 10-K) is never lifted back to the line an older filing tagged.
    index = _index({"Depreciation": 41.636 * M, "AmortizationOfIntangibleAssets": 654.661 * M}, filed="2025-02-25")
    rows = _rows(41.6 * M, [164.8 * M, 174.0 * M, 178.3 * M, 179.2 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 41.6 * M


def test_a_two_tag_line_with_a_negative_part_and_quarters_adding_to_zero_are_left_alone():
    index = _index({"Depreciation": 760.0 * M, "AmortizationOfIntangibleAssets": -63.7 * M})
    rows = _rows(41.6 * M, [164.8 * M, 174.0 * M, 178.3 * M, 179.2 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 41.6 * M
    rows = _rows(-5.0 * M, [1.0 * M, -1.0 * M, 2.0 * M, -2.0 * M])
    facts._widen_year_da(rows, _index({"DepreciationAndAmortization": 0.0}))   # no division by a zero total
    assert _year(rows)["value"] == -5.0 * M


def test_of_two_fitting_lines_the_one_closest_to_the_quarters_is_taken():
    index = _index({"DepreciationAndAmortization": 690.0 * M, "Depreciation": 41.636 * M,
                    "AmortizationOfIntangibleAssets": 654.661 * M})
    rows = _rows(41.6 * M, [164.8 * M, 174.0 * M, 178.3 * M, 179.2 * M])
    facts._widen_year_da(rows, index)
    assert _year(rows)["value"] == 41.636 * M + 654.661 * M


def test_through_fact_rows_jazz_shaped_filer_serves_the_wider_year():
    # A JAZZ-shaped document: the 10-K tags the narrow first rung and both rung-4 lines on the year; each quarter
    # (Q4 as the 10-K's own 3-month fact) tags the two rung-4 lines.
    def f(v, end, start, fp, form="10-Q", accn=Q.format(0), filed="2025-11-05"):
        return fx._fact(v, end, accn, filed, form, fp, 2025, start)
    year = lambda v: f(v, END.isoformat(), START.isoformat(), "FY", "10-K", K10, "2026-02-25")
    spans = [("2025-03-31", "2025-01-01", "Q1"), ("2025-06-30", "2025-04-01", "Q2"), ("2025-09-30", "2025-07-01", "Q3")]
    quarter = lambda vals: [f(v, e, s, fp, accn=Q.format(i + 1))
                            for i, (v, (e, s, fp)) in enumerate(zip(vals, spans))] + [
        f(vals[3], END.isoformat(), "2025-10-01", "Q4", "10-K", K10, "2026-02-25")]
    gaap = {"Revenues": {"units": {"USD": [year(4_000_000)] + quarter([1_000_000] * 4)}},
            "DepreciationDepletionAndAmortization": {"units": {"USD": [year(41_600)]}},
            "Depreciation": {"units": {"USD": [year(41_636)] + quarter([10_400, 10_400, 10_400, 10_436])}},
            "AmortizationOfIntangibleAssets": {"units": {"USD": [year(654_661)] + quarter([154_400, 163_600, 167_900,
                                                                                          168_761])}}}
    rows = facts.fact_rows({"cik": 1232524, "entityName": "JAZZ", "facts": {"us-gaap": gaap}}, "1232524")[0]
    served = {(r["period_type"], r["period_end"]): r["value"] for r in rows if r["field"] == "depreciation"}
    assert served[(facts.ANNUAL, END)] == 41_636 + 654_661
    assert sum(v for (t, _), v in served.items() if t == facts.QUARTERLY) == 41_636 + 654_661
    assert sec_edgar.EXTRACT_VERSION >= 5
