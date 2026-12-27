"""#3000: a share count filed in thousands or millions is put right where the filer's own figures prove it.

The figures are the filers' own (SEC companyfacts, read on 27 Dec 2026). No network.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

DILUTED, BASIC = "WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"
TAGS = {"profit": ("NetIncomeLoss", "USD"), "eps": ("EarningsPerShareDiluted", "USD/shares"), "shares": (DILUTED, "shares"),
        "revenue": ("Revenues", "USD"), "basic": (BASIC, "shares")}
STARTS = {"03-31": "01-01", "06-30": "04-01", "09-30": "07-01"}


def _filer(quarters: dict[str, dict]) -> dict:
    """Companyfacts of one 10-Q per quarter end (``quarters``: end -> the ``TAGS`` it files)."""
    gaap: dict = {}
    for n, (end, filed) in enumerate(sorted(quarters.items())):
        for name, value in filed.items():
            tag, unit = TAGS[name]
            day = f"{end[:4]}-{int(end[5:7]) + 1:02d}-20"
            gaap.setdefault(tag, {"units": {unit: []}})["units"][unit].append(
                fx._fact(value, end, f"0000000001-26-{n:06d}", day, "10-Q", f"Q{int(end[5:7]) // 3}", int(end[:4]),
                         f"{end[:4]}-{STARTS[end[5:]]}"))
    return {"cik": 1, "entityName": "X", "facts": {"us-gaap": gaap}}


def _counts(quarters: dict[str, dict], field: str = "diluted_shares") -> dict[str, float]:
    rows, _company, _n = facts.fact_rows(_filer(quarters), "1")
    return {str(r["period_end"]): round(r["value"], 3) for r in rows if r["field"] == field and r["period_type"] == "quarterly"}


def _q(profit: float, eps: float | None, shares: float, revenue: float = 300e6, **more) -> dict:
    return {"profit": profit, "shares": shares, "revenue": revenue, **({} if eps is None else {"eps": eps}), **more}


TEMPUS = {"2026-03-31": _q(-125.919e6, -0.70, 178_964, basic=178_964), "2026-09-30": _q(-14.851e6, -0.08, 181_311, basic=181_311)}


def test_a_count_in_thousands_or_millions_becomes_shares_and_is_counted():
    rows, _company, counts = facts.fact_rows(_filer(TEMPUS), "1")
    served = {(r["field"], r["period_end"]): r for r in rows}
    count = served["diluted_shares", date(2026, 9, 30)]
    assert (count["value"], count["first_value"], count["derived"]) == (181_311_000, 181_311_000, True)
    # No basic EPS is filed: the basic counts follow the diluted ones, so four counts are put right.
    assert served["basic_shares", date(2026, 9, 30)]["value"] == 181_311_000 and counts["share_units"] == 4
    mcd = {"2026-06-30": _q(2.4e9, 3.38, 711.1, 6e9), "2026-09-30": _q(2.486e9, 3.51, 708.3, 7e9)}
    assert _counts(mcd) == {"2026-06-30": 711_100_000, "2026-09-30": 708_300_000}


def test_a_count_too_large_is_put_right_beside_a_period_that_agrees():
    repay = {"2026-06-30": _q(-9.2e6, -0.11, 83_285_379), "2026-09-30": _q(-9.337e6, -0.11, 83_502_242_000)}
    assert _counts(repay) == {"2026-06-30": 83_285_379, "2026-09-30": 83_502_242}


def test_the_figure_that_is_out_of_scale_is_found_by_the_filers_other_periods():
    """Each filer's second quarter has a net income over EPS a thousand or a million times off its count, and each time
    another figure is the wrong one."""
    before = _q(544e6, 0.60, 907e6, 5.3e9)
    seen = {
        "count": _counts({"2022-06-30": before, "2022-09-30": _q(544e6, 0.60, 910.0, 5.3e9)}),
        "eps": _counts({"2022-06-30": before, "2022-09-30": _q(544e6, 600_000, 910e6, 5.3e9)}),       # Halliburton
        "profit": _counts({"2022-06-30": before, "2022-09-30": _q(544e9, 0.60, 910e6, 5.3e9)}),
        "profit, no other period": _counts({"2022-09-30": _q(544e9, 0.60, 910e6, 5.3e9)})}
    assert {k: v["2022-09-30"] for k, v in seen.items()} == {k: 910e6 for k in seen}


def test_a_reverse_split_and_a_company_before_its_listing_keep_their_counts():
    split = {"2026-03-31": _q(-5e6, -0.01, 500e6), "2026-06-30": _q(-5e6, -10.0, 500_000)}
    shell = {"2025-03-31": _q(-17.983e6, -17_983.0, 1.0), "2026-06-30": _q(-14.851e6, -0.08, 181_311)}
    assert _counts(split) == {"2026-03-31": 500e6, "2026-06-30": 500_000}
    assert _counts(shell) == {"2025-03-31": 1.0, "2026-06-30": 181_311_000}      # the same filer's other count is put right


def test_a_count_without_a_usable_eps_follows_its_neighbours():
    """A quarter without EPS, and Taboola's September 2026, whose EPS (60) is in the wrong unit as well."""
    middle = {**TEMPUS, "2026-06-30": _q(5.642e6, None, 182_397)}
    assert _counts(middle)["2026-06-30"] == 182_397_000
    taboola = {"2026-03-31": _q(-4.3e6, -0.015, 288_764_244), "2026-06-30": _q(4.317e6, 0.015, 291_392_907_000),
               "2026-09-30": _q(18.365e6, 60.0, 285_802_613_000)}
    assert _counts(taboola) == {"2026-03-31": 288_764_244, "2026-06-30": 291_392_907, "2026-09-30": 285_802_613}
