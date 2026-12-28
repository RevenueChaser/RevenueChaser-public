"""#2973: a quarter calculated from two cumulative figures takes both from one basis when only one of them was restated.

The figures are the SEC's companyfacts of 26 and 28 Dec 2026, in millions: Kontoor (KTB), Fortive (FTV) and Harmonic
(HLIT) revenue, Box (BOX) capital expenditure. The amended report and the small correction are invented.
"""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import sec_edgar as se

REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"
CAPEX = "PaymentsToAcquirePropertyPlantAndEquipment"


def _quarters(start: str, *facts, concept: str = REVENUE, field: str = "revenue") -> dict:
    """``{period end: value}`` of the quarters read from ``(end, value, filed, form)`` cumulative facts of one year; a
    fifth item is another start."""
    rows = [{"start": more[0] if more else start, "end": end, "val": val, "filed": filed, "form": form,
             "fp": "FY" if form.startswith("10-K") else "Q3", "accn": filed} for end, val, filed, form, *more in facts]
    body = {"facts": {"us-gaap": {concept: {"units": {"USD": rows}}}}}
    return {r["period"]: r[field] for r in se.extract_quarterly(body)}


KTB = [("2025-09-27", 2134.375, "2025-11-03", "10-Q"), ("2026-01-03", 3152.456, "2026-03-04", "10-K")]
KTB_RESTATED = ("2025-09-27", 1582.105, "2026-11-05", "10-Q")
FTV = [("2024-09-27", 4611.5, "2024-10-30", "10-Q"), ("2024-09-27", 3008.1, "2025-10-29", "10-Q")]


def test_nine_months_restated_after_the_year_was_filed():
    served = _quarters("2024-12-29", *KTB, KTB_RESTATED)
    assert served["2026-01-03"] == pytest.approx(1018.081)                       # not 3,152.5 - 1,582.1 = 1,570.4
    assert served == _quarters("2024-12-29", *KTB)                               # as it was before the restatement


def test_the_longer_figure_restated_after_the_shorter_one_was_last_filed():
    # Fortive's nine months of 2024 without Ralliant, beside six months that still hold it.
    served = _quarters("2024-01-01",
                       ("2024-06-28", 3076.9, "2024-07-24", "10-Q"), ("2024-06-28", 3076.9, "2025-07-30", "10-Q"), *FTV)
    assert served["2024-09-27"] == pytest.approx(1534.6)                         # as Fortive reported it; not -68.8


def test_the_newest_two_stay_where_they_belong_together():
    both = _quarters("2024-01-01", *FTV,
                     ("2024-12-31", 6231.8, "2025-02-25", "10-K"), ("2024-12-31", 4080.9, "2026-02-25", "10-K"))
    assert both["2024-12-31"] == pytest.approx(1072.8)                          # Fortive restated both; it reports this
    small = _quarters("2024-12-29", *KTB, ("2025-09-27", 2142.0, "2026-11-05", "10-Q"))
    assert small["2026-01-03"] == pytest.approx(3152.456 - 2142.0)               # 0.4 %: a correction, no other basis
    amended = _quarters("2024-12-29", *KTB, ("2025-09-27", 2034.375, "2026-04-05", "10-Q/A"))
    assert amended["2026-01-03"] == pytest.approx(3152.456 - 2034.375)           # the nine months themselves were wrong
    slip = _quarters("2024-12-29", KTB[0], KTB[1], ("2026-01-03", 4000.0, "2026-04-28", "10-K/A"),
                     ("2026-01-03", 3152.456, "2027-03-04", "10-K"))
    assert slip["2026-01-03"] == pytest.approx(1018.081)                         # a figure given wrong once, then as before
    # The control: the same shapes with a restatement by a later year's report do step back.
    later = _quarters("2024-12-29", *KTB, ("2025-09-27", 2034.375, "2026-11-05", "10-Q"))
    assert later["2026-01-03"] == pytest.approx(1018.081)


def test_a_year_that_stood_on_the_new_basis_from_the_start_keeps_the_restated_nine_months():
    # Harmonic's 10-K for 2025 leaves its video business out of 2025 and 2024; the nine months follow in the next 10-Q.
    before, after = (("2024-12-31", 678.722, "2025-02-14", "10-K", "2024-01-01"),
                     ("2024-12-31", 488.2, "2026-02-24", "10-K", "2024-01-01"))
    hlit = [("2025-09-26", 413.544, "2025-11-04", "10-Q"), ("2025-12-31", 360.523, "2026-02-24", "10-K"),
            ("2025-09-26", 262.288, "2026-11-06", "10-Q")]
    assert _quarters("2025-01-01", *hlit, before, after)["2025-12-31"] == pytest.approx(98.235)      # not -53.0
    # The control: without that sign, and where the 10-K repeats the year before as it was, the quarter steps back.
    same = ("2024-12-31", 678.722, "2026-02-24", "10-K", "2024-01-01")
    ktb = _quarters("2024-12-29", *KTB, KTB_RESTATED, ("2024-12-28", 2607.6, "2025-02-25", "10-K", "2023-12-31"),
                    ("2024-12-28", 2607.6, "2026-03-04", "10-K", "2023-12-31"))
    assert ktb["2026-01-03"] == pytest.approx(1018.081)
    assert "2025-12-31" not in _quarters("2025-01-01", *hlit, before, same)                 # below zero: no revenue


def test_a_quarter_the_filer_reports_is_never_calculated():
    reported = ("2026-01-03", 1000.0, "2026-03-04", "10-K", "2025-09-28")
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED, reported)["2026-01-03"] == 1000.0
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_a_cash_flow_line_steps_back_as_well():
    served = _quarters("2025-02-01",
                       ("2025-10-31", 4.152, "2025-12-03", "10-Q"), ("2026-01-31", 6.074, "2026-03-09", "10-K"),
                       ("2025-10-31", 3.9, "2026-12-02", "10-Q"), concept=CAPEX, field="capex")
    assert served["2026-01-31"] == pytest.approx(1.922)
