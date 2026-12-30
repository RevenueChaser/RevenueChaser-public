"""A company's depreciation and amortization stays on one line: the quarters on the tag of the year (#3337, Entergy), no
quarter of ``Depreciation`` alone between wider ones (#3339, IDACORP), and a year on its quarters' line also where a later
report restated that (#3344, Salesforce and Better Home & Finance)."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

LONG, SHORT = "DepreciationAmortizationAndAccretionNet", "DepreciationDepletionAndAmortization"
ENDS = {3: "03-31", 6: "06-30", 9: "09-30", 12: "12-31"}


def _report(year: int, months: int) -> tuple[str, str, str, str]:
    """``(accession, filed, form, fp)`` of the report on ``months`` months of ``year``."""
    filed = f"{year + 1}-02-20" if months == 12 else f"{year}-{months + 1:02d}-30"
    return (f"0000000001-{year % 100}-{months:06d}", filed, "10-K" if months == 12 else "10-Q",
            "FY" if months == 12 else f"Q{months // 3}")


def _span(value: float, year: int, months: int, first: int = 1, report: tuple | None = None) -> dict:
    """A figure for the months ``first`` to ``months`` of ``year``, from the report on them or from ``report``."""
    accn, filed, form, fp = _report(*(report or (year, months)))
    return fx._fact(value, f"{year}-{ENDS[months]}", accn, filed, form, fp, (report or (year,))[0], f"{year}-{first:02d}-01")


def _served(tags: dict[str, list[dict]], field: str = "depreciation") -> dict[tuple[str, str], float]:
    every = {(f["start"], f["end"]): {**f, "val": 10_000} for items in tags.values() for f in items}
    doc = {"Revenues": list(every.values()), **tags}
    rows = facts.fact_rows({"cik": 1, "entityName": "X", "facts": {"us-gaap": {
        t: {"units": {"USD": items}} for t, items in doc.items()}}}, "1")[0]
    assert not any("alone" in r for r in rows)
    return {(r["period_type"], str(r["period_end"])): round(r["value"], 3) for r in rows if r["field"] == field}


def _entergy(newest: int) -> dict[tuple[str, str], float]:
    """Entergy after the report on ``newest`` months of 2026: years and years to date on the long line, and
    a narrower line that gives the single quarter too since 2024 and only the year before. The years 2024 and 2025
    and the quarters of 2026 but the first are its own, in millions."""
    long, short = [_span(2_100.0, 2022, 12)], [_span(2_000.0, 2023, 12)]
    for year, wide, narrow in ((2023, (500.0, 1_000.0, 1_600.0, 2_200.0), None),
                               (2024, (600.0, 1_200.0, 1_830.0, 2_443.6), (550.0, 560.0, 570.0, 2_233.2)),
                               (2025, (620.0, 1_250.0, 1_900.0, 2_537.1), (570.0, 575.0, 580.0, 2_305.6)),
                               (2026, (660.0, 1_331.5, 2_012.5), (600.0, 607.7, 611.6))):
        months = [m for m in (3, 6, 9, 12) if year < 2026 or m <= newest]
        long += [_span(v, year, m) for m, v in zip(months, wide)]
        if narrow:
            short += [_span(v, year, m, 1 if m == 12 else m - 2) for m, v in zip(months, narrow)]
            short += [_span(sum(narrow[:m // 3]), year, m) for m in months if m in (6, 9)]
    return _served({LONG: long, SHORT: short})


def test_the_quarters_stay_on_the_tag_of_the_year_after_each_report_of_the_year():
    after = {months: _entergy(months) for months in (3, 6, 9)}
    first = after[3]
    assert first[("quarterly", "2023-06-30")] == 500.0 and first[("quarterly", "2025-12-31")] == 637.1
    for year, total in ((2023, 2_200.0), (2024, 2_443.6), (2025, 2_537.1)):
        assert first[("annual", f"{year}-12-31")] == total
        assert round(sum(first[("quarterly", f"{year}-{end}")] for end in ENDS.values()), 3) == total
    # The second and third quarter stand alone on the narrow line only: that took the whole series before.
    assert after[6] == {**first, ("quarterly", "2026-06-30"): 671.5}
    assert after[9] == {**after[6], ("quarterly", "2026-09-30"): 681.0}


def test_a_tag_the_company_left_or_whose_quarters_miss_the_year_does_not_take_the_series():
    def quarters(value):
        return [_span(value, 2025, m, m - 2) for m in (3, 6, 9)]
    narrow = [*quarters(50.0), _span(200.0, 2025, 12), _span(51.0, 2026, 3)]
    older = [_span(v, 2024, m) for m, v in ((3, 60.0), (6, 120.0), (9, 180.0), (12, 240.0))]
    kept = {("quarterly", "2025-06-30"): 50.0, ("quarterly", "2026-03-31"): 51.0}
    # The wider tag ends with 2024.
    assert kept.items() <= _served({SHORT: narrow, LONG: older}).items()
    # It goes on, but its four quarters are not its year: the year is served from it, the quarters are not.
    gone_on = [*older, *quarters(70.0), _span(330.0, 2025, 12), _span(90.0, 2025, 12, 10, (2025, 12)), _span(71.0, 2026, 3)]
    ytd = _served({SHORT: [*narrow, _span(52.0, 2026, 6, 4)], LONG: [*gone_on, _span(142.0, 2026, 6)]})
    assert {**kept, ("quarterly", "2026-06-30"): 52.0}.items() <= ytd.items()


def _idacorp(first_quarter: bool) -> dict[str, list[dict]]:
    """IDACORP: the wide line for years to date, ``Depreciation`` for the single quarters; in millions, its own
    figures but for the narrow quarters of 2025."""
    wide = [_span(v, 2025, m) for m, v in ((3, 60.818), (6, 123.556), (9, 190.260), (12, 258.402))]
    wide += [_span(136.805, 2026, 6), _span(210.989, 2026, 9)]
    narrow = [_span(v, 2025, m, m - 2) for m, v in ((3, 59.0), (6, 61.0), (9, 64.8))]
    narrow += [_span(251.072, 2025, 12), _span(66.344, 2026, 6, 4), _span(71.928, 2026, 9, 7)]
    if first_quarter:
        wide.append(_span(69.0, 2026, 3))
        narrow.append(_span(65.0, 2026, 3))
    return {SHORT: wide, "Depreciation": narrow}


def test_a_quarter_of_depreciation_alone_beside_wider_quarters_is_unknown():
    missing = _served(_idacorp(False))
    assert ("quarterly", "2026-06-30") not in missing
    assert missing[("quarterly", "2026-09-30")] == 74.184 and missing[("ytd", "2026-09-30")] == 210.989
    assert missing[("quarterly", "2025-12-31")] == 68.142
    assert _served(_idacorp(False), "depreciation_tangible")[("quarterly", "2026-06-30")] == 66.344
    there = _served(_idacorp(True))
    assert there[("quarterly", "2026-06-30")] == 67.805 and there[("quarterly", "2026-03-31")] == 69.0
    # A company without a wider line keeps ``Depreciation`` (#271), and so does one whose wider line is as good as it.
    tags = _idacorp(False)
    alone = _served({"Depreciation": tags["Depreciation"]})
    assert alone[("quarterly", "2026-06-30")] == 66.344 and alone[("annual", "2025-12-31")] == 251.072
    tags["Depreciation"] = [{**f, "val": 74.0} if f["end"] == "2026-09-30" else f for f in tags["Depreciation"]]
    assert _served(tags)[("quarterly", "2026-06-30")] == 66.344


def test_a_year_takes_its_quarters_line_where_a_later_report_restated_it():
    def year(later: list[dict], quarters=(170.0, 180.0, 195.0, 207.6)) -> float:
        spans = [_span(v, 2017, m, m - 2) for m, v in zip((3, 6, 9, 12), quarters)]
        return _served({SHORT: [_span(373.0, 2017, 12), _span(373.0, 2017, 12, report=(2018, 12))],
                        "DepreciationAndAmortization": [*spans, *later]})[("annual", "2017-12-31")]
    # Salesforce: the four quarters are the 752.6 m of the first report; the next one gives the year as 784 m.
    first, next_one = _span(752.6, 2017, 12), _span(784.0, 2017, 12, report=(2018, 12))
    assert year([first, next_one]) == 784.0
    assert year([first]) == 373.0                   # the served year is of the later report: never back to an older line
    assert year([_span(700.0, 2017, 12), next_one]) == 373.0                 # no report gave what the quarters add up to
    # Better Home & Finance: only the quarters as they were first reported add up to the line.
    restated = _span(120.0, 2017, 3, report=(2018, 3))
    assert year([restated, _span(752.6, 2017, 12, report=(2018, 12))]) == 752.6
