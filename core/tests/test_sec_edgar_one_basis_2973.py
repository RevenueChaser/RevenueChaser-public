"""#2973: a quarter calculated from two cumulative figures takes both from one basis when only one of them was restated.

The figures are the SEC's companyfacts of 26 and 28 Dec 2026, in millions: Kontoor (KTB), Fortive (FTV) and Harmonic
(HLIT) revenue, Box (BOX) capital expenditure, Republic Airways (RJET), Pelthos (PTHS), Americas Gold (USAS) and
American Resources (AREC), SkyAI, Aimco (AIV), Honeywell (HON), Baxter (BAX), BKV, NextDecade (NEXT),
Zura Bio (ZURA), RadNet (RDNT), Electromed (ELMD), OptimizeRx (OPRX), CSX, UWM (UWMC), XPO,
International Paper (IP), Global Payments (GPN), The Awareness Group, Array Technologies (ARRY), ScanSource (SCSC),
Table Trac (TBTC), Mondelez (MDLZ), DowDuPont (DD), Kratos (KTOS), Cuentas (CUEN), TransMontaigne,
Kopin (KOPN), Marriott Vacations (VAC), DISH Network, Soluna (SLNH), Laureate Education (LAUR), Star Equity (STRR),
General Motors (GM), Verizon (VZ), IHS Holding (IHS), Zoetis (ZTS) and Griffon (GFF).
The amended report, the small correction, the 3,700 m and the year changed twice from 1,100 m are invented.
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


def _tag(*facts) -> dict:
    """The facts of one tag, each ``(start, end, value, filed, form)``."""
    return {"units": {"USD": [{"start": start, "end": end, "val": val, "filed": filed, "form": form, "fp": "Q3",
                               "accn": filed} for start, end, val, filed, form in facts]}}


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
    # BKV's 10-K/A put the year 2025 on its new basis, the next 10-Q the nine months.
    year = _quarters("2025-01-01", ("2025-09-30", 635.966, "2025-11-10", "10-Q"),
                     ("2025-12-31", 893.781, "2026-03-06", "10-K"), ("2025-12-31", 1140.773, "2026-08-19", "10-K/A"),
                     ("2025-09-30", 825.474, "2026-11-05", "10-Q"))
    assert year["2025-12-31"] == pytest.approx(315.299)                          # not 1,140.8 - 636.0 = 504.8
    slip = _quarters("2024-12-29", KTB[0], KTB[1], ("2026-01-03", 4000.0, "2026-04-28", "10-K/A"),
                     ("2026-01-03", 3152.456, "2027-03-04", "10-K"))
    assert slip["2026-01-03"] == pytest.approx(1018.081)                         # given wrong once, then as before
    alone = _quarters("2024-12-29", *KTB, ("2026-01-03", 3200.0, "2026-04-28", "10-K/A"))
    assert alone["2026-01-03"] == pytest.approx(3200.0 - 2134.375)               # the year alone was wrong (#3363)
    # The control: the same shapes with a restatement by a later year's report do step back.
    restated = _quarters("2024-12-29", *KTB, ("2026-01-03", 3200.0, "2027-03-04", "10-K"))
    assert restated["2026-01-03"] == pytest.approx(1018.081)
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
    # A year above the old nine months, whose last quarter is no outlier either way (invented, #3363).
    larger = [hlit[0], ("2025-12-31", 500.0, "2026-02-24", "10-K"), hlit[2]]
    assert _quarters("2025-01-01", *larger, before, after)["2025-12-31"] == pytest.approx(500.0 - 262.288)
    assert _quarters("2025-01-01", *larger, before, same)["2025-12-31"] == pytest.approx(500.0 - 413.544)
    ktb = _quarters("2024-12-29", *KTB, KTB_RESTATED, ("2024-12-28", 2607.6, "2025-02-25", "10-K", "2023-12-31"),
                    ("2024-12-28", 2607.6, "2026-03-04", "10-K", "2023-12-31"))
    assert ktb["2026-01-03"] == pytest.approx(1018.081)
    # Its revenue shows it without that sign too: the quarter before the restatement would be below zero.
    assert _quarters("2025-01-01", *hlit, before, same)["2025-12-31"] == pytest.approx(98.235)


def test_a_year_is_on_the_later_basis_only_where_the_nine_months_had_not_moved_and_move_as_far():
    # Aimco sold twice: its nine months of 2025 were without the first part already, as the year is.
    aiv = _quarters("2025-01-01", ("2024-09-30", 154.5, "2024-11-07", "10-Q", "2024-01-01"),
                    ("2024-09-30", 101.6, "2025-11-10", "10-Q", "2024-01-01"),
                    ("2024-12-31", 208.7, "2025-02-24", "10-K", "2024-01-01"),
                    ("2024-12-31", 137.7, "2026-03-02", "10-K", "2024-01-01"),
                    ("2025-09-30", 103.847, "2025-11-10", "10-Q"), ("2025-12-31", 138.486, "2026-03-02", "10-K"),
                    ("2025-09-30", 69.734, "2026-11-09", "10-Q"))
    assert aiv["2025-12-31"] == pytest.approx(34.639)                            # not 68.8
    # Honeywell's year is without Solstice (12 % of the year before); the later nine months lost the aerospace part too.
    hon = _quarters("2025-01-01", ("2024-12-31", 8699.0, "2025-02-14", "10-K", "2024-01-01"),
                    ("2024-12-31", 7667.0, "2026-02-17", "10-K", "2024-01-01"),
                    ("2025-09-30", 7031.0, "2025-10-23", "10-Q"), ("2025-12-31", 8127.0, "2026-02-17", "10-K"),
                    ("2025-09-30", 2563.0, "2026-10-22", "10-Q"), concept="OperatingIncomeLoss", field="ebit")
    assert hon["2025-12-31"] == pytest.approx(1096.0)                            # not 5,564


def test_a_corrected_first_quarter_is_on_the_later_basis_itself():
    # Baxter's 10-K of 2020 restated the first quarter of 2018 and its half year alike.
    rows = [{"start": "2018-01-01", "end": end, "val": val, "filed": filed, "form": form, "accn": filed, "fp": fp}
            for end, val, filed, form, fp in (("2018-03-31", 447.0, "2018-05-09", "10-Q", "Q1"),
                                              ("2018-03-31", 430.0, "2020-03-17", "10-K", "Q1"),
                                              ("2018-06-30", 852.0, "2018-08-06", "10-Q", "Q2"),
                                              ("2018-06-30", 832.0, "2020-03-17", "10-K", "Q2"))]
    body = {"facts": {"us-gaap": {"NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": rows}}}}}
    served = {r["period"]: r["operating_cash_flow"] for r in se.extract_quarterly(body)}
    assert served == {"2018-03-31": 430.0, "2018-06-30": 402.0}                  # not 405
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)     # the control


def test_a_quarter_the_filer_reports_is_never_calculated():
    reported = ("2026-01-03", 1000.0, "2026-03-04", "10-K", "2025-09-28")
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED, reported)["2026-01-03"] == 1000.0
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_a_cash_flow_line_steps_back_as_well():
    served = _quarters("2025-02-01",
                       ("2025-10-31", 4.152, "2025-12-03", "10-Q"), ("2026-01-31", 6.074, "2026-03-09", "10-K"),
                       ("2025-10-31", 3.9, "2026-12-02", "10-Q"), concept=CAPEX, field="capex")
    assert served["2026-01-31"] == pytest.approx(1.922)


def _reverse_merger(tag: str, *facts) -> dict:
    """Republic Airways: its first yearly report after the merger is Republic's, the nine months before it Mesa's."""
    return {tag: {"units": {"USD": [
        {"start": "2025-01-01", "end": end, "val": val, "filed": filed, "form": form, "accn": filed,
         "fp": "FY" if form == "10-K" else "Q3"} for end, val, filed, form in facts]}}}


def test_a_merger_that_puts_another_company_into_the_year_keeps_the_newest_two():
    revenue = _reverse_merger(REVENUE, ("2025-09-30", 278.206, "2025-11-21", "10-Q"),
                              ("2025-12-31", 1346.4, "2026-03-19", "10-K"), ("2025-09-30", 968.6, "2026-10-30", "10-Q"))
    profit = _reverse_merger("NetIncomeLoss", ("2025-09-30", -51.898, "2025-11-21", "10-Q"),
                             ("2025-12-31", 76.2, "2026-03-19", "10-K"), ("2025-09-30", 71.2, "2026-10-30", "10-Q"))
    both = {r["period"]: r for r in se.extract_quarterly({"facts": {"us-gaap": {**revenue, **profit}}})}["2025-12-31"]
    assert both["revenue"] == pytest.approx(377.8)                               # not 1,346.4 - 278.2 = 1,068.2
    assert both["net_income"] == pytest.approx(5.0)                              # its revenue shows it; not 128.1
    # The control: a profit alone has no pace, so without that revenue it steps back like any other line.
    alone = {r["period"]: r for r in se.extract_quarterly({"facts": {"us-gaap": profit}})}["2025-12-31"]
    assert alone["net_income"] == pytest.approx(128.098)


def test_a_merger_that_reaches_the_half_year_first_keeps_the_newest_two():
    # Republic's half year of 2025 was filed after the merger, the first nine months before it are Mesa's.
    revenue = _reverse_merger(REVENUE, ("2025-09-30", 278.206, "2025-11-21", "10-Q"),
                              ("2025-06-30", 640.3, "2026-07-31", "10-Q"), ("2025-09-30", 968.6, "2026-10-30", "10-Q"))
    cash = _reverse_merger("NetCashProvidedByUsedInOperatingActivities", ("2025-09-30", -34.612, "2025-11-21", "10-Q"),
                           ("2025-06-30", 142.0, "2026-07-31", "10-Q"), ("2025-09-30", 207.0, "2026-10-30", "10-Q"))
    both = {r["period"]: r for r in se.extract_quarterly({"facts": {"us-gaap": {**revenue, **cash}}})}["2025-09-30"]
    assert both["operating_cash_flow"] == pytest.approx(65.0)                    # not -176.6
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)     # the control


def test_a_quarter_out_of_all_proportion_is_no_step_back():
    # Pelthos tagged 0.294 m of its first 7.406 m of sales with this tag, and all of them a year later.
    pths = _quarters("2025-01-01", ("2025-09-30", 0.294, "2025-11-13", "10-Q"),
                     ("2025-12-31", 16.795, "2026-03-19", "10-K"),
                     ("2025-09-30", 7.406, "2026-11-12", "10-Q"))
    assert pths["2025-12-31"] == pytest.approx(9.389)                            # not 16.501
    arec = _quarters("2025-01-01", ("2025-09-30", 0.045349, "2025-11-17", "10-Q"),
                     ("2025-12-31", 0.0, "2026-05-20", "10-K"),
                     ("2025-09-30", 0.0, "2026-12-23", "10-Q"))
    assert arec["2025-12-31"] == 0.0                                             # a year without sales, not below zero
    sky = _quarters("2025-01-01", ("2025-09-30", 0.306344, "2025-11-14", "10-Q"),
                    ("2025-12-31", 0.20412, "2026-03-31", "10-K"), ("2025-09-30", 0.20412, "2026-11-06", "10-Q"))
    assert sky["2025-12-31"] == 0.0                                              # a quarter without sales, not -0.1
    # The control: a last quarter of 2.2 times the others is only a good one.
    good = _quarters("2024-12-29", *KTB[:1], ("2026-01-03", 3700.0, "2026-03-04", "10-K"), KTB_RESTATED)
    assert good["2026-01-03"] == pytest.approx(3700.0 - 2134.375)


def test_a_turned_sign_is_no_new_basis():
    # Americas Gold gave its capital spending of 2024 below zero, and above zero a year later.
    usas = _quarters("2024-01-01", ("2024-09-30", 13.575, "2024-11-12", "10-Q"),
                     ("2024-12-31", -18.85, "2025-03-27", "10-K"),
                     ("2024-12-31", 18.85, "2026-03-30", "10-K"), concept=CAPEX, field="capex")
    assert usas["2024-12-31"] == pytest.approx(5.275)                            # not -32.4
    # Nor on a line that can be below zero; another figure than the old one turned is a new basis (invented, #3363).
    for now, last in ((18.85, 5.275), (25.0, -18.85 - 13.575)):
        cash = _quarters("2024-01-01", ("2024-09-30", 13.575, "2024-11-12", "10-Q"),
                         ("2024-12-31", -18.85, "2025-03-27", "10-K"), ("2024-12-31", now, "2026-03-30", "10-K"),
                         concept="NetCashProvidedByUsedInOperatingActivities", field="operating_cash_flow")
        assert cash["2024-12-31"] == pytest.approx(last)
    # OptimizeRx did the same with its year 2011, beside nine months without any.
    optimizerx = _quarters("2011-01-01", ("2011-09-30", 0.0, "2011-11-14", "10-Q"),
                           ("2011-12-31", -13.1, "2012-03-30", "10-K"),
                           ("2011-12-31", 13.1, "2013-03-12", "10-K"), concept=CAPEX, field="capex")
    assert optimizerx["2011-12-31"] == pytest.approx(13.1)
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_a_filing_in_the_wrong_unit_is_no_other_basis():
    # NextDecade filed the interest it paid in nine months of 2025 in thousands of millions, and rightly a year later.
    interest = [("2025-09-30", 46339.0, "2025-10-30", "10-Q"), ("2025-12-31", 30.087, "2026-03-02", "10-K"),
                ("2025-09-30", 46.339, "2026-10-29", "10-Q")]
    # Read as an operating cash flow here: interest paid alone makes no record.
    paid = {"concept": "NetCashProvidedByUsedInOperatingActivities", "field": "operating_cash_flow"}
    # Zura Bio's spending was right at first and is repeated in the wrong unit: that quarter does step back.
    spent = [("2025-09-30", 96000.0, "2025-11-13", "10-Q"), ("2025-12-31", 113000.0, "2026-03-19", "10-K"),
             ("2025-09-30", 96.0, "2026-10-27", "10-Q")]
    assert _quarters("2025-01-01", *spent, concept=CAPEX, field="capex")["2025-12-31"] == pytest.approx(17000.0)
    assert _quarters("2025-01-01", *interest, **paid)["2025-12-31"] == pytest.approx(-16.252)    # not -46,308.9
    half = _quarters("2025-01-01", ("2025-06-30", 0.0, "2026-07-30", "10-Q"), *interest, **paid)
    assert half["2025-09-30"] == pytest.approx(46.339)                           # beside six months of nothing too


def test_nine_months_first_filed_as_a_comparative_stand_with_the_restated_year():
    # RadNet's 10-Q of 2020 gives the nine months of 2019 under this tag for the first time, with the capitation revenue
    # that its year holds from the next 10-K on.
    year = ("2019-12-31", 1028.236, "2020-03-16", "10-K"), ("2019-12-31", 1154.179, "2021-03-16", "10-K")
    late = _quarters("2019-01-01", *year, ("2019-09-30", 853.338, "2020-11-09", "10-Q"))
    assert late["2019-12-31"] == pytest.approx(300.841)                          # not 1,028.2 - 853.3 = 174.9
    # The control: nine months filed in their own year are on the basis of the first 10-K.
    assert _quarters("2019-01-01", *year, ("2019-09-30", 727.395, "2019-11-08", "10-Q"))["2019-12-31"] == (
        pytest.approx(300.841))
    # A quarter that stepped back does not part two tags of one revenue either. Electromed's year to June 2018 was
    # restated under both tags, its nine months by 0.1 % only, and the new tag knows just the later figures. Its June
    # quarter is 8.3 m under the old tag then and 7.9 m under the new one.
    nine, year = ("2017-07-01", "2018-03-31"), ("2017-07-01", "2018-06-30")
    later = (*nine, 20.434, "2019-05-07", "10-Q"), (*year, 28.307, "2019-08-27", "10-K")
    old = _tag(("2018-01-01", "2018-03-31", 7.091, "2018-05-08", "10-Q"), (*nine, 20.457, "2018-05-08", "10-Q"),
               (*year, 28.698, "2018-09-25", "10-K"), *later)
    new = _tag(*later, ("2018-07-01", "2018-09-30", 7.276, "2018-11-13", "10-Q"))
    body = {"facts": {"us-gaap": {"Revenues": old, REVENUE: new}}}
    served = {r["period"]: r["revenue"] for r in se.extract_quarterly(body)}
    assert served["2018-03-31"] == pytest.approx(7.091)                          # the older tag still fills it
    assert served["2018-06-30"] == pytest.approx(7.873)


def test_a_first_report_that_cannot_be_is_no_basis():
    # CSX gave its capital spending of 2008 below zero, and a year later above zero, slightly corrected.
    csx = _quarters("2007-12-29", ("2008-09-26", 1308.0, "2009-10-20", "10-Q"),
                    ("2008-12-26", -1740.0, "2010-02-19", "10-K"), ("2008-12-26", 1719.0, "2011-02-18", "10-K"),
                    concept=CAPEX, field="capex")
    assert csx["2008-12-26"] == pytest.approx(411.0)                             # not -3,048
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_two_reports_of_one_day_are_no_restatement():
    # The shell that merged with UWM filed its own 10-K of 2020 and, on the same day, UWM's year in an 8-K/A.
    year = ("2020-01-01", "2020-12-31")
    loss = _tag(("2020-01-01", "2020-09-30", -4.880878, "2020-11-05", "10-Q"),
                (*year, 3382.51, "2021-03-22", "8-K/A"), (*year, -5.807306, "2021-03-22", "10-K"))
    loss["units"]["USD"][-1]["accn"] += "-10-K"                                  # the last one accepted that day
    uwm, = se.extract_quarterly({"facts": {"us-gaap": {"NetIncomeLoss": loss}}})
    assert uwm["net_income"] == pytest.approx(-0.926428)                         # not 3,387.4
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_a_quarter_below_zero_before_it_stepped_back_does_not_part_two_tags():
    # XPO's 10-K of 2023 leaves RXO out of the year 2021. December 2021 is 3,361 m under the old tag, by the newest two
    # figures -2,243 m, and 1,772 m under the new one, which alone goes on after 2024.
    year, spring = ("2021-01-01", "2021-12-31"), ("2022-01-01", "2022-03-31", 1894.0, "2022-05-10", "10-Q")
    old = _tag(("2021-07-01", "2021-09-30", 3270.0, "2021-11-03", "10-Q"),
               ("2021-01-01", "2021-09-30", 9445.0, "2021-11-03", "10-Q"), (*year, 12806.0, "2022-02-16", "10-K"),
               (*year, 7202.0, "2023-02-13", "10-K"), spring)
    new = _tag(("2021-10-01", "2021-12-31", 1772.0, "2023-02-13", "10-K"), spring,
               ("2026-07-01", "2026-09-30", 2373.0, "2026-10-29", "10-Q"))
    served = {r["period"]: r["revenue"] for r in
              se.extract_quarterly({"facts": {"us-gaap": {"Revenues": old, REVENUE: new}}})}
    assert served["2021-09-30"] == pytest.approx(3270.0)                         # the old tag still fills it
    assert (served["2021-12-31"], served["2026-09-30"]) == (1772.0, 2373.0)
    assert _quarters("2024-12-29", *KTB, KTB_RESTATED)["2026-01-03"] == pytest.approx(1018.081)


def test_revenue_after_a_restatement_less_a_cost_from_before_it_is_no_gross_profit():
    # International Paper's 10-K of 2017 restates the year 2016 and reports the last quarter's revenue, not its cost.
    year = ("2016-01-01", "2016-12-31")
    revenue = _tag(("2016-10-01", "2016-12-31", 5381.0, "2017-02-22", "10-K"),
                   ("2016-10-01", "2016-12-31", 5000.0, "2018-02-22", "10-K"))
    cost = _tag(("2016-01-01", "2016-09-30", 11345.0, "2016-11-03", "10-Q"), (*year, 15152.0, "2017-02-22", "10-K"),
                (*year, 14057.0, "2018-02-22", "10-K"))
    served = {r["period"]: r for r in se.extract_quarterly(
        {"facts": {"us-gaap": {"SalesRevenueNet": revenue, "CostOfGoodsSold": cost}}})}
    last = served["2016-12-31"]
    assert (last["revenue"], last["cost_of_revenue"], last["gross_profit"]) == (5000.0, 3807.0, None)   # not 1,193


def test_a_calculated_revenue_and_cost_of_two_bases_give_the_gross_profit_from_before_the_restatement():
    # IHS Holding's report of 2026 restates the year 2023, its nine months stay. The cost of these had been corrected a
    # year before, so it does not step back with the revenue.
    nine, year = ("2023-01-01", "2023-09-30"), ("2023-01-01", "2023-12-31")
    revenue = _tag((*nine, 1615.755, "2023-11-14", "10-Q"), (*nine, 1615.755, "2024-11-12", "10-Q"),
                   (*year, 2125.539, "2024-03-12", "10-K"), (*year, 1925.3, "2026-03-16", "10-K"))
    cost = [(*nine, 949.774, "2023-11-14", "10-Q"), (*nine, 962.628, "2024-11-12", "10-Q"),
            (*year, 1183.306, "2024-03-12", "10-K"), (*year, 1183.306, "2025-03-18", "10-K"),
            (*year, 1036.6, "2026-03-16", "10-K")]

    def gross_profit(*cost):
        body = {"facts": {"us-gaap": {"Revenues": revenue, "CostOfRevenue": _tag(*cost)}}}
        return {r["period"]: r for r in se.extract_quarterly(body)}["2023-12-31"]["gross_profit"]
    assert gross_profit(*cost) == pytest.approx(509.784 - 220.678)               # not 509.8 - 74.0 = 435.8
    # Crane's quarter of 2022 has no earlier figure for one of the two lines: no gross profit then.
    assert gross_profit(*cost[1:2], cost[-1]) is None
    # The other way round (invented): the cost is from before the restatement and the revenue from after it. The gross
    # profit of before, 509.8 - 233.5, would be 142 % of the revenue served, 194.0.
    revenue = _tag((*nine, 1615.755, "2023-11-14", "10-Q"), (*year, 2125.539, "2024-03-12", "10-K"),
                   (*nine, 1006.0, "2024-11-12", "10-Q"), (*year, 1200.0, "2025-03-18", "10-K"))
    assert gross_profit(cost[0], cost[2], (*year, 700.0, "2025-03-18", "10-K")) is None


def test_a_revenue_moved_by_less_than_one_percent_keeps_the_gross_profit_from_before():
    # Zoetis' 10-Q of November 2026 moves the nine months of 2025: the revenue by 14 m, the cost by 25 m. The cost of the
    # last quarter steps back, the revenue is too close to do so.
    nine, year = ("2025-01-01", "2025-09-30"), ("2025-01-01", "2025-12-31")
    body = {"facts": {"us-gaap": {
        "Revenues": _tag((*nine, 7080.0, "2025-11-04", "10-Q"), (*year, 9467.0, "2026-02-12", "10-K"),
                         (*nine, 7094.0, "2026-11-05", "10-Q")),
        "CostOfRevenue": _tag((*nine, 1954.0, "2025-11-04", "10-Q"), (*year, 2666.0, "2026-02-12", "10-K"),
                              (*nine, 1979.0, "2026-11-05", "10-Q"))}}}
    last = {r["period"]: r for r in se.extract_quarterly(body)}["2025-12-31"]
    assert (last["revenue"], last["cost_of_revenue"]) == (2373.0, 712.0)
    assert last["gross_profit"] == pytest.approx(2387.0 - 712.0)                 # neither nothing nor 2,373 - 712


def test_a_shorter_figure_first_filed_after_the_year_that_a_report_still_repeats_is_on_its_old_basis():
    # Griffon's nine months to June 2019 are first filed under this tag in 2020. The next 10-K repeats the year, the one
    # after it takes a sold business out.
    served = _quarters("2018-10-01", ("2019-06-30", 1635.125, "2020-07-31", "10-Q"),
                       ("2019-09-30", 2209.289, "2019-11-22", "10-K"), ("2019-09-30", 2209.289, "2020-11-13", "10-K"),
                       ("2019-09-30", 1874.248, "2021-11-17", "10-K"))
    assert served["2019-09-30"] == pytest.approx(574.164)                        # as Griffon reported it; not 239.1


def test_a_year_restated_twice_goes_back_to_before_both():
    # Global Payments' year 2023 without its issuer business: first in an 8-K, then once more in the next 10-K.
    paid = _quarters("2023-01-01", ("2023-09-30", 7220.607, "2023-10-31", "10-Q"),
                     ("2023-09-30", 7220.607, "2024-10-31", "10-Q"), ("2023-12-31", 9654.419, "2024-02-14", "10-K"),
                     ("2023-12-31", 7333.675, "2025-11-04", "8-K"), ("2023-12-31", 7379.784, "2026-02-20", "10-K"))
    assert paid["2023-12-31"] == pytest.approx(2433.812)                         # neither 159.2 nor 113.1
    # A shorter figure of zero is on no basis: The Awareness Group's year was corrected, and all of it is one quarter.
    aware = _quarters("2023-10-01", ("2024-06-30", 0.0, "2025-08-25", "10-Q"),
                      ("2024-09-30", 0.0524, "2025-08-25", "10-Q"), ("2024-09-30", 0.604789, "2026-04-16", "10-K"))
    assert aware["2024-09-30"] == pytest.approx(0.604789)
    # The nine months were repeated unchanged after the year was first changed: that was a correction of the year.
    twice = _quarters("2023-01-01", ("2023-09-30", 800.0, "2023-11-01", "10-Q"),
                      ("2023-09-30", 800.0, "2024-11-01", "10-Q"), ("2023-12-31", 1100.0, "2024-02-15", "10-K"),
                      ("2023-12-31", 1060.0, "2024-10-01", "8-K"), ("2023-12-31", 900.0, "2026-02-15", "10-K"))
    assert twice["2023-12-31"] == pytest.approx(260.0)                           # not 1,100 - 800 = 300


def test_a_ten_q_says_when_the_year_was_restated():
    # Marriott Vacations' 10-Q of July 2013 restates 2012, the one of October its first three quarters.
    vac = [("2012-09-07", 1138.0, "2012-10-18", "10-Q"), ("2012-09-07", 1140.0, "2013-10-10", "10-Q"),
           ("2012-12-28", 1648.0, "2013-02-22", "10-K"), ("2012-12-28", 1639.0, "2014-02-27", "10-K")]
    served = _quarters("2011-12-31", *vac, ("2012-12-28", 1639.0, "2013-07-18", "10-Q"))
    assert served["2012-12-28"] == pytest.approx(499.0)                          # as it reports it; not 508
    # DISH's 10-Q of May 2012 gives the revenue of one quarter as the year's: no other report has that.
    dish = _quarters("2011-01-01", ("2011-09-30", 10416.943, "2011-11-07", "10-Q"),
                     ("2011-09-30", 10416.943, "2012-11-06", "10-Q"), ("2011-12-31", 14048.393, "2012-02-23", "10-K"),
                     ("2011-12-31", 3224.131, "2012-05-07", "10-Q"), ("2011-12-31", 13074.063, "2014-02-21", "10-K"))
    assert dish["2011-12-31"] == pytest.approx(3631.45)                          # not 13,074.1 - 10,416.9 = 2,657.1
    # Soluna's 10-K of 2013 is filed in the wrong unit, the 10-Q after it gives the year in dollars.
    slnh = _quarters("2013-01-01", ("2013-09-30", 350000.0, "2013-11-07", "10-Q"),
                     ("2013-09-30", 350000.0, "2014-11-07", "10-Q"), ("2013-12-31", 3654.0, "2014-03-06", "10-K"),
                     ("2013-12-31", 3654000.0, "2014-08-07", "10-Q"), ("2013-12-31", 3579000.0, "2015-03-05", "10-K"))
    assert slnh["2013-12-31"] == pytest.approx(3304000.0)                        # not 3,579,000 - 350,000


def _statement(revenue, cost, gross, end: str) -> tuple:
    """Revenue, cost and gross profit of the quarter that ends on ``end``."""
    body = {"facts": {"us-gaap": {REVENUE: _tag(*revenue), "CostOfRevenue": _tag(*cost), "GrossProfit": _tag(*gross)}}}
    served = next(r for r in se.extract_quarterly(body) if r["period"] == end)
    return tuple(served[field] for field in ("revenue", "cost_of_revenue", "gross_profit"))


def test_what_the_first_report_of_the_year_corrected_is_no_restatement_beside_it():
    # Array Technologies' 10-K of 2021 corrects the nine months too, the one of 2023 the year alone.
    nine, year = ("2021-01-01", "2021-09-30"), ("2021-01-01", "2021-12-31")
    array = _statement(
        [(*nine, 640.796, "2021-11-12", "10-Q"), (*nine, 633.442, "2022-04-06", "10-K"),
         (*year, 853.318, "2022-04-06", "10-K"), (*year, 853.318, "2024-02-28", "10-K")],
        [(*nine, 560.872, "2021-11-12", "10-Q"), (*nine, 560.872, "2022-11-09", "10-Q"),
         (*year, 770.459, "2022-04-06", "10-K"), (*year, 785.017, "2024-02-28", "10-K")],
        [(*nine, 79.924, "2021-11-12", "10-Q"), (*nine, 72.570, "2022-04-06", "10-K"),
         (*nine, 72.570, "2022-11-09", "10-Q"), (*year, 82.859, "2022-04-06", "10-K"),
         (*year, 68.301, "2024-02-28", "10-K")], "2021-12-31")
    assert array == pytest.approx((219.876, 209.587, 10.289))                    # not 224.145 and -4.269


def test_revenue_cost_and_gross_profit_of_a_quarter_are_on_one_basis():
    # ScanSource's nine months' cost came under a new tag after the year: it follows the two that stepped back.
    nine, year = ("2017-07-01", "2018-03-31"), ("2017-07-01", "2018-06-30")
    scan = _statement(
        [(*nine, 2852.408, "2018-05-08", "10-Q"), (*year, 3846.260, "2018-08-28", "10-K"),
         (*year, 3164.709, "2020-08-31", "10-K")],
        [(*nine, 2529.632, "2019-05-09", "10-Q"), (*year, 3410.135, "2018-08-28", "10-K"),
         (*year, 2795.403, "2020-08-31", "10-K")],
        [(*nine, 322.776, "2018-05-08", "10-Q"), (*year, 436.125, "2018-08-28", "10-K"),
         (*year, 369.306, "2020-08-31", "10-K")], "2018-06-30")
    assert scan == pytest.approx((993.852, 880.503, 113.349))                    # not 312.3, 265.8 and 46.5
    # Table Trac's cost and gross profit were restated for the nine months as well, its revenue only for the year.
    nine, year = ("2019-01-01", "2019-09-30"), ("2019-01-01", "2019-12-31")
    trac = _statement(
        [(*nine, 6.061788, "2019-11-13", "10-Q"), (*nine, 6.061788, "2020-11-12", "10-Q"),
         (*year, 7.505371, "2020-03-25", "10-K"), (*year, 7.908461, "2021-03-31", "10-K")],
        [(*nine, 1.346328, "2019-11-13", "10-Q"), (*nine, 1.577328, "2020-11-12", "10-Q"),
         (*year, 1.715054, "2020-03-25", "10-K"), (*year, 2.457077, "2021-03-31", "10-K")],
        [(*nine, 4.715460, "2019-11-13", "10-Q"), (*nine, 4.484460, "2020-11-12", "10-Q"),
         (*year, 5.790317, "2020-03-25", "10-K"), (*year, 5.451384, "2021-03-31", "10-K")], "2019-12-31")
    assert trac == pytest.approx((1.846673, 0.879749, 0.966924))                 # the revenue is not 1.443583
    # Mondelez' 10-K of 2012 gives the last quarter of 2011 without the grocery business, but not its cost.
    nine, year, last = ("2011-01-01", "2011-09-30"), ("2011-01-01", "2011-12-31"), ("2011-10-01", "2011-12-31")
    mondelez = _statement(
        [(*last, 14688.0, "2012-02-27", "10-K"), (*last, 9679.0, "2013-02-25", "10-K")],
        [(*nine, 25555.0, "2011-11-04", "10-Q"), (*nine, 25555.0, "2012-11-08", "10-Q"),
         (*year, 35350.0, "2012-02-27", "10-K"), (*year, 22710.0, "2013-02-25", "10-K")],
        [(*last, 4893.0, "2012-02-27", "10-K"), (*last, 3425.0, "2013-02-25", "10-K")], "2011-12-31")
    assert mondelez == (9679.0, None, 3425.0)                                    # not a cost of 9,795
    # DowDuPont's cost of 2017 was corrected once before the split, with the gross profit of the last quarter.
    nine, year, last = ("2017-01-01", "2017-09-30"), ("2017-01-01", "2017-12-31"), ("2017-10-01", "2017-12-31")
    dow = _statement(
        [(*last, 20066.0, "2018-02-15", "10-K"), (*last, 20066.0, "2019-02-11", "10-K")],
        [(*nine, 33130.0, "2017-11-06", "10-Q"), (*nine, 33141.0, "2018-11-02", "10-Q"),
         (*year, 50414.0, "2018-02-15", "10-K"), (*year, 49791.0, "2019-02-11", "10-K"),
         (*year, 9558.0, "2020-02-14", "10-K")],
        [(*last, 2782.0, "2018-02-15", "10-K"), (*last, 3416.0, "2019-02-11", "10-K")], "2017-12-31")
    assert dow == (20066.0, 16650.0, 3416.0)


def test_a_reported_line_on_another_basis_takes_nothing_away():
    # TransMontaigne's cost leaves out its operating costs, so its gross profit is never revenue less cost.
    nine, third = ("2020-01-01", "2020-09-30"), ("2020-07-01", "2020-09-30")
    year, last = ("2020-01-01", "2020-12-31"), ("2020-10-01", "2020-12-31")
    tlp = _statement(
        [(*third, 134.334, "2022-03-31", "10-K"), (*last, 113.196, "2022-03-31", "10-K")],
        [(*third, 54.475, "2022-03-31", "10-K"), (*last, 35.215, "2022-03-31", "10-K")],
        [(*third, 44.187, "2021-11-12", "10-Q"), (*nine, 129.094, "2020-11-06", "10-Q"),
         (*nine, 129.094, "2021-11-12", "10-Q"), (*year, 174.482, "2021-03-05", "10-K"),
         (*year, 197.944, "2022-03-31", "10-K")], "2020-12-31")
    assert tlp == pytest.approx((113.196, 35.215, 45.388))                       # not a gross profit of 77.981
    # Kopin's gross profit is less than revenue less cost too, but a cost above the revenue is from before the sale.
    year, last, first = ("2010-12-26", "2011-12-31"), ("2011-09-25", "2011-12-31"), ("2012-01-01", "2012-03-31")
    kopin = _statement(
        [(*last, 17.798, "2013-03-18", "10-K"), (*first, 10.866, "2013-05-09", "10-Q")],
        [("2010-12-26", "2011-09-24", 60.107, "2011-11-03", "10-Q"), (*year, 82.110, "2012-03-15", "10-K"),
         (*year, 34.659, "2013-03-18", "10-K"), (*first, 7.149, "2013-05-09", "10-Q")],
        [(*last, 7.714, "2013-03-18", "10-K"), (*first, 3.253, "2013-03-18", "10-K")], "2011-12-31")
    assert kopin == (17.798, None, 7.714)                                        # not a cost of 22.003
    # Honeywell's 10-K of 2025 gives the last quarter without Solstice, and a cost of the year without it too.
    nine, year, last = ("2025-01-01", "2025-09-30"), ("2025-01-01", "2025-12-31"), ("2025-10-01", "2025-12-31")
    hon = _statement(
        [(*last, 9758.0, "2026-02-17", "10-K")],
        [(*nine, 19227.0, "2025-10-23", "10-Q"), (*nine, 8928.0, "2026-10-22", "10-Q"),
         (*year, 23613.0, "2026-02-17", "10-K")],
        [(*last, 3470.0, "2026-02-17", "10-K")], "2025-12-31")
    assert hon == (9758.0, None, 3470.0)                                         # not a cost of 4,386
    # Star Equity's gross profit of the last quarter of 2017 is from before it sold a business, the other two are not.
    nine, year, last = ("2017-01-01", "2017-09-30"), ("2017-01-01", "2017-12-31"), ("2017-10-01", "2017-12-31")
    star = _statement(
        [(*nine, 335.104, "2017-11-02", "10-Q"), (*nine, 44.371, "2018-11-01", "10-Q"),
         (*nine, 33.230, "2019-08-14", "10-Q"), (*year, 59.615, "2019-03-08", "10-K")],
        [(*nine, 197.101, "2017-11-02", "10-Q"), (*nine, 12.492, "2018-11-01", "10-Q"),
         (*year, 269.985, "2018-03-01", "10-K"), (*year, 17.555, "2019-03-08", "10-K")],
        [(*last, 48.733, "2018-03-01", "10-K")], "2017-12-31")
    assert star[0] == pytest.approx(15.244)                                      # neither nothing nor 26.385


def test_a_quarter_repeated_after_the_restatement_is_on_the_later_basis_too():
    # Laureate's 8-K of November 2018 restates 2016 with its last quarter's revenue; the 10-K repeats the year's cost.
    nine, year, last = ("2016-01-01", "2016-09-30"), ("2016-01-01", "2016-12-31"), ("2016-10-01", "2016-12-31")
    body = {"facts": {"us-gaap": {
        "Revenues": _tag((*last, 1175.893, "2018-03-20", "10-K"), (*last, 894.416, "2018-11-13", "8-K")),
        "CostOfGoodsAndServicesSold": _tag(
            (*nine, 2697.820, "2017-11-08", "10-Q"), (*year, 3615.338, "2018-03-20", "10-K"),
            (*year, 2788.691, "2018-11-13", "8-K"), (*year, 2788.691, "2019-02-28", "10-K"))}}}
    laureate, = (r for r in se.extract_quarterly(body) if r["period"] == "2016-12-31")
    assert laureate["revenue"] == pytest.approx(894.416)
    assert laureate["cost_of_revenue"] == pytest.approx(917.518)
    assert laureate["gross_profit"] is None                                      # not 894.4 - 917.5 = -23.1


def _less_cost(revenue, cost, end: str) -> float | None:
    """The gross profit of the quarter that ends on ``end``, where the filer reports none."""
    body = {"facts": {"us-gaap": {"Revenues": _tag(*revenue), "CostOfGoodsAndServicesSold": _tag(*cost)}}}
    return next(r for r in se.extract_quarterly(body) if r["period"] == end)["gross_profit"]


def test_a_quarter_that_never_changed_keeps_its_gross_profit():
    # General Motors restated the cost of 2017 a year later and repeats the revenue.
    nine, year, last = ("2017-01-01", "2017-09-30"), ("2017-01-01", "2017-12-31"), ("2017-10-01", "2017-12-31")
    assert _less_cost(
        [(*last, 37715.0, "2018-02-06", "10-K"), (*last, 37715.0, "2019-02-06", "10-K")],
        [(*nine, 85161.0, "2017-10-24", "10-Q"), (*year, 114869.0, "2018-02-06", "10-K"),
         (*year, 116229.0, "2019-02-06", "10-K")], "2017-12-31") == pytest.approx(8007.0)
    # Verizon filed the last quarter's revenue of 2009 by itself in 2011 only; the year less nine months gave the same.
    nine, year, last = ("2009-01-01", "2009-09-30"), ("2009-01-01", "2009-12-31"), ("2009-10-01", "2009-12-31")
    assert _less_cost(
        [(*nine, 80717.0, "2009-10-29", "10-Q"), (*year, 107808.0, "2010-02-26", "10-K"),
         (*last, 27091.0, "2011-02-28", "10-K")],
        [(*nine, 31785.0, "2009-10-29", "10-Q"), (*nine, 31785.0, "2010-10-28", "10-Q"),
         (*year, 44299.0, "2010-02-26", "10-K"), (*year, 44579.0, "2011-02-28", "10-K")],
        "2009-12-31") == pytest.approx(14577.0)


def test_a_line_that_cannot_stay_gives_way_to_another_tag_that_fits():
    # Kratos' 10-K of 2018 gives the last quarter of 2017 without the business it sold; that cost has a tag of its own.
    nine, year, last = ("2016-12-26", "2017-10-01"), ("2016-12-26", "2017-12-31"), ("2017-10-02", "2017-12-31")
    body = {"facts": {"us-gaap": {
        REVENUE: _tag((*last, 166.3, "2019-02-28", "10-K")),
        "CostOfRevenue": _tag((*nine, 409.1, "2017-11-02", "10-Q"), (*year, 554.6, "2018-02-28", "10-K"),
                              (*year, 445.7, "2018-06-13", "8-K")),
        "CostOfGoodsAndServicesSold": _tag((*nine, 326.2, "2018-11-06", "10-Q"), (*year, 445.7, "2019-02-28", "10-K")),
        "GrossProfit": _tag((*last, 56.7, "2018-02-28", "10-K"), (*last, 46.8, "2019-02-28", "10-K"))}}}
    kratos, = (r for r in se.extract_quarterly(body) if r["period"] == "2017-12-31")
    assert kratos["cost_of_revenue"] == pytest.approx(119.5)                     # neither 145.5 nor nothing
    # Cuentas merged after 2011: the next 10-K gives the other company's year, and no cost under the old tag.
    nine, year = ("2011-01-01", "2011-09-30"), ("2011-01-01", "2011-12-31")
    cuentas = _statement(
        [(*nine, 0.0, "2011-11-23", "10-Q/A"), (*year, 9800.0, "2012-04-16", "10-K"),
         (*year, 3657752.0, "2013-04-02", "10-K")],
        [(*nine, 0.0, "2011-11-23", "10-Q/A"), (*year, 5583.0, "2012-04-16", "10-K")],
        [(*nine, 0.0, "2011-11-23", "10-Q/A"), (*year, 4217.0, "2012-04-16", "10-K"),
         (*year, 722166.0, "2013-04-02", "10-K")], "2011-12-31")
    assert cuentas == (9800.0, 5583.0, 4217.0)
