"""``sec/companyfacts`` and ``fundamental_fact`` (build plan PR 12): every fact with its accession, filed date and
period type, total debt from the filer's debt lines, the re-read on the filing day (#43 C14), and the 120-day check."""
from __future__ import annotations

import os
from datetime import date
from types import SimpleNamespace

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import companyfacts, facts, fx_rates, sec_index, tables

from . import fund_fixture as fx
from .sec_answers import MISSING_HEADERS, MISSING_OBJECT, REFUSED_HEADERS, REFUSED_PAGE


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    return http_mock


def _by_key(rows):
    return {(r["field"], r["period_type"], r["period_end"]): r for r in rows}


# ── The rows of one company ───────────────────────────────────────────────────────────────────────────────────

def test_every_fact_has_an_accession_a_filed_date_a_form_and_a_period_type():
    rows, company, counts = facts.fact_rows(fx.msft_facts(), "789019")
    assert rows and counts == {}
    assert all(r["accn"] and r["filed"] and r["form"] in ("10-K", "10-Q") for r in rows)
    assert all(r["period_type"] in ("annual", "quarterly") for r in rows)
    assert {r["period_type"] for r in rows} == {"annual", "quarterly"}
    revenue = _by_key(rows)[("revenue", "annual", date(2025, 6, 30))]
    assert (revenue["accn"], revenue["filed"], revenue["form"], revenue["fiscal_year"], revenue["period_start"]) == (
        fx.K25, date(2025, 7, 30), "10-K", 2025, date(2024, 7, 1))
    assert company == {"cik": "789019", "entity_name": "MICROSOFT CORPORATION", "is_us": True,
                       "non_usd_units": None, "us_gaap": True}


def test_total_debt_sums_long_term_debt_its_current_portion_and_short_term_borrowings():
    rows = _by_key(facts.fact_rows(fx.msft_facts(), "789019")[0])
    annual = rows[("total_debt", "annual", date(2025, 6, 30))]
    assert annual["value"] == 40_000 + 3_000 + 500 and annual["derived"] and annual["accn"] == fx.K25
    quarter = rows[("total_debt", "quarterly", date(2025, 9, 30))]
    assert quarter["value"] == 39_000 + 2_500 + 400
    assert (quarter["accn"], quarter["filed"], quarter["form"]) == (fx.Q26, date(2025, 10, 29), "10-Q")


def _balance_sheet(**tags):
    """One FY2025 10-K whose balance sheet carries ``tags`` (USD), and a revenue line so the year is a record."""
    accn, filed, end = "0000000001-26-000001", "2026-02-01", "2025-12-31"
    gaap = {"Revenues": {"units": {"USD": [fx._fact(1_000, end, accn, filed, "10-K", "FY", 2025, "2025-01-01")]}}}
    for tag, val in tags.items():
        gaap[tag] = {"units": {"USD": [fx._fact(val, end, accn, filed, "10-K", "FY", 2025)]}}
    return {"cik": 1, "entityName": "X", "facts": {"us-gaap": gaap}}


_DEBT_LINE_CASES = [
    # The balance sheets of the real-data check of 2026-10-28 (PR 249), values in USD millions or thousands.
    ({"LongTermDebtNoncurrent": 78_328, "LongTermDebtCurrent": 12_350, "CommercialPaper": 7_979}, 98_657),  # AAPL
    ({"LongTermNotesPayable": 122_342, "DebtCurrent": 7_199}, 129_541),                                       # ORCL
    ({"LongTermDebtAndCapitalLeaseObligations": 2_164_587, "LongTermDebtCurrent": 3_358,
      "LineOfCredit": 960_000}, 2_167_945),                                    # HEI: the revolver is inside the total
    ({"LongTermDebtNoncurrent": 7_469, "LongTermDebtCurrent": 999, "DebtCurrent": 999}, 8_468),            # NVDA
    ({"LongTermDebt": 400_000, "LongTermDebtCurrent": 50_000, "ShortTermBorrowings": 64_776}, 464_776),  # one line
    ({"LongTermDebtNoncurrent": 100, "ShortTermBorrowings": 30, "CommercialPaper": 20}, 130),   # paper inside STB
    ({"LongTermDebtNoncurrent": 100, "DebtCurrent": 45, "LongTermDebtCurrent": 10, "ShortTermBorrowings": 30}, 145),
    ({"LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities": 460_523,
      "ShortTermBorrowings": 72_430}, 532_953),                                                                   # JPM
    ({"ShortTermBorrowings": 64_776}, None),           # JPM before: a current line alone is not the whole, so unknown
    ({"NotesPayableCurrent": 7_625, "LongTermDebtCurrent": 500}, None),     # ORCL's 10-Q: no long-term line tagged
    # #264: convertible notes due within the year are the current line when no other current line is tagged.
    ({"LongTermDebtNoncurrent": 100, "ConvertibleDebtCurrent": 40}, 140),
    ({"LongTermDebtNoncurrent": 100, "ConvertibleDebtCurrent": 40, "ShortTermBorrowings": 30}, 170),
    ({"LongTermDebtNoncurrent": 100, "LongTermDebtCurrent": 10, "ConvertibleDebtCurrent": 40}, 110),  # held in it
    ({"LongTermDebtNoncurrent": 100, "DebtCurrent": 45, "ConvertibleDebtCurrent": 40}, 145),          # held in it
    ({"LongTermDebt": 0, "ConvertibleDebtCurrent": 1_413_000_000}, 1_413_000_000),   # NVDA FY2016 as restated
    ({"LongTermDebt": 1_413_000_000, "ConvertibleDebtCurrent": 1_413_000_000}, 1_413_000_000),  # as first filed
    ({"ConvertibleDebtCurrent": 40}, None),                                  # still no long-term line: unknown
]


@pytest.mark.parametrize("tags, total", _DEBT_LINE_CASES)
def test_total_debt_reads_the_debt_lines_the_filer_uses(tags, total):
    rows = _by_key(facts.fact_rows(_balance_sheet(**tags), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total


# #737. One case per tag the fallback ladders add: the filer tags no line of #239 on that balance sheet, so the
# total is NULL today. The company named beside each row is one real filer that tags it (stored companyfacts,
# measured 13 Nov 2026); the figures are the shape of the balance sheet, not that filer's own numbers.
@pytest.mark.parametrize("tags, total", [
    # Whole lines (the current portion is inside them), so no current line is added beside them.
    ({"DebtAndCapitalLeaseObligations": 900, "LoansPayableCurrent": 50}, 900),
    ({"ConvertibleDebt": 300}, 300),
    ({"ConvertibleNotesPayable": 250}, 250),
    ({"SeniorNotes": 500}, 500),
    ({"SecuredDebt": 420}, 420),
    ({"NotesPayable": 180}, 180),
    ({"LineOfCredit": 75}, 75),
    ({"OtherLongTermDebt": 60}, 60),
    # Noncurrent lines, each with the current line the ladder adds to it.
    ({"ConvertibleDebtNoncurrent": 200, "LinesOfCreditCurrent": 25}, 225),
    ({"SeniorLongTermNotes": 700, "SeniorNotesCurrent": 40}, 740),
    ({"LongTermLoansPayable": 310, "LoansPayableCurrent": 90}, 400),
    ({"SecuredLongTermDebt": 150, "NotesPayableCurrent": 10}, 160),
    ({"LongTermLoansFromBank": 220, "ShortTermBankLoansAndNotesPayable": 30}, 250),
    ({"LongTermLineOfCredit": 480}, 480),
    ({"OtherLongTermDebtNoncurrent": 95, "LinesOfCreditCurrent": 5}, 100),
    # The current and short-term lines the ladders add never make a total on their own: the rule that a current
    # line alone is not the whole is unchanged (#239, JPM's short-term borrowings against its 461 bn long line).
    ({"LinesOfCreditCurrent": 19}, None),
    ({"LoansPayableCurrent": 10}, None),
    ({"SeniorNotesCurrent": 6}, None),
    ({"ShortTermBankLoansAndNotesPayable": 6}, None),
    ({"NotesPayableCurrent": 7_625}, None),
    # A whole line wins over a noncurrent one of the same borrowing: the two are never summed.
    ({"ConvertibleDebt": 300, "ConvertibleDebtNoncurrent": 280}, 300),
    ({"SeniorNotes": 500, "SeniorLongTermNotes": 460, "SeniorNotesCurrent": 40}, 500),
    # One current line only, the largest of the ladder; two of them are never summed.
    ({"LongTermLoansPayable": 100, "LinesOfCreditCurrent": 20, "LoansPayableCurrent": 30}, 130),
    # DebtCurrent holds the short-term borrowings too, so nothing is added beside it (#239).
    ({"SeniorLongTermNotes": 700, "DebtCurrent": 55, "SeniorNotesCurrent": 40,
      "ShortTermBankLoansAndNotesPayable": 30}, 755),
])
def test_total_debt_falls_back_to_the_balances_a_filer_tags_instead(tags, total):
    rows = _by_key(facts.fact_rows(_balance_sheet(**tags), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total


# #737, the real-data check of 13 Nov 2026 (claude-coordinator
# ``notes/revenuechaser/notes/2026-11-13_0930_737-debt-tags-before-after.md``): the two defects it found in a
# first-of ladder, each with the company it was found on.
@pytest.mark.parametrize("tags, total, why", [
    # BABA, 31 Mar 2026: three different borrowings in one ladder. First-of served 8,098 of about 32,000; the
    # largest is 17,032. The sum is NOT claimed here — which of these tags overlap is not readable from the facts.
    ({"SeniorLongTermNotes": 17_032, "ConvertibleDebtNoncurrent": 8_098, "LongTermLoansFromBank": 6_879},
     17_032, "the largest line of a ladder, not the first"),
    # MHO, 31 Dec 2025: first-of served total_debt = 0 off a LineOfCredit of 0, which reads as debt-free.
    ({"LineOfCredit": 0, "OtherLongTermDebt": 52}, 52, "a zero fallback line says nothing and is skipped"),
    ({"LineOfCredit": 0}, None, "and leaves the total unknown rather than zero"),
    # TOL, 31 Dec 2025: the revolver was skipped for a smaller whole line earlier in the ladder.
    ({"NotesPayable": 1_742, "LineOfCredit": 2_326}, 2_326, "the larger whole line wins"),
    # OCC, 31 Oct 2025: the larger of two current lines. Written as None while a zero line was dropped outright;
    # since ab25e2d the zero LongTermLoansPayable keeps its slot beside them, which is what gives OCC a total
    # again (#830, the five real debts). 6 and not 3 + 6: two lines of one ladder are never summed.
    ({"LongTermLoansPayable": 0, "LoansPayableCurrent": 3, "NotesPayableCurrent": 6}, 6,
     "the larger current line, beside a zero noncurrent line that keeps its slot"),
])
def test_the_fallback_ladder_takes_the_largest_positive_line(tags, total, why):
    rows = _by_key(facts.fact_rows(_balance_sheet(**tags), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total, why


# #737, the second real-data check of 13 Nov 2026 (#830): dropping a zero line outright took five real totals
# back to NULL. A zero long-term line is the filer's own statement that nothing is due beyond the year WHEN a
# positive current line stands beside it; on its own it is just a tag carried at zero.
@pytest.mark.parametrize("tags, total, why", [
    # OKTA, 31 Jan 2026: nothing due beyond the year, the convertible notes are the whole debt.
    ({"ConvertibleDebtNoncurrent": 0, "ConvertibleNotesPayableCurrent": 350_000}, 350_000,
     "a zero noncurrent line beside a positive current line keeps the slot"),
    # QTWO, 31 Dec 2025: the same shape.
    ({"ConvertibleDebtNoncurrent": 0, "ConvertibleNotesPayableCurrent": 303_400}, 303_400, "QTWO"),
    # ASAN, 31 Jan 2026: the current line is the standard tag, the zero is in a fallback ladder.
    ({"SecuredLongTermDebt": 0, "LongTermDebtCurrent": 40_800}, 40_800, "ASAN"),
    # MHO, 31 Dec 2025: a positive line in the same ladder still wins over the zero, as before.
    ({"LineOfCredit": 0, "OtherLongTermDebt": 52}, 52, "a positive line of the ladder still beats the zero"),
    # Nothing positive anywhere: a balance sheet of zeros says nothing, so the total stays unknown.
    ({"LineOfCredit": 0}, None, "a zero alone leaves the total unknown"),
    ({"ConvertibleDebtNoncurrent": 0, "LinesOfCreditCurrent": 0}, None, "two zeros are still no reading"),
    # No long-term or whole line at all, not even a zero one: a current line alone is still not the whole.
    ({"LinesOfCreditCurrent": 25}, None, "the rule of #239 is unchanged"),
    # #737 item 3: the three spellings TR, CUE and DUOT tag are current lines of the fallback now.
    ({"SecuredLongTermDebt": 0, "LoansPayableToBankCurrent": 1_000}, 1_000, "LoansPayableToBankCurrent"),
    ({"SecuredLongTermDebt": 0, "OtherLoansPayableCurrent": 700}, 700, "OtherLoansPayableCurrent"),
    ({"SecuredLongTermDebt": 0, "OtherNotesPayableCurrent": 5}, 5, "OtherNotesPayableCurrent"),
])
def test_a_zero_fallback_line_counts_only_beside_a_positive_current_line(tags, total, why):
    rows = _by_key(facts.fact_rows(_balance_sheet(**tags), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total, why


def test_a_zero_debt_line_of_the_first_pass_still_counts():
    """The zero skip belongs to the fallback only: NVIDIA's restated ``LongTermDebt`` of 0 beside its convertible
    notes is a filer's own statement and keeps the #264 behaviour."""
    rows = _by_key(facts.fact_rows(_balance_sheet(LongTermDebt=0, ConvertibleDebtCurrent=1_413), "1")[0])
    assert rows[("total_debt", "annual", date(2025, 12, 31))]["value"] == 1_413


# #737: the fallback must never move a total that exists today. Every balance sheet of the #239 table above, with
# every fallback tag added on top, keeps exactly the value it has without them.
@pytest.mark.parametrize("tags, total", [c for c in _DEBT_LINE_CASES if c[1] is not None])
def test_a_company_that_has_a_total_keeps_it_when_the_fallback_tags_are_there_too(tags, total):
    extra = {tag: 7.0 for f in facts.FALLBACK_DEBT_LINES for tag in sec_edgar.CONCEPTS[f][0]}
    rows = _by_key(facts.fact_rows(_balance_sheet(**{**extra, **tags}), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert row["value"] == total


# #2658: a debt line of the same sheet more than 10 % above the sum shows that the sum is a part. In USD millions.
@pytest.mark.parametrize("tags, total, why", [
    ({"SecuredLongTermDebt": 11_625, "DebtLongtermAndShorttermCombinedAmount": 444_816}, 444_816, "GS"),
    ({"LongTermDebt": 855, "DebtLongtermAndShorttermCombinedAmount": 4_817}, 4_817, "ASB: the first pass too"),
    ({"LongTermDebt": 0, "DebtLongtermAndShorttermCombinedAmount": 15}, 15, "a filed zero is contradicted as well"),
    ({"SecuredDebt": 5_503, "DebtCurrent": 15_102}, None, "DE: neither line is the whole"),
    ({"SecuredDebt": 75, "UnsecuredDebt": 1_614}, None, "AAT"),
    ({"NotesPayable": 3, "NotesAndLoansPayable": 221}, None, "OPAD"),
    ({"LongTermDebt": 0, "DebtCurrent": 1_712}, None, "SPOT"),
    # #2733: the filer's own current portion of 0 says that nothing of DebtCurrent is inside LongTermDebt.
    ({"LongTermDebt": 3_458, "DebtCurrent": 3_988, "LongTermDebtCurrent": 0}, 7_446, "CTVA 30 Sep 2026: the sum"),
    ({"LongTermDebt": 3_458, "DebtCurrent": 3_988}, None, "no current portion filed proves nothing"),
    ({"LongTermDebt": 3_458, "DebtCurrent": 3_988, "LongTermDebtCurrent": 100}, None, "a portion may be in both"),
    ({"LongTermDebt": 0, "DebtCurrent": 1_712, "LongTermDebtCurrent": 0}, None, "a long-term line of 0 stays as it was"),
    ({"LongTermDebt": 3_458, "DebtCurrent": 3_988, "LongTermDebtCurrent": 0, "UnsecuredDebt": 9_000}, None,
     "a line above the sum as well"),
    ({"SecuredDebt": 75, "UnsecuredDebt": 1_614, "DebtLongtermAndShorttermCombinedAmount": 1_689}, 1_689,
     "the combined amount wins over the others"),
    ({"SecuredDebt": 75, "DebtLongtermAndShorttermCombinedAmount": 1_689, "NotesAndLoansPayable": 5_000}, None,
     "unless another line contradicts it too"),
    # Nothing is contradicted: a line within 10 % (the notes' discount), a smaller one, one of another meaning.
    ({"LongTermDebt": 1_000, "DebtLongtermAndShorttermCombinedAmount": 1_099}, 1_000, "within 10 %"),
    ({"LongTermDebt": 1_000, "UnsecuredDebt": 400, "DebtCurrent": 90}, 1_000, "smaller lines"),
    ({"LongTermDebt": 1_000, "DebtInstrumentCarryingAmount": 9_000}, 1_000, "one instrument proves nothing"),
    # A combined amount alone makes no total: only a total that is there is replaced.
    ({"DebtLongtermAndShorttermCombinedAmount": 500}, None, "no line to contradict"),
])
def test_a_total_its_own_sheet_contradicts_is_replaced_or_unknown_2658(tags, total, why):
    rows = _by_key(facts.fact_rows(_balance_sheet(**tags), "1")[0])
    row = rows.get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total, why


@pytest.mark.parametrize("first, restated, total, why", [
    ({"LongTermDebt": 1_000, "DebtLongtermAndShorttermCombinedAmount": 1_000}, {"LongTermDebt": 600}, 600,
     "restated since: the old report's amount agreed with its own total"),
    ({"LongTermDebt": 1_000, "NotesAndLoansPayable": 1_050}, {"LongTermDebt": 600}, 600, "the same for a proof line"),
    ({"LongTermDebtNoncurrent": 500, "CommercialPaper": 500, "DebtLongtermAndShorttermCombinedAmount": 1_000},
     {"LongTermDebtNoncurrent": 300, "CommercialPaper": 300}, 600, "a line read by its tag alone has a first value too"),
    ({"LongTermDebt": 100, "DebtLongtermAndShorttermCombinedAmount": 1_000}, {"LongTermDebt": 90}, 1_000,
     "a part in the old report as well"),
    ({"LongTermDebt": 100, "UnsecuredDebt": 1_000}, {"LongTermDebt": 90}, None, "the same for a proof line"),
    ({"LongTermDebt": 100}, {"LongTermDebt": 100, "DebtLongtermAndShorttermCombinedAmount": 1_000}, 1_000,
     "the newer report has the larger line"),
    ({"LongTermDebt": 1_000}, {"LongTermDebt": 600, "DebtLongtermAndShorttermCombinedAmount": 1_000}, 1_000,
     "one report with both: its own line contradicts its own total"),
])
def test_a_line_of_an_older_report_does_not_contradict_a_debt_restated_since_2658(first, restated, total, why):
    sheet = _balance_sheet(**first)
    for tag, value in restated.items():
        sheet["facts"]["us-gaap"].setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(
            fx._fact(value, "2025-12-31", "0000000001-27-000001", "2027-02-01", "10-K", "FY", 2026))
    row = _by_key(facts.fact_rows(sheet, "1")[0]).get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total, why


@pytest.mark.parametrize("combined, total", [(-10, None), (0, None), (50, 50)])
def test_a_debt_filed_below_zero_is_unknown_unless_a_positive_amount_replaces_it_2758(combined, total):
    sheet = _balance_sheet(LongTermDebt=-100, DebtLongtermAndShorttermCombinedAmount=combined)
    row = _by_key(facts.fact_rows(sheet, "1")[0]).get(("total_debt", "annual", date(2025, 12, 31)))
    assert (row and row["value"]) == total


def test_the_fallback_tags_are_balances_and_never_a_schedule_or_a_contra_item():
    """The mapping edgartools files under its debt lines is not taken as it stands: its most frequent hits are a
    lease schedule's imputed interest and a repayment schedule, which would be added to 101 and 36 companies'
    debt (measurement of 12 Nov 2026). No tag of that shape is read."""
    tags = {tag for f in facts.FALLBACK_DEBT_LINES for tag in sec_edgar.CONCEPTS[f][0]}
    refused = {"FinanceLeaseLiabilityUndiscountedExcessAmount", "DebtInstrumentCarryingAmount",
               "LineOfCreditFacilityFairValueOfAmountOutstanding", "UnamortizedDebtIssuanceExpense",
               "HedgedLiabilityFairValueHedgeCumulativeIncreaseDecrease"}
    assert not tags & refused
    assert not [t for t in tags if t.startswith(("LongTermDebtMaturities", "DebtInstrumentUnamortizedDiscount",
                                                 "DeferredFinanceCosts"))]
    # A lease liability on its own is not a borrowing; only the combined debt-and-capital-lease line is read, as
    # ``lt_debt_and_lease_noncurrent`` already is in the first pass (#239).
    assert not [t for t in tags if t.startswith(("FinanceLeaseLiability", "OperatingLeaseLiability",
                                                 "CapitalLeaseObligations"))]


def test_commercial_paper_filed_later_still_gives_a_whole_annual_row():
    # A later filing (a 10-K/A) restated the paper line only; the total takes its provenance and stays annual.
    sheet = _balance_sheet(LongTermDebtNoncurrent=78_328, LongTermDebtCurrent=12_350)
    sheet["facts"]["us-gaap"]["CommercialPaper"] = {"units": {"USD": [
        fx._fact(7_979, "2025-12-31", "0000000001-26-000009", "2026-03-01", "10-K/A", "FY", 2025)]}}
    row = _by_key(facts.fact_rows(sheet, "1")[0])[("total_debt", "annual", date(2025, 12, 31))]
    assert (row["value"], row["period_type"], row["fiscal_year"], row["unit"]) == (98_657, "annual", 2025, "USD")
    assert (row["accn"], row["filed"], row["form"], row["derived"]) == (
        "0000000001-26-000009", date(2026, 3, 1), "10-K/A", True)


def test_total_debt_never_adds_lines_of_two_balance_sheet_dates():
    # A filer that moved its year end: two FY balance sheets in calendar 2025 (the Opus review's M1 probe).
    def fact(val, end, accn, filed, form="10-K", start=None):
        return {"units": {"USD": [fx._fact(val, end, accn, filed, form, "FY", 2025, start)]}}
    sheet = {"cik": 1, "entityName": "X", "facts": {"us-gaap": {
        "Revenues": fact(5_000, "2025-12-31", "a-2", "2026-02-01", "10-KT", "2025-07-01"),
        "LongTermDebtNoncurrent": fact(1_000, "2025-06-30", "a-1", "2025-08-01"),
        "DebtCurrent": fact(300, "2025-12-31", "a-2", "2026-02-01", "10-KT"),
        "Assets": fact(9_000, "2025-12-31", "a-2", "2026-02-01", "10-KT")}}}
    rows = facts.fact_rows(sheet, "1")[0]
    debt = [r for r in rows if r["field"] == "total_debt" and r["period_type"] == "annual"]
    assert [(r["period_end"], r["value"]) for r in debt if r["period_end"].year == 2025] == []   # unknown, not 1,300
    ends = {r["field"]: r["period_end"] for r in rows if r["period_type"] == "annual" and r["fiscal_year"] == 2025}
    assert ends["lt_debt"] != ends["total_assets"]                       # the fixture holds the two balance dates


def test_values_the_extraction_keeps_no_provenance_for_get_it_here():
    rows = _by_key(facts.fact_rows(fx.msft_facts(), "789019")[0])
    gross = rows[("gross_profit", "annual", date(2025, 6, 30))]
    assert gross["value"] == 281_000 - 87_000 and gross["derived"] and gross["accn"] == fx.K25
    sti = rows[("short_term_investments", "quarterly", date(2025, 9, 30))]
    assert sti["value"] == 60_000 and sti["accn"] == fx.Q26 and sti["filed"] == date(2025, 10, 29)


def test_eps_is_read_per_period():
    rows = _by_key(facts.fact_rows(fx.msft_facts(), "789019")[0])
    assert rows[("eps_diluted", "annual", date(2025, 6, 30))]["value"] == 13.64
    assert rows[("eps_diluted", "quarterly", date(2025, 9, 30))]["unit"] == "USD/shares"


def test_a_fact_filed_before_its_period_starts_is_not_read_2158():
    accn = "0000000001-16-000001"
    later = "0000000001-18-000001"
    # Revenue gives both years a record (amortization alone adds none); the FY2018 amortization is the 2016 10-K's
    # schedule, filed before the year starts, and no later filing restates it.
    filer = {"cik": 7, "entityName": "X", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [
            fx._fact(1_000_000, "2016-09-30", accn, "2016-11-20", "10-K", "FY", 2016, "2015-10-01"),
            fx._fact(1_200_000, "2018-09-30", later, "2018-11-20", "10-K", "FY", 2018, "2017-10-01")]}},
        "AmortizationOfIntangibleAssets": {"units": {"USD": [
            fx._fact(74_000, "2016-09-30", accn, "2016-11-20", "10-K", "FY", 2016, "2015-10-01"),
            fx._fact(0, "2018-09-30", accn, "2016-11-20", "10-K", "FY", 2018, "2017-10-01")]}}}}}
    rows, _, counts = facts.fact_rows(filer, "7")
    amort = [(r["period_end"], r["value"]) for r in rows if r["field"] == "amortization_intangibles"]
    assert amort == [(date(2016, 9, 30), 74_000)]
    assert counts["filed_before_period"] == 1
    # A balance filed a few days before its day is no schedule: a balance sheet line stays.
    filer["facts"]["us-gaap"]["Assets"] = {"units": {"USD": [
        fx._fact(5_000, "2018-09-30", accn, "2018-09-23", "10-K", "FY", 2018)]}}
    rows, _, _ = facts.fact_rows(filer, "7")
    assert [r["value"] for r in rows if r["field"] == "total_assets"] == [5_000]


def test_a_table_of_what_falls_due_is_no_debt_3011():
    """PennyMac Mortgage, figures in millions: the 10-K for 2023 tags what falls due in 2026 as ``LongTermDebt`` of that
    day. The day's own report has no such line, and its notes are the debt."""
    def balance(val, end, accn, filed, form="10-K", fp="FY", fy=2023):
        return {"units": {"USD": [fx._fact(val * 1_000_000, end, accn, filed, form, fp, fy)]}}
    own = ("2026-09-30", "0001464423-26-000040", "2026-11-03", "10-Q", "Q3", 2026)
    filer = {"cik": 1464423, "entityName": "PMT", "facts": {"us-gaap": {
        "LongTermDebt": balance(1_690.0, "2026-09-30", "0001464423-24-000090", "2024-10-30", "10-Q", "Q3", 2024),
        "NotesPayable": balance(2_503.5, *own), "Assets": balance(20_000, *own)}}}
    rows, _, counts = facts.fact_rows(filer, "1464423")
    debt = [(r["value"] / 1e6, r["filed"]) for r in rows if r["field"] == "total_debt"]
    assert debt == [(2_503.5, date(2026, 11, 3))]
    assert counts["filed_before_period"] == 1


def test_an_ifrs_filer_has_no_rows_and_says_so():
    rows, company, _ = facts.fact_rows(fx.tm_facts(), "1094517")
    assert rows == [] and company["us_gaap"] is False and company["is_us"] is False


def test_an_ifrs_20f_filer_is_not_stored_as_us_878():
    _, company, _ = facts.fact_rows(fx.tm_facts(), "1094517")
    assert company["is_us"] is False                      # read from its ifrs-full 20-F facts, not guessed
    _, unknown, _ = facts.fact_rows({"cik": 1, "entityName": "X", "facts": {}}, "1")
    assert unknown["is_us"] is None                       # nothing to read: unknown, not True


def test_a_fallback_provenance_is_the_fact_of_the_same_span():
    # The Opus review's N5: an annual fact, a quarterly fact and an instant fact can end on one day (a fiscal year's
    # last day). The provenance of a value the extraction keeps none for is the fact of its own span; a span the
    # facts do not hold falls back to the newest fact ending that day, as before.
    def f(accn, filed, start=None):
        return fx._fact(1.0, "2025-06-30", accn, filed, "10-K", "FY", 2025, start)
    index = facts._Index({"facts": {"us-gaap": {"X": {"units": {"USD": [
        f("q-1", "2025-07-30", "2025-04-01"), f("i-1", "2025-07-31"), f("k-1", "2025-08-01", "2024-07-01")]}}}}})
    assert index.newest(["X"], "2025-06-30", "2025-04-01") == ("2025-07-30", "q-1")     # the quarter
    assert index.newest(["X"], "2025-06-30") == ("2025-07-31", "i-1")                   # an instant
    assert index.newest(["X"], "2025-06-30", "2025-01-01") == ("2025-08-01", "k-1")     # no such span: the newest


def test_a_converted_fact_keeps_its_usd_value_at_its_span_2434():
    # #2434: ``_in_usd`` keeps the EUR unit and adds a USD copy of the same filing after it. The span's newest filing
    # is the same either way, and its USD value is the copy's, never dropped.
    eur = fx._fact(100.0, "2025-12-31", "a-1", "2026-03-01", "20-F", "FY", 2025, "2025-01-01")
    usd = fx._fact(108.0, "2025-12-31", "a-1", "2026-03-01", "20-F", "FY", 2025, "2025-01-01")
    index = facts._Index({"facts": {"us-gaap": {"X": {"units": {"EUR": [eur], "USD": [usd]}}}}})
    span = ("X", "2025-01-01", "2025-12-31")
    assert index.at_span[span] == ("2026-03-01", "a-1") and index.usd_at_span[span] == 108.0


def test_a_second_usd_fact_of_the_same_filing_leaves_the_first_value():
    # Gemini read of #2504: the #2434 tie lets only the converted copy in; two USD facts of one filing keep the first.
    a = fx._fact(100.0, "2025-12-31", "a-1", "2026-03-01", "10-K", "FY", 2025, "2025-01-01")
    b = fx._fact(999.0, "2025-12-31", "a-1", "2026-03-01", "10-K", "FY", 2025, "2025-01-01")
    index = facts._Index({"facts": {"us-gaap": {"X": {"units": {"USD": [a, b]}}}}})
    assert index.usd_at_span[("X", "2025-01-01", "2025-12-31")] == 100.0


def test_the_filers_year_to_date_is_served_only_where_a_quarter_of_it_is_missing():
    # CRMD's shape (avo 11 Dec 2026): no Q1 2024 revenue fact, so the quarters cannot add up to the 9-month year to
    # date; 2025 has all its quarters, so its year to date is the layer's own sum and no ``ytd`` row is served.
    f = fx._fact
    rev = [f(10.0, "2023-12-31", "k23", "2024-03-01", "10-K", "FY", 2023, "2023-01-01"),
           f(806.0, "2024-06-30", "q224", "2024-08-14", "10-Q", "Q2", 2024, "2024-04-01"),
           f(806.0, "2024-06-30", "q224", "2024-08-14", "10-Q", "Q2", 2024, "2024-01-01"),
           f(11_456.0, "2024-09-30", "q324", "2024-10-30", "10-Q", "Q3", 2024, "2024-07-01"),
           f(12_262.0, "2024-09-30", "q324", "2024-10-30", "10-Q", "Q3", 2024, "2024-01-01"),
           f(14_000.0, "2024-12-31", "k24", "2025-03-01", "10-K", "FY", 2024, "2024-01-01"),
           f(39.0, "2025-03-31", "q125", "2025-05-06", "10-Q", "Q1", 2025, "2025-01-01"),
           f(40.0, "2025-06-30", "q225", "2025-08-07", "10-Q", "Q2", 2025, "2025-04-01"),
           f(79.0, "2025-06-30", "q225", "2025-08-07", "10-Q", "Q2", 2025, "2025-01-01")]
    rows, _, _ = facts.fact_rows({"entityName": "CorMedix-like", "facts": {"us-gaap": {"Revenues": {"units": {
        "USD": rev}}}}}, "1410098")
    ytd = {(r["field"], r["period_end"]): (r["period_start"], r["value"], r["accn"])
           for r in rows if r["period_type"] == facts.YTD}
    assert ytd == {("revenue", date(2024, 6, 30)): (date(2024, 1, 1), 806.0, "q224"),
                   ("revenue", date(2024, 9, 30)): (date(2024, 1, 1), 12_262.0, "q324")}


def test_the_served_table_refuses_a_fact_without_its_accession_or_period_type():
    con = duckdb.connect()
    tables.create(con, "fundamental_fact")

    def insert(period_type="'annual'", accn="'a'", filed="DATE '2025-07-30'", preliminary="false"):
        con.execute(f"INSERT INTO fundamental_fact VALUES ('1', 'revenue', {period_type}, 2025, NULL, "
                    f"DATE '2025-06-30', 1.0, 'USD', {accn}, {filed}, '10-K', false, {preliminary}, "
                    "'sec/companyfacts', NULL, NULL, NULL, NULL, NULL, NULL)")
    for bad in ({"accn": "NULL"}, {"filed": "NULL"}, {"period_type": "'ttm'"}, {"period_type": "NULL"}):
        with pytest.raises(duckdb.ConstraintException):
            insert(**bad)
    insert(accn="NULL", filed="NULL", preliminary="true")                 # a preliminary row has neither
    insert(period_type="'ytd'")                                           # the filer's year to date (#2099)


def test_a_restated_value_replaces_the_one_it_restates():
    # The Opus review's S2: the served table keeps, per company, field, period type and period end, the row of the
    # newest filing (then the larger accession on one day); the older value is the one the filer corrected.
    con = duckdb.connect()
    tables._ensure_staging(con)
    stage = companyfacts.STAGING["facts"]
    for value, accn, filed in ((100.0, "b-1", "2026-04-30"), (105.0, "a-2", "2026-07-30"), (110.0, "a-3", "2026-07-30"),
                               (90.0, "c-0", "2026-02-01")):           # accessions do not sort with the filed day
        con.execute(f"INSERT INTO {stage} (cik, field, period_type, fiscal_year, period_end, value, unit, accn, "
                    f"filed, form, derived, preliminary, source) VALUES ('1', 'revenue', 'quarterly', 2026, "
                    f"DATE '2026-03-31', {value}, 'USD', '{accn}', DATE '{filed}', '10-Q', false, false, "
                    "'sec/companyfacts')")
    tables._facts(con)
    assert con.execute("SELECT value, accn FROM fundamental_fact").fetchall() == [(110.0, "a-3")]


# ── Through the builder ───────────────────────────────────────────────────────────────────────────────────────

def _answers(sec, msft=None):
    fx.sec_routes(sec, {"789019": msft or fx.msft_facts(), "46619": fx.hei_facts(), "1094517": fx.tm_facts()})


def test_the_backfill_reads_every_tier_a_company_once_and_serves_its_facts(sec):
    _answers(sec)
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert len(sec.calls("companyfacts")) == 4                         # MSFT, ORCL (404), HEI, TM; HEI-A shares HEI's
    assert all(r.headers["user-agent"] for r in sec.calls("companyfacts"))
    assert fx.q("SELECT count(*) FROM fundamental_fact WHERE accn IS NULL OR filed IS NULL") == [(0,)]
    assert fx.q("SELECT DISTINCT period_type FROM fundamental_fact ORDER BY 1") == [("annual",), ("quarterly",)]
    assert fx.q("SELECT value FROM fundamental_fact WHERE cik = '789019' AND field = 'total_debt' "
                "AND period_type = 'annual'") == [(43_500.0,)]
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-29")
    assert len(sec.calls("companyfacts")) == 4                         # resumable: nobody is read twice


def test_the_backfill_retypes_the_facts_already_on_disk(sec):
    # A rule change of the extraction (#271's D&A rungs) reaches a company held on disk only through a retype: the
    # backfill types every company's newest raw again, with no SEC request (as sec/filings does).
    import shutil
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28", no_duckdb=True)
    shutil.rmtree(companyfacts.common.parquet_dir(companyfacts.NAME) / "cik=789019")
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-29")
    assert check["result"] in ("changed", "unchanged"), check["note"]
    assert len(sec.calls("companyfacts")) == 4                         # no company asked again
    assert fx.q("SELECT count(*) > 0 FROM fundamental_fact WHERE cik = '789019'") == [(True,)]


def test_without_the_bucket_requests_to_the_sec_are_spaced_at_the_fallback_share(sec, monkeypatch):
    monkeypatch.setattr(companyfacts.common.sec_throttle, "pace", lambda: False)
    _answers(sec)
    slept = []
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28", sleep=slept.append, clock=lambda: 100.0)
    assert len(slept) == len(sec.requests) - 1 and set(slept) == {companyfacts.common.SEC_INTERVAL_S}
    assert 1 / companyfacts.common.SEC_INTERVAL_S <= companyfacts.common.sec_throttle.FALLBACK_RATE


def test_every_sec_request_takes_a_token_of_the_shared_sec_bucket(sec, monkeypatch):
    """Review of #380, finding 2: the fundamentals' SEC requests spend from ``core/sec_throttle``'s box-wide bucket
    like every other SEC caller, so the box stays under the SEC's 10 a second."""
    from revenuechaser.core import sec_throttle
    _answers(sec)
    tokens = []
    monkeypatch.setattr(sec_throttle, "pace", lambda: tokens.append(1) or True)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28", sleep=lambda s: None, clock=lambda: 100.0)
    assert sec.requests and len(tokens) == len(sec.requests)


def test_a_newer_filing_that_restates_an_old_quarter_is_served_with_its_accession(sec):
    msft = fx.msft_facts(with_new_quarter=True)
    msft["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(   # the 2026 10-Q restates the year-ago quarter
        fx._fact(77_500, "2025-09-30", fx.Q27, "2026-10-27", "10-Q", "Q1", 2027, "2025-07-01"))
    _answers(sec, msft=msft)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert fx.q("SELECT value, accn, filed FROM fundamental_fact WHERE cik = '789019' AND field = 'revenue' "
                "AND period_type = 'quarterly' AND period_end = DATE '2025-09-30'") == [
        (77_500.0, fx.Q27, date(2026, 10, 27))]


def test_a_statement_filed_yesterday_is_read_again_today(sec):
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    sec.routes.clear()
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261027", fx.Q27),
                                                         ("72971", "WELLS FARGO", "10-Q", "20261027", "x-1")])})
    before = len(sec.calls("companyfacts"))
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert [str(r.url) for r in sec.calls("companyfacts")[before:]] == [
        "https://data.sec.test/api/xbrl/companyfacts/CIK0000789019.json"]   # only the company that filed
    assert fx.q("SELECT value, accn, filed, form FROM fundamental_fact WHERE cik = '789019' AND field = 'revenue' "
                "AND period_type = 'quarterly' AND period_end = DATE '2026-09-30'") == [
        (80_000.0, fx.Q27, date(2026, 10, 27), "10-Q")]
    days = [str(r.url).rsplit("master.", 1)[1][:8] for r in sec.calls("daily-index")]
    assert days == ["20261021", "20261022", "20261023", "20261026", "20261027", "20261028"]   # weekdays only
    fx.run(companyfacts.NAME, "2026-10-29")
    again = [str(r.url).rsplit("master.", 1)[1][:8] for r in sec.calls("daily-index")][len(days):]
    assert again == ["20261029"]                      # every day of the first window is stored: only the new one


def test_todays_index_not_published_yet_answers_403_and_the_run_still_reads_yesterdays(sec):
    # Seen on the server on 29 Oct 2026 09:07 UTC: master.20261029.idx answered 403 (not 404) while the 27th and
    # 28th answered 200. An index the archive does not hold answers the bucket's 403, and today's and yesterday's
    # may not be out yet; neither may fail the whole run.
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-23")
    sec.routes.clear()
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    sec.add("master.20261027.idx", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)       # yesterday
    sec.add("master.20261028.idx", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)       # today
    fx.sec_routes(sec, {}, {"20261026": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261026", fx.Q27)])})
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert fx.q("SELECT accn FROM fundamental_fact WHERE cik = '789019' AND field = 'revenue' "
                "AND period_type = 'quarterly' AND period_end = DATE '2026-09-30'") == [(fx.Q27,)]
    for day in (date(2026, 10, 27), date(2026, 10, 28)):                   # asked again by the next run
        assert not sec_index.absent_path(day).exists() and not sec_index.raw_path(day).exists()


def test_a_403_that_is_the_sec_refusing_still_fails_the_run(sec):
    # The SEC's own 403 is Akamai's undeclared-tool page, never the bucket's XML error: it fails the run whatever
    # the day's age, where before only a day older than yesterday did.
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    sec.add("master.20261026.idx", REFUSED_PAGE, status=403, headers=REFUSED_HEADERS)
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert check["result"] == "failed" and "HTTP 403" in check["note"], check["note"]


def test_a_day_edgar_keeps_closed_is_marked_absent_and_the_scan_goes_on(sec):
    """12 Oct 2026 is Columbus Day: a federal holiday the NYSE trades through, so EDGAR has no index for it and the
    archive answers 403. Before this, only a 404 marked a day absent, so such a day failed every run and could
    never be marked (measured against sec.gov on 2026-10-30: 403 for 20261012, 200 for 20261009 and 20261013)."""
    day, as_of = date(2026, 10, 12), date(2026, 10, 28)
    sec.add("master.20261012.idx", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    assert sec_index.fetch_day(ctx, day, as_of) is None
    assert sec_index.absent_path(day).exists()
    before = len(sec.calls("master.20261012.idx"))
    assert sec_index.fetch_day(ctx, day, as_of) is None
    assert len(sec.calls("master.20261012.idx")) == before          # not asked again


def test_a_stretch_of_open_weekdays_with_no_index_stops_the_scan(sec):
    """The bucket's ``AccessDenied`` is also what a wrong base URL, an EDGAR path change or a bucket-policy change
    answers for every request. ``fetch_day`` cannot tell that from one missing object, so a stretch of open weekdays
    stops the scan and writes none of them off, the way ``ownership/edgar`` does; before this the scan marked four
    real business days absent, said nothing, and ``mark_scanned`` moved the window past them for good."""
    as_of = date(2026, 11, 20)                       # a Friday; no federal holiday in the window
    sec.add("master.", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    with pytest.raises(base.SourceError, match="3 weekdays EDGAR was open"):
        sec_index.filings(ctx, as_of, lookback=7)
    for day in (date(2026, 11, 13), date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)):
        assert not sec_index.absent_path(day).exists(), day


def test_a_day_in_the_archives_2014_q2_gap_is_written_off(sec):
    """#507: sec.gov holds no daily index for any weekday of 2014-04-01..2014-06-30 (measured 2026-11-08: all 65
    absent), so those days are explained the way a closed day is, and a 2014 backfill does not stop on them."""
    sec.add("master.", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    assert sec_index.fetch_day(ctx, date(2014, 5, 14), date(2026, 11, 8)) is None
    assert sec_index.absent_path(date(2014, 5, 14)).exists()
    assert ctx.notes == ["2014-05-14: no daily index, a gap in EDGAR's daily index (2014 Q2)"]


def test_a_stretch_with_no_index_goes_on_when_a_kept_index_still_answers(sec):
    """#507: the scan asks the archive for the newest index it keeps before a stretch stops it. A real answer says
    the bucket is not refusing everything, so the scan goes on; the days are still not written off, and are asked
    again by the next run."""
    as_of = date(2026, 11, 20)
    sec.add("master.20261119.idx", fx.daily_index([]))
    sec.add("master.", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    assert sec_index.fetch_day(ctx, date(2026, 11, 19), as_of) is not None          # the kept index
    # The ownership walk keeps its own copies in the same folder, named so that they sort after the dated ones.
    base.write_raw(sec_index.raw_path(date(2026, 11, 19)).with_name("master.20261119.idx.gz"), b"x")
    assert sec_index.filings(ctx, as_of, lookback=7) == []
    assert any("handed over one it holds" in n for n in ctx.notes), ctx.notes
    # One probe for the stretch 16-18 Nov; the 13th, contiguous with it, does not ask again.
    assert len(sec.calls("master.20261119.idx")) == 2
    for day in (date(2026, 11, 13), date(2026, 11, 16), date(2026, 11, 17), date(2026, 11, 18)):
        assert not sec_index.absent_path(day).exists(), day


def test_an_open_weekday_with_no_index_on_its_own_is_not_written_off(sec):
    """One such day is no proof either way, so it is noted and asked again rather than marked absent; only EDGAR's
    own closure (11 Nov 2026, Veterans Day) explains a day well enough to write it off."""
    sec.add("master.", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    assert sec_index.fetch_day(ctx, date(2026, 11, 12), date(2026, 11, 20)) is None
    assert not sec_index.absent_path(date(2026, 11, 12)).exists()
    assert ctx.notes == ["2026-11-12: no daily index although EDGAR was open"]
    assert sec_index.fetch_day(ctx, date(2026, 11, 11), date(2026, 11, 20)) is None
    assert sec_index.absent_path(date(2026, 11, 11)).exists()


def test_an_isolated_missing_day_does_not_make_a_stretch_with_two_later_ones(sec):
    """Only *consecutive* open weekdays point at a path refusing everything: a day with no index on 13 Nov and two
    more on the 17th and 18th, with the 16th answered, are three days and no stretch, so the scan goes on."""
    as_of = date(2026, 11, 20)
    sec.add("master.20261116.idx", fx.daily_index([]))
    sec.add("master.", MISSING_OBJECT, status=403, headers=MISSING_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    assert sec_index.filings(ctx, as_of, lookback=7) == []
    assert not any(sec_index.absent_path(d).exists()
                   for d in (date(2026, 11, 13), date(2026, 11, 17), date(2026, 11, 18)))


def test_a_refused_index_raises_whatever_the_days_age(sec):
    """The SEC's own 403 is a refusal at any age: before this, it was read as "not published yet" for today and
    yesterday, so a block on yesterday looked like a day with no index."""
    sec.add("master.20261027.idx", REFUSED_PAGE, status=403, headers=REFUSED_HEADERS)
    ctx = base.RunContext(run_id="r", dataset=companyfacts.NAME, sleep=lambda s: None)
    with pytest.raises(base.SourceError, match="HTTP 403"):
        sec_index.fetch_day(ctx, date(2026, 10, 27), date(2026, 10, 28))     # yesterday
    assert not sec_index.absent_path(date(2026, 10, 27)).exists()


@pytest.mark.parametrize("last, days, note", [
    ("2026-10-27", 7, None),                                              # yesterday's run: the 7-day floor
    ("2026-09-01", 56, "daily index read for 56 days (last whole scan 2026-09-01)"),
    ("2026-03-01", 120, "daily index read for 120 days only (last whole scan 2026-03-01): a filing before "
                        "2026-06-30 is not read"),
])
def test_the_index_is_read_from_the_day_after_the_last_whole_scan(last, days, note):
    ctx = SimpleNamespace(notes=[], run_id="test")
    sec_index.mark_scanned(ctx, "sec/scan_test", date.fromisoformat(last))
    assert sec_index.lookback(ctx, "sec/scan_test", date(2026, 10, 28), lambda: date(2020, 1, 1)) == days
    assert ctx.notes == ([note] if note else [])


def test_without_a_scan_mark_the_index_is_read_from_the_oldest_newest_read():
    ctx = SimpleNamespace(notes=[], run_id="test")
    assert sec_index.lookback(ctx, "sec/no_mark", date(2026, 10, 28), lambda: date(2026, 10, 1)) == 26
    assert sec_index.lookback(ctx, "sec/no_mark", date(2026, 10, 28), lambda: None) == sec_index.LOOKBACK_DAYS


def test_a_filing_made_during_an_outage_longer_than_the_lookback_is_still_read(sec):
    # The Opus review's S1: the facts were read on 1 Sep, the builder stopped, MSFT filed on 13 Oct, and the next
    # run is 28 Oct (15 days later, past the 7-day lookback). That run still reads the 13 Oct index.
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-09-01")
    sec.routes.clear()
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    fx.sec_routes(sec, {}, {"20261013": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261013", fx.Q27)])})
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert check["result"] == "changed", check["note"]
    assert "daily index read for 56 days (last whole scan 2026-09-01)" in check["note"]
    assert fx.q("SELECT accn FROM fundamental_fact WHERE cik = '789019' AND field = 'revenue' "
                "AND period_type = 'quarterly' AND period_end = DATE '2026-09-30'") == [(fx.Q27,)]
    days = [str(r.url).rsplit("master.", 1)[1][:8] for r in sec.calls("daily-index")]
    assert days[0] == "20260902" and days[-1] == "20261028"              # from the day after the last read
    assert "daily index read for" not in fx.run(companyfacts.NAME, "2026-10-29")["note"]
    again = [str(r.url).rsplit("master.", 1)[1][:8] for r in sec.calls("daily-index")][len(days):]
    assert again == ["20261029"]      # the scan is recorded, and every day of the 7-day window is already stored


def test_an_accession_not_in_the_xbrl_api_yet_is_asked_again_the_next_day(sec):
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261027", fx.Q27)])})
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert "not in the XBRL API yet" in check["note"] and f"789019:{fx.Q27}" in check["note"]
    sec.routes.clear()
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261027", fx.Q27)])})
    fx.run(companyfacts.NAME, "2026-10-29")
    assert fx.q("SELECT accn FROM fundamental_fact WHERE cik = '789019' AND period_end = DATE '2026-09-30' "
                "AND field = 'revenue'") == [(fx.Q27,)]


def test_a_filing_the_answer_holds_only_by_its_cover_facts_is_not_held_and_is_asked_again(sec):
    # #2174 (K2), on the Toyota fixture: TSM's 20-F of 16 Apr 2026 came back with one `dei` fact of it and no
    # `ifrs-full` figure. A cover fact alone must not mark the filing held, or a later SEC load is never read.
    acc = "0001193125-26-264811"
    tm = fx.tm_facts()
    tm["facts"]["dei"] = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        fx._fact(13e9, "2026-09-30", acc, "2026-10-27", "20-F", "FY", 2026)]}}}
    fx.sec_routes(sec, {"789019": fx.msft_facts(), "46619": fx.hei_facts(), "1094517": tm},
                  {"20261027": fx.daily_index([("1094517", "TOYOTA MOTOR CORP", "20-F", "20261027", acc)])})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    check = fx.run(companyfacts.NAME, "2026-10-28")
    assert "not in the XBRL API yet" in check["note"] and f"1094517:{acc}" in check["note"], check["note"]
    before = len(sec.calls("CIK0001094517"))
    fx.run(companyfacts.NAME, "2026-10-29")
    assert len(sec.calls("CIK0001094517")) == before + 1               # still not held: asked again


def test_a_re_read_a_raw_only_run_left_untyped_is_typed_by_the_next_run_with_no_request(sec):
    # #659: the raw file is the resume marker, so the next run finds the company neither due (its accession is held)
    # nor new (it has a raw); it must still type the raw the earlier run left without Parquet.
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    sec.routes.clear()
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    fx.sec_routes(sec, {}, {"20261027": fx.daily_index([("789019", "MICROSOFT CORP", "10-Q", "20261027", fx.Q27)])})
    fx.run(companyfacts.NAME, "2026-10-28", no_parquet=True)
    before = len(sec.calls("companyfacts"))
    check = fx.run(companyfacts.NAME, "2026-10-29")
    assert check["result"] == "changed", check["note"]
    assert "1 read earlier typed now" in check["note"]
    assert len(sec.calls("companyfacts")) == before                    # typed from raw, not asked again
    assert fx.q("SELECT accn FROM fundamental_fact WHERE cik = '789019' AND period_end = DATE '2026-09-30' "
                "AND field = 'revenue' AND period_type = 'quarterly'") == [(fx.Q27,)]


def test_a_company_that_left_the_universe_is_typed_again_by_a_new_rule(sec, monkeypatch):
    """#3186: 104 rows of five companies stayed as an older rule wrote them, because only today's stocks were retyped."""
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-26")
    fx.spine(rows=[{**c, "tier": "D"} if c["cik"] == "46619" else c for c in fx.COMPANIES])
    monkeypatch.setattr(sec_edgar, "EXTRACT_VERSION", sec_edgar.EXTRACT_VERSION + 1)
    sidecar = companyfacts.common.parquet_dir(companyfacts.NAME) / "cik=46619" / "extract_version"
    asked = len(sec.calls("CIK0000046619"))
    fx.run(companyfacts.NAME, "2026-10-28")
    assert sidecar.read_text() == str(sec_edgar.EXTRACT_VERSION)
    assert len(sec.calls("CIK0000046619")) == asked


@pytest.fixture
def cf_paths(tmp_path, monkeypatch):
    raw, parquet = tmp_path / "raw", tmp_path / "parquet"
    monkeypatch.setattr(companyfacts.common, "raw_dir", lambda _: raw)
    monkeypatch.setattr(companyfacts.common, "parquet_dir", lambda _: parquet)
    return raw, parquet


def _newer_parquet(version: str | None = None):
    """One company's raw with a newer ``company.parquet`` and an optional ``extract_version`` sidecar."""
    raw = companyfacts.cik_dir("789019") / "2026-10-28.json.gz"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"raw")
    folder = companyfacts.common.parquet_dir(companyfacts.NAME) / "cik=789019"
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / "company.parquet"
    part.write_bytes(b"parquet")
    if version is not None:
        (folder / "extract_version").write_text(version, encoding="utf-8")
    os.utime(raw, (1000, 1000))
    os.utime(part, (2000, 2000))
    return raw, folder / "extract_version"


def test_a_partition_without_its_extract_version_sidecar_is_untyped(cf_paths):
    raw, sidecar = _newer_parquet()
    assert not sidecar.exists() and companyfacts._untyped("789019") == raw


@pytest.mark.parametrize("other", [-1, 1])      # a newer one: the code went back to an older version
def test_a_partition_typed_under_another_extract_version_is_untyped_and_the_current_one_is_not(cf_paths, other):
    raw, sidecar = _newer_parquet(str(sec_edgar.EXTRACT_VERSION + other))
    assert sidecar.exists() and companyfacts._untyped("789019") == raw
    sidecar.write_text(str(sec_edgar.EXTRACT_VERSION), encoding="utf-8")
    assert companyfacts._untyped("789019") is None


def test_type_company_writes_the_extract_version_sidecar(cf_paths):
    raw = companyfacts.cik_dir("789019") / "2026-10-28.json.gz"
    base.write_raw_json(companyfacts.common.meta_path(raw), {
        "cik": "789019", "as_of": "2026-10-28", "fetched_at": 1.0, "run_id": "r", "accessions": []})
    base.write_raw_json(raw, fx.msft_facts())
    written: list = []
    companyfacts.CompanyFacts._type_company("789019", raw, written)
    sidecar = companyfacts.common.parquet_dir(companyfacts.NAME) / "cik=789019" / "extract_version"
    assert sidecar.read_text(encoding="utf-8") == str(sec_edgar.EXTRACT_VERSION)
    assert [p.name for p in written] == ["part-0.parquet", "company.parquet"]


def test_a_raw_the_typing_cannot_read_is_an_issue_and_the_other_companies_are_still_typed(sec):
    # F8 of the #704 review: an unreadable raw is handed to ``to_parquet_all`` again every run (``_untyped``), so
    # without a per-company guard it would stop every cik sorted after it, every run, for good.
    import gzip
    import shutil
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28", no_duckdb=True)
    for cik in ("1094517", "46619", "789019"):
        shutil.rmtree(companyfacts.common.parquet_dir(companyfacts.NAME) / f"cik={cik}")
    broken = companyfacts._raws("1094517")[-1]                         # sorts before the other two ciks
    broken.write_bytes(gzip.compress(b"{ not json"))
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-29")
    assert len(sec.calls("companyfacts")) == 4                         # nobody asked again
    assert "1 company(ies) not typed from their raw: 1094517" in check["note"]
    assert [r["key"] for r in ops.rows("build_issues") if r["kind"] == "type_failed"] == ["1094517"]
    served = {r[0] for r in fx.q("SELECT DISTINCT cik FROM fundamental_fact")}
    assert {"46619", "789019"} <= served and "1094517" not in served


def test_the_statement_older_than_120_days_check(sec):
    _answers(sec, msft=fx.msft_facts(with_new_quarter=True))
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert check["coverage"] == 0.5                                     # MSFT fresh, HEI not; TM and ORCL apart
    assert "statements <= 120 days: 1 of 2 quarterly filers" in check["note"]
    _, issues = ops.open_issues(tables.NAME, limit=50)
    found = {(i["kind"], i["key"]) for i in issues}
    assert ("statement_older_than_120_days", "46619") in found and ("no_us_gaap_facts", "1094517") in found
    assert ("no_statement", "1341439") in found
    assert not [k for k in found if k[1] == "789019"]


def _tm_with_old_us_gaap(ifrs: bool) -> dict:
    """TM's real shape on 2026-10-28: us-gaap statements up to the 20-F for March 2020, and (``ifrs``) the IFRS
    facts after its switch."""
    tm = fx.tm_facts() if ifrs else {"cik": 1094517, "entityName": "TOYOTA MOTOR CORP", "facts": {}}
    tm["facts"]["us-gaap"] = {"Revenues": {"units": {"USD": [
        fx._fact(275_000, "2020-03-31", "0001193125-20-170000", "2020-06-24", "20-F", "FY", 2020, "2019-04-01")]}}}
    return tm


def test_an_annual_only_filer_past_400_days_is_a_build_issue(sec):
    fx.sec_routes(sec, {"789019": fx.msft_facts(with_new_quarter=True), "46619": fx.hei_facts(),
                        "1094517": _tm_with_old_us_gaap(ifrs=False)})
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert "annual-only filers 0 of 1 within 400 days" in check["note"]
    _, issues = ops.open_issues(tables.NAME, limit=50)
    found = {(i["kind"], i["key"]): i["detail"] for i in issues}
    assert "newest statement filed 2020-06-24" in found[("annual_statement_older_than_400_days", "1094517")]
    assert ("no_us_gaap_facts", "1094517") not in found


def test_a_mover_is_read_from_ifrs_full_not_from_its_stale_us_gaap_years_105(sec):
    # Step 4 (avo, 16 Nov 2026): TM's newer IFRS year wins over its 2020 us-gaap one. Its JPY has no rate here,
    # so it serves nothing and says it is an IFRS filer -- never the stale 2020 year.
    fx.sec_routes(sec, {"789019": fx.msft_facts(with_new_quarter=True), "46619": fx.hei_facts(),
                        "1094517": _tm_with_old_us_gaap(ifrs=True)})
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    _, issues = ops.open_issues(tables.NAME, limit=50)
    found = {(i["kind"], i["key"]) for i in issues}
    assert ("no_us_gaap_facts", "1094517") in found
    assert ("annual_statement_older_than_400_days", "1094517") not in found
    assert "1094517" not in {r[0] for r in fx.q("SELECT DISTINCT cik FROM fundamental_fact")}


def test_the_views_keep_the_old_shapes(sec):
    import json
    _answers(sec)
    fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    (annual, quarterly, meta, fetched_at), = fx.q("SELECT annual, quarterly, meta, fetched_at FROM edgar_financials "
                                                  "WHERE ticker = 'MSFT'")
    annual, quarterly, meta = json.loads(annual), json.loads(quarterly), json.loads(meta)
    year = annual[-1]
    assert year["fiscal_year"] == "2025" and year["revenue"] == 281_000 and year["total_debt"] == 43_500
    assert year["filed"]["revenue"] == "2025-07-30" and year["accn"]["net_income"] == fx.K25
    assert year["period_ends"]["revenue"] == "2025-06-30"
    assert quarterly[-1]["period"] == "2025-09-30" and quarterly[-1]["revenue"] == 77_000
    assert meta["extract_version"] == sec_edgar.EXTRACT_VERSION and meta["available"] is True and fetched_at
    assert [r[0] for r in fx.q("SELECT ticker FROM edgar_financials WHERE ticker LIKE 'HEI%' ORDER BY 1")] == [
        "HEI", "HEI-A"]
    assert fx.q("SELECT revenue, total_debt, filed FROM fundamental_quarter WHERE cik = '789019' "
                "AND period_end = DATE '2025-09-30'") == [(77_000.0, 41_900.0, date(2025, 10, 29))]
    assert fx.q("SELECT newest_filed, entity_name, us_gaap FROM fundamental_company WHERE ticker = 'MSFT'") == [
        (date(2025, 10, 29), "MICROSOFT CORPORATION", True)]


# #105: an IFRS filer, read through the us-gaap extractor under the us-gaap names of its ifrs-full concepts.
def _ifrs_filer(unit: str) -> dict:
    accn, filed, end = "0000000002-26-000001", "2026-03-01", "2025-12-31"
    def one(val, start="2025-01-01"):
        return {"units": {unit: [fx._fact(val, end, accn, filed, "20-F", "FY", 2025, start)]}}
    ifrs = {"Revenue": one(1_000), "ProfitLoss": one(80), "ProfitLossFromOperatingActivities": one(120),
            "Assets": one(5_000, None), "Equity": one(2_000, None), "CashAndCashEquivalents": one(300, None),
            "TaxEffectOfRevenuesExemptFromTaxation2011": one(9)}            # a look-alike that maps to nothing
    return {"cik": 2, "entityName": "IFRS Co", "facts": {"ifrs-full": ifrs, "dei": {}}}


def test_an_ifrs_filer_in_usd_gets_its_statement_and_a_non_usd_one_is_counted():
    rows, company, _ = facts.fact_rows(_ifrs_filer("USD"), "2")
    by = _by_key(rows)
    y = date(2025, 12, 31)
    assert (by[("revenue", "annual", y)]["value"], by[("net_income", "annual", y)]["value"],
            by[("ebit", "annual", y)]["value"], by[("total_assets", "annual", y)]["value"],
            by[("total_equity", "annual", y)]["value"], by[("cash", "annual", y)]["value"]) == (
        1_000, 80, 120, 5_000, 2_000, 300)
    assert company["us_gaap"] is False and company["is_us"] is False      # a 20-F filer, read from its revenue forms
    rows, company, _ = facts.fact_rows(_ifrs_filer("EUR"), "2")
    assert not [r for r in rows if r["field"] == "revenue"] and company["non_usd_units"] == "EUR"


def test_a_us_gaap_filer_is_read_as_before_even_with_ifrs_facts_beside():
    f = _balance_sheet(LongTermDebt=10)
    f["facts"]["ifrs-full"] = {"Revenue": {"units": {"USD": [fx._fact(7, "2025-12-31", "x", "2026-02-01", "10-K", "FY",
                                                                       2025, "2025-01-01")]}}}
    assert facts.as_gaap(f) is f


def test_a_non_usd_ifrs_filer_is_read_in_usd_at_the_period_rates_105():
    # avo, 15 Nov 2026, option B: a flow at the mean daily rate of its own span, a balance at its last day's rate.
    rates = fx_rates.index_rates([("EUR", "2025-01-01", 1.0), ("EUR", "2025-12-31", 1.2)])
    rows, company, _ = facts.fact_rows(_ifrs_filer("EUR"), "2", rates)
    by, y = _by_key(rows), date(2025, 12, 31)
    assert by[("revenue", "annual", y)]["value"] == pytest.approx(1_100)          # mean of 1.0 and 1.2
    assert by[("total_assets", "annual", y)]["value"] == pytest.approx(6_000)     # the 31 Dec rate
    assert by[("revenue", "annual", y)]["unit"] == "USD" and company["non_usd_units"] is None
    # Rates that stop in June reach neither the year's end nor its balance day: nothing is guessed.
    rows, company, _ = facts.fact_rows(_ifrs_filer("EUR"), "2", fx_rates.index_rates([("EUR", "2025-01-01", 1.0),
                                                                                       ("EUR", "2025-06-30", 1.1)]))
    assert not [r for r in rows if r["field"] == "revenue"] and company["non_usd_units"] == "EUR"


def test_the_reporting_currency_wins_per_period_over_a_few_usd_facts_105():
    # The real-data check of PR 877: SAP tagged USD for 2017 only, so a concept-wide "USD exists" rule served 2017
    # and never read 2018-2025; TSM's USD is a convenience translation at the year-end rate. Per period, the
    # converted local figure wins; a USD fact stays only for a span with no local fact.
    def fact(val, year):
        return fx._fact(val, f"{year}-12-31", f"a-{year}", f"{year + 1}-03-01", "20-F", "FY", year, f"{year}-01-01")
    filer = _ifrs_filer("EUR")
    filer["facts"]["ifrs-full"]["Revenue"] = {"units": {"USD": [fact(999, 2023), fact(1_234, 2024)],
                                                        "EUR": [fact(1_000, 2024), fact(1_000, 2025)]}}
    rates = fx_rates.index_rates([("EUR", d, r) for d, r in (("2023-01-02", 1.0), ("2024-01-01", 1.1),
                                                             ("2024-12-31", 1.1), ("2025-01-01", 1.2),
                                                             ("2025-12-31", 1.2))])
    by = _by_key(facts.fact_rows(filer, "2", rates)[0])
    rev = {y: by[("revenue", "annual", date(y, 12, 31))]["value"] for y in (2023, 2024, 2025)
           if ("revenue", "annual", date(y, 12, 31)) in by}
    assert rev[2024] == pytest.approx(1_100) and rev[2025] == pytest.approx(1_200)    # EUR at the year's mean rate
    assert rev[2023] == 999                                                            # no EUR fact: the USD one


def _moved_to_usd(old: dict, new: dict, newest_unit: str = "USD") -> list[dict]:
    """The rows of a filer whose 2025 report is in ``newest_unit``: ``old`` ``{tag: EUR value}`` of 2024 from its report
    of 2025, ``new`` ``{tag: USD value}`` of 2024 from that newest one. One euro is one dollar."""
    filer = _ifrs_filer(newest_unit)
    for values, unit, accn, filed in ((old, "EUR", "0000000002-25-000001", "2025-03-01"),
                                      (new, "USD", "0000000002-26-000001", "2026-03-01")):
        for tag, val in values.items():
            start = "2024-01-01" if tag == "Revenue" else None
            filer["facts"]["ifrs-full"].setdefault(tag, {"units": {}})["units"].setdefault(unit, []).append(
                fx._fact(val, "2024-12-31", accn, filed, "20-F", "FY", 2025, start))
    rates = fx_rates.index_rates([("EUR", d, 1.0) for d in ("2024-01-01", "2024-12-31", "2025-01-01", "2025-12-31")])
    return facts.fact_rows(filer, "2", rates)[0]


@pytest.mark.parametrize("newest_unit, revenue, why", [
    ("USD", 161, "KMDA: the company's own later figure"),
    ("EUR", 2_700, "TSM: a report in another currency holds a translation, however late"),
])
def test_a_later_usd_figure_of_a_filer_that_moved_to_usd_wins_2840(newest_unit, revenue, why):
    row = _by_key(_moved_to_usd({"Revenue": 2_700}, {"Revenue": 161}, newest_unit))[
        ("revenue", "annual", date(2024, 12, 31))]
    assert row["value"] == pytest.approx(revenue), why
    assert row["first_value"] == pytest.approx(2_700)                   # what the first report said stays readable


@pytest.mark.parametrize("usd, annual, quarterly, why", [
    ((999, "2025-03-01", "0000000002-25-000002", "20-F"), 999, None, "ARBK: both reports filed on one day"),
    ((None, "2026-03-01", "0000000002-26-000001", "20-F"), 300, None, "a USD fact without a value replaces nothing"),
    ((999, "2025-08-01", "0000000002-25-000003", "6-K"), 300, 999, "a 6-K does not replace the annual report's"),
])
def test_which_usd_figure_replaces_the_converted_one_2840(usd, annual, quarterly, why):
    val, filed, accn, form = usd
    end, fp = "2024-12-31", "FY" if form == "20-F" else "Q2"
    filer = _ifrs_filer("USD")
    units = filer["facts"]["ifrs-full"]["CashAndCashEquivalents"]["units"]
    units["EUR"] = [fx._fact(300, end, "0000000002-25-000001", "2025-03-01", "20-F", "FY", 2024)]
    units["USD"].append(fx._fact(val, end, accn, filed, form, fp, 2025))
    # The report itself is in USD: most of its figures are.
    for tag in ("Assets", "ProfitLoss", "Equity"):
        filer["facts"]["ifrs-full"].setdefault(tag, {"units": {}})["units"].setdefault("USD", []).append(
            fx._fact(50, end, accn, filed, form, fp, 2025, "2024-01-01" if tag == "ProfitLoss" else None))
    by = _by_key(facts.fact_rows(filer, "2", fx_rates.index_rates([("EUR", end, 1.0)]))[0])
    got = [(by.get(("cash", kind, date(2024, 12, 31))) or {}).get("value") for kind in ("annual", "quarterly")]
    assert got == [annual, quarterly], why


def test_a_usd_fact_without_a_start_does_not_push_the_converted_one_of_its_report_out_2840():
    # GLXG's 20-F tags its year's EPS in its own currency, and 0.001 in USD on the last day alone.
    filer = _ifrs_filer("USD")
    accn, filed, end = "0000000002-25-000001", "2025-03-01", "2024-12-31"
    filer["facts"]["ifrs-full"]["BasicEarningsLossPerShare"] = {"units": {
        "EUR/shares": [fx._fact(0.18, end, accn, filed, "20-F", "FY", 2024, "2024-01-01")],
        "USD/shares": [fx._fact(0.001, end, accn, filed, "20-F", "FY", 2024)]}}
    rates = fx_rates.index_rates([("EUR", d, 1.0) for d in ("2024-01-01", end)])
    row = _by_key(facts.fact_rows(filer, "2", rates)[0])[("eps_basic", "annual", date(2024, 12, 31))]
    assert row["value"] == pytest.approx(0.18)


def test_a_translation_in_an_older_report_stays_one_after_the_move_to_usd_2840():
    # JOYY reported in CNY until 2021 with a USD column at the year-end rate; its newest report is in USD.
    filer = _ifrs_filer("USD")
    for tag, unit, val in (("Revenue", "EUR", 2_700), ("ProfitLoss", "EUR", 50), ("Revenue", "USD", 2_600)):
        filer["facts"]["ifrs-full"][tag]["units"].setdefault(unit, []).append(
            fx._fact(val, "2024-12-31", "0000000002-25-000001", "2025-03-01", "20-F", "FY", 2024, "2024-01-01"))
    rates = fx_rates.index_rates([("EUR", d, 1.0) for d in ("2024-01-01", "2024-12-31")])
    row = _by_key(facts.fact_rows(filer, "2", rates)[0])[("revenue", "annual", date(2024, 12, 31))]
    assert row["value"] == pytest.approx(2_700)


def test_a_currency_line_the_usd_report_covers_does_not_let_a_second_currency_in_2840():
    def cash(val, end, year):
        return fx._fact(val, end, f"0000000002-{year}-000001", f"20{year}-03-01", "20-F", "FY", 2000 + year - 1)
    filer = _ifrs_filer("USD")
    filer["facts"]["ifrs-full"]["CashAndCashEquivalents"]["units"] = {
        "CAD": [cash(5, "2025-12-31", 26)], "EUR": [cash(2, "2024-12-31", 26)],
        "USD": [cash(280, "2024-12-31", 25), cash(300, "2025-12-31", 26)]}
    rates = fx_rates.index_rates([(c, d, 1.0) for c in ("CAD", "EUR") for d in ("2024-12-31", "2025-12-31")])
    by = _by_key(facts.fact_rows(filer, "2", rates)[0])
    assert [by[("cash", "annual", date(y, 12, 31))]["value"] for y in (2024, 2025)] == [280, 300]


def test_the_usd_figure_of_a_usd_report_wins_over_a_currency_line_of_the_same_report_2840():
    # GIL tags its cash in USD and, by currency, in seven others.
    filer = _ifrs_filer("USD")
    cash = filer["facts"]["ifrs-full"]["CashAndCashEquivalents"]["units"]
    cash["EUR"] = [{**cash["USD"][0], "val": 11}]
    rates = fx_rates.index_rates([("EUR", "2025-12-31", 1.2)])
    assert _by_key(facts.fact_rows(filer, "2", rates)[0])[("cash", "annual", date(2025, 12, 31))]["value"] == 300


def test_a_6k_that_tags_its_figures_as_usd_does_not_make_a_usd_filer_2840():
    # DPRO reports in CAD; its 6-K of August 2024 tags the CAD figures of a year before as USD.
    def six_k(val, filed, accn):
        return fx._fact(val, "2025-06-30", accn, filed, "6-K", "Q2", 2025)
    filer = _ifrs_filer("EUR")
    filer["facts"]["ifrs-full"]["CashAndCashEquivalents"]["units"] = {
        "EUR": [six_k(100, "2025-08-01", "0000000002-25-000002")],
        "USD": [six_k(100, "2026-08-01", "0000000002-26-000002")]}
    rates = fx_rates.index_rates([("EUR", d, 1.2) for d in ("2025-01-01", "2025-06-30", "2025-12-31")])
    row = _by_key(facts.fact_rows(filer, "2", rates)[0])[("cash", "quarterly", date(2025, 6, 30))]
    assert row["value"] == pytest.approx(120)


@pytest.mark.parametrize("new, total, why", [
    ({"CurrentPortionOfNoncurrentBorrowings": 7}, None, "NBIS: one line of each report is no sum"),
    ({"CurrentPortionOfNoncurrentBorrowings": 7, "NoncurrentPortionOfNoncurrentBorrowings": 40}, 47, "both restated"),
    ({"NoncurrentPortionOfNoncurrentBorrowings": 890}, 990, "DEO: the same debt at another rate"),
    ({"CurrentPortionOfNoncurrentBorrowings": 0}, 900, "a zero is the same in every currency"),
    ({}, 1_000, "both converted"),
])
def test_debt_lines_of_two_reports_in_two_currencies_make_no_total_2840(new, total, why):
    old = {"Assets": 9_000, "NoncurrentPortionOfNoncurrentBorrowings": 900, "CurrentPortionOfNoncurrentBorrowings": 100}
    row = _by_key(_moved_to_usd(old, new)).get(("total_debt", "annual", date(2024, 12, 31)))
    assert (row and row["value"]) == (total and pytest.approx(total)), why


def test_usd_commercial_paper_beside_the_debt_of_a_cad_filer_is_still_added_2840():
    # CP 2019: the debt in CAD from the 10-K, the commercial paper in USD from the next 10-Q.
    filer = _foreign_gaap("CAD", "10-K")
    filer["facts"]["us-gaap"]["LongTermDebtNoncurrent"] = {"units": {"CAD": [
        fx._fact(1_000, "2025-12-31", "0000000004-26-000001", "2026-03-01", "10-K", "FY", 2025)]}}
    filer["facts"]["us-gaap"]["CommercialPaper"] = {"units": {"USD": [
        fx._fact(397, "2025-12-31", "0000000004-26-000002", "2026-04-22", "10-Q", "Q1", 2026)]}}
    row = _by_key(facts.fact_rows(filer, "4", _cad_rates())[0])[("total_debt", "annual", date(2025, 12, 31))]
    assert row["value"] == pytest.approx(1_197)


# Fundamentals plan step 4 (avo, 16 Nov 2026: "Yes, all of step 4").
def _ifrs_with(unit: str = "USD", **tags) -> dict:
    """``_ifrs_filer`` plus ifrs-full balance tags on its 2025 year end (the borrowing lines, ``FinanceCosts``)."""
    filer = _ifrs_filer(unit)
    accn, filed, end = "0000000002-26-000001", "2026-03-01", "2025-12-31"
    for tag, val in tags.items():
        start = "2025-01-01" if tag == "FinanceCosts" else None
        filer["facts"]["ifrs-full"][tag] = {"units": {unit: [fx._fact(val, end, accn, filed, "20-F", "FY", 2025,
                                                                        start)]}}
    return filer


def test_an_ifrs_borrower_gets_a_total_debt_from_its_borrowing_lines():
    # BP, UL, RELX, WPP were read debt-free: no IFRS borrowing concept was mapped.
    by = _by_key(facts.fact_rows(_ifrs_with(NoncurrentPortionOfNoncurrentBorrowings=900,
                                            CurrentPortionOfNoncurrentBorrowings=100, ShorttermBorrowings=50),
                                 "2")[0])
    assert by[("total_debt", "annual", date(2025, 12, 31))]["value"] == 1_050


def test_an_ifrs_current_borrowings_line_is_the_whole_current_part():
    by = _by_key(facts.fact_rows(_ifrs_with(NoncurrentPortionOfNoncurrentBorrowings=900,
                                            CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings=150,
                                            ShorttermBorrowings=50), "2")[0])
    assert by[("total_debt", "annual", date(2025, 12, 31))]["value"] == 1_050    # DebtCurrent: nothing added beside


def test_ifrs_borrowings_alone_is_a_fallback_whole_line():
    by = _by_key(facts.fact_rows(_ifrs_with(Borrowings=700), "2")[0])
    assert by[("total_debt", "annual", date(2025, 12, 31))]["value"] == 700


def test_an_ifrs_long_term_line_is_noncurrent_only_when_its_borrowings_is_it_plus_the_current_part():
    """#2273 item 2. The cases that keep today's whole reading ride in this test and not in tests of their own: they
    pass on the merge-base too, so ``red-on-base`` would refuse them standing alone."""
    y = date(2025, 12, 31)
    cases = [
        # AZN 31 Dec 2025 (in 10 m, so that the debt fits the liabilities of the fixture's sheet, #3187): its Borrowings
        # is LongtermBorrowings plus the current line plus its leases,
        # so LongtermBorrowings is the noncurrent line and the current borrowings are added.
        ({"LongtermBorrowings": 2_471.5, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 310.4,
          "LeaseLiabilities": 180.3, "Borrowings": 2_962.2}, 2_781.9, "noncurrent: current added"),
        # Borrowings without leases equal to the sum: noncurrent.
        ({"LongtermBorrowings": 1_000, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 150,
          "Borrowings": 1_150}, 1_150, "noncurrent: Borrowings is the sum"),
        # Borrowings is the long-term line plus short-term borrowings only: the long-term line holds the current
        # portion, as the ifrs-full definition says, and nothing is added twice.
        ({"LongtermBorrowings": 1_000, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 150,
          "ShorttermBorrowings": 50, "Borrowings": 1_050}, 1_050, "whole: Borrowings below the sum"),
        # The same, with leases inside Borrowings that lift it past the sum: still whole.
        ({"LongtermBorrowings": 1_000, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 150,
          "ShorttermBorrowings": 50, "LeaseLiabilities": 200, "Borrowings": 1_250}, 1_050, "whole: leases lift it"),
        # No Borrowings on the sheet: nothing tells the two apart, so today's whole reading stays.
        ({"LongtermBorrowings": 1_000, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 150}, 1_000,
         "whole: no Borrowings"),
    ]
    for tags, total, why in cases:
        by = _by_key(facts.fact_rows(_ifrs_with(**tags), "2")[0])
        assert by[("total_debt", "annual", y)]["value"] == total, why
    # A us-gaap LongTermDebt holds its current portion by definition: DebtCurrent beside it is never added, even when
    # the filer's DebtAndCapitalLeaseObligations equals both, which would make an IFRS line noncurrent.
    by = _by_key(facts.fact_rows(_balance_sheet(LongTermDebt=1_000, DebtCurrent=150,
                                                DebtAndCapitalLeaseObligations=1_150), "1")[0])
    assert by[("total_debt", "annual", y)]["value"] == 1_000, "us-gaap: whole"


def test_an_ifrs_noncurrent_reading_survives_the_conversion_of_a_euro_sheet():
    # Converted at a rate, Borrowings and the sum of its parts differ by rounding; the band absorbs it.
    filer = _ifrs_with("EUR", LongtermBorrowings=1_000.1, Borrowings=1_150.3,
                       CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings=150.2)
    rates = fx_rates.index_rates([("EUR", "2025-01-01", 1.1), ("EUR", "2025-12-31", 1.1)])
    by = _by_key(facts.fact_rows(filer, "2", rates)[0])
    assert by[("total_debt", "annual", date(2025, 12, 31))]["value"] == pytest.approx(1_150.3 * 1.1)


def test_finance_costs_is_an_interest_presence_signal_not_the_interest_expense():
    by = _by_key(facts.fact_rows(_ifrs_with(FinanceCosts=40), "2")[0])
    y = date(2025, 12, 31)
    assert by[("interest_expense_other", "annual", y)]["value"] == 40
    assert ("interest_expense", "annual", y) not in by


def test_a_mover_to_ifrs_is_read_from_ifrs_full_105():
    # AEM, NAAS, TM, FMS, FRO: old us-gaap years, newer ifrs-full ones. The newer taxonomy is served; the years before
    # the change carry a type of their own (#3141), so no reader takes the two for one series.
    filer = _ifrs_filer("USD")
    filer["facts"]["us-gaap"] = {"Revenues": {"units": {"USD": [
        fx._fact(500, "2021-12-31", "old", "2022-03-01", "10-K", "FY", 2021, "2021-01-01")]}}}
    assert facts.reads_ifrs(filer)
    rows, company, _ = facts.fact_rows(filer, "2")
    assert {(r["period_type"], r["period_end"]) for r in rows if r["field"] == "revenue"} == {
        ("annual", date(2025, 12, 31)), ("annual_old_standard", date(2021, 12, 31))}
    assert company["us_gaap"] is False


def _years_told(*told) -> dict[str, dict]:
    """The facts of ``(standard, revenue, assets, year, accession)``; ``K2022`` is the 20-F of 2022."""
    tags = {"us-gaap": ("Revenues", "Assets"), "ifrs-full": ("Revenue", "Assets")}
    branches: dict[str, dict] = {}
    for standard, value, sheet, year, accn in told:
        filed = f"{int(accn[1:]) + 1}-03-01"
        for tag, v, begin in zip(tags[standard], (value, sheet), (f"{year}-01-01", None)):
            branches.setdefault(standard, {}).setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(
                fx._fact(v, f"{year}-12-31", accn, filed, "20-F", "FY", year, begin))
    return branches


def _two_standards(old: str, new: str) -> dict[tuple, float]:
    """A company that reported 2022 and 2023 under ``old`` and tells 2023 again, with 2024, under ``new``."""
    branches = _years_told((old, 100, 900, 2022, "K2022"), (old, 110, 910, 2023, "K2023"),
                           (new, 130, 990, 2023, "K2024"), (new, 140, 995, 2024, "K2024"))
    branches[new]["Assets"]["units"]["USD"].append(       # the opening balance of the change
        fx._fact(980, "2022-12-31", "K2024", "2025-03-01", "20-F", "FY", 2022))
    # One stray tag of the old standard for a year it has no statement of.
    branches[old]["Goodwill"] = {"units": {"USD": [fx._fact(7, "2020-12-31", "K2022", "2023-03-01", "20-F", "FY", 2020)]}}
    rows = facts.fact_rows({"cik": 2, "entityName": "Mover", "facts": branches}, "2")[0]
    return {(r["field"], r["period_type"], r["period_end"].year): r["value"] for r in rows}


@pytest.mark.parametrize("old, new", [("us-gaap", "ifrs-full"), ("ifrs-full", "us-gaap")])
def test_the_years_under_the_standard_a_company_left_stay_and_say_so_3141(old, new):
    # avo, 27 Dec 2026: the old years stay, marked, and no growth is worked out across the change.
    got = _two_standards(old, new)
    assert {k[1:]: v for k, v in got.items() if k[0] == "revenue"} == {
        ("annual", 2023): 130, ("annual", 2024): 140, ("annual_old_standard", 2022): 100}
    assert {k[1:]: v for k, v in got.items() if k[0] == "total_assets"} == {
        ("annual", 2022): 980, ("annual", 2023): 990, ("annual", 2024): 995, ("annual_old_standard", 2022): 900}
    assert not [k for k in got if k[2] == 2020]


def test_the_years_between_two_changes_of_standard_stay_too_3141():
    # US GAAP to 2019, IFRS for 2020 and 2021, US GAAP again: the two IFRS years lie between years that are served.
    branches = _years_told(*[("us-gaap", v, 900, y, f"K{y}") for y, v in ((2018, 80), (2019, 90), (2022, 120), (2023, 130))],
                           *[("ifrs-full", v, 900, y, f"K{y}") for y, v in ((2020, 100), (2021, 110))])
    rows = facts.fact_rows({"cik": 2, "entityName": "Mover", "facts": branches}, "2")[0]
    assert {(r["period_type"], r["period_end"].year): r["value"] for r in rows if r["field"] == "revenue"} == {
        ("annual", 2018): 80, ("annual", 2019): 90, ("annual", 2022): 120, ("annual", 2023): 130,
        ("annual_old_standard", 2020): 100, ("annual_old_standard", 2021): 110}


def _mover_with_quarters() -> dict:
    """US GAAP to 2022 with the 10-Qs of 2022, then IFRS."""
    branches = _years_told(("us-gaap", 100, 900, 2022, "K2022"), ("ifrs-full", 130, 990, 2023, "K2023"),
                           ("ifrs-full", 140, 995, 2024, "K2024"))
    branches["us-gaap"]["Revenues"]["units"]["USD"] += [
        fx._fact(20, "2022-03-31", "Q1", "2022-05-01", "10-Q", "Q1", 2022, "2022-01-01"),
        fx._fact(24, "2022-06-30", "Q2", "2022-08-01", "10-Q", "Q2", 2022, "2022-04-01"),
        fx._fact(44, "2022-06-30", "Q2", "2022-08-01", "10-Q", "Q2", 2022, "2022-01-01")]
    return {"cik": 46619, "entityName": "Mover", "facts": branches}


def test_the_quarters_of_the_old_standard_stay_and_its_half_years_do_not_3141():
    def revenue(body):
        rows = facts.fact_rows(body, "46619")[0]
        return {(r["period_type"], r["period_end"]): r["value"] for r in rows if r["field"] == "revenue"}
    got = revenue(_mover_with_quarters())
    assert got[("quarterly_old_standard", date(2022, 3, 31))] == 20
    assert got[("quarterly_old_standard", date(2022, 6, 30))] == 24
    assert {t for t, _ in got} == {"annual", "annual_old_standard", "quarterly_old_standard"}
    # Without the first quarter the half year alone tells it: served as the year to date, but not of the old standard.
    half = _mover_with_quarters()
    gaap = half["facts"]["us-gaap"]["Revenues"]["units"]
    gaap["USD"] = [f for f in gaap["USD"] if f["val"] != 20]
    assert ("ytd", date(2022, 6, 30)) in revenue({**half, "facts": {"us-gaap": half["facts"]["us-gaap"]}})
    assert {t for t, _ in revenue(half)} == {"annual", "annual_old_standard", "quarterly_old_standard"}


def test_a_period_of_the_old_standard_after_the_newest_year_stays_out_3141():
    body = _mover_with_quarters()
    body["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
        fx._fact(31, "2025-03-31", "Q25", "2025-05-01", "10-Q", "Q1", 2025, "2025-01-01"))
    assert max(r["period_end"] for r in facts.fact_rows(body, "46619")[0]) == date(2024, 12, 31)


def test_the_old_standards_rows_have_a_file_of_their_own_and_are_served_3141(sec):
    """The way back of version 13: the code before it reads ``part-0`` alone, whose types its table takes."""
    fx.sec_routes(sec, {"789019": fx.msft_facts(), "46619": _mover_with_quarters(), "1094517": fx.tm_facts()})
    check = fx.run(companyfacts.NAME, mode="backfill", to="2026-10-28")
    assert check["rows"] == fx.q("SELECT count(*) FROM fundamental_fact")[0][0]
    root = companyfacts.common.parquet_dir(companyfacts.NAME)
    con = duckdb.connect()
    try:
        def types(part):
            return {t for t, in con.execute(f"SELECT DISTINCT period_type FROM read_parquet({base.sql_path(part)})").fetchall()}
        assert types(root / "cik=46619" / "part-0.parquet") == {"annual"}
        assert types(root / "cik=46619" / "part-1.parquet") == {"annual_old_standard", "quarterly_old_standard"}
        # An answer without the old standard's facts leaves none of its rows behind.
        raw, new = companyfacts._raws("46619")[-1], _mover_with_quarters()
        del new["facts"]["us-gaap"]
        base.write_raw_json(raw, new)
        companyfacts.CompanyFacts._type_company("46619", raw, [])
        assert types(root / "cik=46619" / "part-1.parquet") == set()
    finally:
        con.close()
    assert not (root / "cik=789019" / "part-1.parquet").exists()          # a company that never changed has none
    assert fx.q("SELECT period_type, value FROM fundamental_fact WHERE cik = '46619' AND field = 'revenue' "
                "AND period_end = DATE '2022-12-31'") == [("annual_old_standard", 100.0)]


def test_the_table_takes_the_periods_of_the_old_standard_3141():
    con = duckdb.connect()
    base_row = dict.fromkeys([c for c, _ in tables.SCHEMAS["fundamental_fact"]])
    rows = [{**base_row, "cik": "2", "field": "revenue", "period_type": t, "period_end": date(2022, 12, 31), "value": 1.0,
             "accn": "a", "filed": date(2023, 3, 1), "derived": False, "preliminary": False, "source": facts.SOURCE}
            for t in facts.PERIOD_TYPES]
    try:
        tables.load(con, "fundamental_fact", rows)
        assert con.execute("SELECT count(*) FROM fundamental_fact").fetchone() == (5,)
        with pytest.raises(duckdb.ConstraintException):
            con.execute("INSERT INTO fundamental_fact SELECT * REPLACE ('annual_old' AS period_type) "
                        "FROM fundamental_fact WHERE period_type = 'annual'")
    finally:
        con.close()


def test_is_us_is_read_from_the_filers_own_facts_before_the_mapping():
    # The 16 Nov review: an IFRS filer whose mapped concepts carry no FY fact got is_us NULL.
    filer = {"cik": 3, "entityName": "Y", "facts": {"ifrs-full": {
        "Revenue": {"units": {"USD": [fx._fact(10, "2025-06-30", "h", "2025-08-01", "6-K", "H1", 2025,
                                               "2025-01-01")]}},
        "InterestIncome": {"units": {"USD": [fx._fact(5, "2024-12-31", "a", "2025-03-01", "20-F", "FY", 2024,
                                                      "2024-01-01")]}}}}}
    assert facts.fact_rows(filer, "3")[1]["is_us"] is False


def test_a_10kt_amendment_says_us():
    assert sec_edgar._is_us_filer({"facts": {"us-gaap": {"X": {"units": {"USD": [
        fx._fact(1, "2025-12-31", "a", "2026-02-01", "10-KT/A", "FY", 2025)]}}}}}) is True


def test_an_ifrs_eps_in_its_own_currency_is_converted_per_share():
    # An ADR row held USD net income beside a EUR/share EPS. It is converted at the period's rate, per ordinary share.
    filer = _ifrs_filer("EUR")
    filer["facts"]["ifrs-full"]["DilutedEarningsLossPerShare"] = {"units": {"EUR/shares": [
        fx._fact(2.0, "2025-12-31", "0000000002-26-000001", "2026-03-01", "20-F", "FY", 2025, "2025-01-01")]}}
    rates = fx_rates.index_rates([("EUR", "2025-01-01", 1.0), ("EUR", "2025-12-31", 1.2)])
    by = _by_key(facts.fact_rows(filer, "2", rates)[0])
    eps = by[("eps_diluted", "annual", date(2025, 12, 31))]
    assert eps["value"] == pytest.approx(2.2) and eps["unit"] == "USD/shares"


def test_money_and_per_share_units_of_one_currency_are_both_converted_2432():
    # UBS tags one EPS concept in CHF for some spans and in CHF/shares for others; the second unit was left as it is.
    def fact(val, year):
        return fx._fact(val, f"{year}-12-31", f"a-{year}", f"{year + 1}-03-01", "20-F", "FY", year, f"{year}-01-01")
    rates = fx_rates.index_rates([(c, d, 2.0) for c in ("CHF", "EUR")
                                  for d in ("2014-01-01", "2014-12-31", "2015-01-01", "2015-12-31")])
    got = facts._in_usd({"units": {"CHF": [fact(1.0, 2014)], "CHF/shares": [fact(1.5, 2015)],
                                   "EUR/shares": [fact(9.0, 2015)]}}, rates)["units"]
    assert [f["val"] for f in got["USD"]] == [2.0]
    assert [f["val"] for f in got["USD/shares"]] == [3.0]         # and the second currency is still left alone


# #105 (the gap scan of 21 Nov 2026): a foreign private issuer whose US-GAAP statements are in its own currency.
# FTS, TRP and EMA file 40-F in CAD; MFG, LGPS, PCLA and LAWR file 20-F in JPY. All 20 had a clean annual
# ``us-gaap:Revenues`` entry and served nothing, because the extraction reads the ``USD`` unit alone.
def _foreign_gaap(unit: str = "CAD", form: str = "40-F") -> dict:
    accn, filed, end = "0000000004-26-000001", "2026-03-01", "2025-12-31"

    def one(val, start="2025-01-01"):
        return {"units": {unit: [fx._fact(val, end, accn, filed, form, "FY", 2025, start)]}}

    gaap = {"Revenues": one(10_000), "NetIncomeLoss": one(800), "Assets": one(20_000, None),
            "CashAndCashEquivalentsAtCarryingValue": one(500, None),
            "EarningsPerShareDiluted": {"units": {f"{unit}/shares": [
                fx._fact(2.0, end, accn, filed, form, "FY", 2025, "2025-01-01")]}}}
    return {"cik": 4, "entityName": "FOREIGN UTILITY", "facts": {"us-gaap": gaap}}


def _cad_rates(low: float = 0.70, high: float = 0.80) -> dict:
    return fx_rates.index_rates([("CAD", "2025-01-01", low), ("CAD", "2025-12-31", high)])


def test_a_40f_filer_whose_us_gaap_statements_are_in_cad_is_served_in_usd_105():
    # avo, 15 Nov 2026, option B, the same rule as the IFRS reader's: a flow at the mean daily rate of its own
    # span, a balance at its last day's rate.
    rows, company, _ = facts.fact_rows(_foreign_gaap(), "4", _cad_rates())
    by, y = _by_key(rows), date(2025, 12, 31)
    assert by[("revenue", "annual", y)]["value"] == pytest.approx(7_500)        # mean of 0.70 and 0.80
    assert by[("net_income", "annual", y)]["value"] == pytest.approx(600)
    assert by[("total_assets", "annual", y)]["value"] == pytest.approx(16_000)  # the 31 Dec rate
    assert by[("cash", "annual", y)]["value"] == pytest.approx(400)
    assert by[("revenue", "annual", y)]["unit"] == "USD" and company["non_usd_units"] is None
    # It stays what it is: a non-US filer read from its own us-gaap statements.
    assert company["us_gaap"] is True and company["is_us"] is False


def test_a_20f_filer_in_jpy_has_its_eps_converted_per_share_105():
    rates = fx_rates.index_rates([("JPY", "2025-01-01", 0.006), ("JPY", "2025-12-31", 0.008)])
    by = _by_key(facts.fact_rows(_foreign_gaap("JPY", "20-F"), "4", rates)[0])
    eps = by[("eps_diluted", "annual", date(2025, 12, 31))]
    assert eps["value"] == pytest.approx(0.014) and eps["unit"] == "USD/shares"


def test_a_reporting_currency_with_no_rate_is_recorded_and_never_guessed_105():
    # Rates that stop in June reach neither the year's span nor its balance day, and no rate at all is the same:
    # the values stay unread and the currency is listed, exactly as before the conversion existed (#46).
    for rates in ({}, fx_rates.index_rates([("CAD", "2025-01-01", 0.70), ("CAD", "2025-06-30", 0.72)])):
        rows, company, _ = facts.fact_rows(_foreign_gaap(), "4", rates)
        assert not [r for r in rows if r["field"] == "revenue"]
        assert company["non_usd_units"] == "CAD"


def test_a_domestic_filer_keeps_its_usd_value_beside_one_foreign_fact_105():
    # The guard on the fix: converting a currency a filer merely mentions would let it take the span of a real USD
    # fact (the per-period rule of ``_in_usd``), so the gate is a strict majority of the annual money facts.
    filer = _foreign_gaap("USD", "10-K")
    filer["facts"]["us-gaap"]["Revenues"]["units"]["CAD"] = [
        fx._fact(99_000, "2025-12-31", "0000000004-26-000001", "2026-03-01", "10-K", "FY", 2025, "2025-01-01")]
    rows, company, _ = facts.fact_rows(filer, "4", _cad_rates())
    by = _by_key(rows)
    assert by[("revenue", "annual", date(2025, 12, 31))]["value"] == 10_000     # the USD fact, not the CAD one
    assert facts.reporting_currency(filer) is None and company["non_usd_units"] is None


def test_the_reporting_currency_is_the_majority_of_the_annual_money_facts_105():
    assert facts.reporting_currency(_foreign_gaap()) == "CAD"
    assert facts.reporting_currency(_foreign_gaap("USD", "10-K")) is None
    # Half and half is no majority: nothing is converted rather than a currency guessed.
    half = _foreign_gaap()
    half["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = [
        fx._fact(7_000, "2024-12-31", "0000000004-25-000001", "2025-03-01", "40-F", "FY", 2024, "2024-01-01")]
    half["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"] = [
        fx._fact(500, "2024-12-31", "0000000004-25-000001", "2025-03-01", "40-F", "FY", 2024, "2024-01-01")]
    half["facts"]["us-gaap"]["Assets"]["units"]["USD"] = [
        fx._fact(18_000, "2024-12-31", "0000000004-25-000001", "2025-03-01", "40-F", "FY", 2024)]
    del half["facts"]["us-gaap"]["EarningsPerShareDiluted"]
    del half["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]
    assert facts.reporting_currency(half) is None
    # A share count is not a money fact, and a quarter is not an annual report: neither decides the currency.
    quarterly = _foreign_gaap()
    for concept in ("Revenues", "Assets", "NetIncomeLoss", "CashAndCashEquivalentsAtCarryingValue"):
        quarterly["facts"]["us-gaap"][concept]["units"]["CAD"][0].update(form="6-K", fp="Q3")
    del quarterly["facts"]["us-gaap"]["EarningsPerShareDiluted"]
    assert facts.reporting_currency(quarterly) is None


def test_a_filer_whose_annual_statements_are_on_a_6k_is_served_in_usd_105():
    # Canadian National Railway (5 Dec 2026): every us-gaap fact on form 6-K, in CAD, its year at fp FY over 364
    # days. The currency count read annual forms only, found none, and the CAD year was never converted.
    filer = _foreign_gaap("CAD", "6-K")
    assert facts.reporting_currency(filer) == "CAD"
    rows, company, _ = facts.fact_rows(filer, "4", _cad_rates())
    assert _by_key(rows)[("revenue", "annual", date(2025, 12, 31))]["value"] == pytest.approx(7_500)


def test_an_ifrs_filers_conversion_is_unchanged_by_the_us_gaap_one_105():
    # ``as_gaap`` runs first and already serves USD, so ``reporting_currency`` has nothing left to say about it.
    rates = fx_rates.index_rates([("EUR", "2025-01-01", 1.0), ("EUR", "2025-12-31", 1.2)])
    converted = facts.as_gaap(_ifrs_filer("EUR"), rates)
    assert facts.reporting_currency(converted) is None
    assert facts.gaap_in_usd(converted, rates) is converted


def test_a_plurality_that_is_not_a_majority_converts_nothing_105():
    # The mutation round of this PR: dropping the strict-majority test left every test green, because the measure
    # also picks the most frequent currency. A plurality is not a majority, and a filer whose facts are split three
    # ways states no reporting currency at all -- nothing is converted rather than the largest share assumed.
    filer = _foreign_gaap()                                                   # five annual money facts, all CAD
    del filer["facts"]["us-gaap"]["EarningsPerShareDiluted"]
    del filer["facts"]["us-gaap"]["CashAndCashEquivalentsAtCarryingValue"]    # CAD: 3
    for cur, vals in (("USD", (7_000, 500)), ("EUR", (6_000, 400))):
        for concept, val in zip(("Revenues", "NetIncomeLoss"), vals):
            filer["facts"]["us-gaap"][concept]["units"][cur] = [
                fx._fact(val, "2024-12-31", "0000000004-25-000001", "2025-03-01", "40-F", "FY", 2024, "2024-01-01")]
    assert facts.reporting_currency(filer) is None                            # 3 of 7 is the most, not a majority


# #105 (22 Nov 2026): the ifrs-full branch is read only where it carries a statement concept the mapping names.
def _gaap_filer_with(ifrs_concept: str, end: str = "2026-12-31") -> dict:
    """A complete us-gaap filer (ASC 606 revenue through 2025) that also carries ONE ifrs-full fact, newer."""
    gaap = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
            fx._fact(4_000, "2025-12-31", "0000000005-26-000001", "2026-02-20", "10-K", "FY", 2025, "2025-01-01")]}},
        "Assets": {"units": {"USD": [
            fx._fact(9_000, "2025-12-31", "0000000005-26-000001", "2026-02-20", "10-K", "FY", 2025)]}},
    }
    ifrs = {ifrs_concept: {"units": {"USD": [
        fx._fact(7, end, "0000000005-27-000001", "2027-01-05", "20-F", "FY", 2026,
                 None if ifrs_concept == "Assets" else end[:4] + "-01-01")]}}}
    return {"cik": 5, "entityName": "GAAP Co", "facts": {"us-gaap": gaap, "ifrs-full": ifrs}}


def test_an_unmapped_ifrs_tag_does_not_discard_a_us_gaap_filers_statements_105():
    # The filer's ASC 606 revenue is complete; one ifrs-full fact of a concept ``as_gaap`` keeps nothing of
    # must not turn the whole us-gaap branch into an empty mapped branch.
    filer = _gaap_filer_with("TaxEffectOfRevenuesExemptFromTaxation2011")
    assert facts.reads_ifrs(filer) is False
    rows, company, _ = facts.fact_rows(filer, "5")
    by = _by_key(rows)
    assert by[("revenue", "annual", date(2025, 12, 31))]["value"] == 4_000
    assert company["us_gaap"] is True


def test_a_mapped_ifrs_tag_that_is_newer_still_wins_105():
    # The mover rule itself does not move: a mapped statement concept of a newer annual report is read.
    filer = _gaap_filer_with("Revenue")
    assert facts.reads_ifrs(filer) is True
    rows, company, _ = facts.fact_rows(filer, "5")
    assert {(r["period_type"], r["period_end"]) for r in rows if r["field"] == "revenue"} == {
        ("annual", date(2026, 12, 31)), (facts.OLD_ANNUAL, date(2025, 12, 31))}       # #3141: the year it left stays
    assert company["us_gaap"] is False


def test_a_mapped_ifrs_tag_older_than_the_us_gaap_statements_does_not_win():
    filer = _gaap_filer_with("Revenue", end="2024-12-31")
    assert facts.reads_ifrs(filer) is False
    by = _by_key(facts.fact_rows(filer, "5")[0])
    assert by[("revenue", "annual", date(2025, 12, 31))]["value"] == 4_000


def test_an_ifrs_only_filer_with_no_mapped_concept_is_still_read_from_ifrs_full():
    # No us-gaap facts at all: the branch is read whatever it carries, so nothing is invented from an empty one.
    filer = {"cik": 6, "entityName": "Only IFRS", "facts": {"ifrs-full": {
        "TaxEffectOfRevenuesExemptFromTaxation2011": {"units": {"USD": [
            fx._fact(9, "2025-12-31", "a", "2026-03-01", "20-F", "FY", 2025, "2025-01-01")]}}}}}
    assert facts.reads_ifrs(filer) is True
    rows, company, _ = facts.fact_rows(filer, "6")
    assert not rows and company["us_gaap"] is False


# Unknown-rules E4 (avo G1, 11 Dec 2026): two ifrs-full lines under their own names, add-only.
def test_the_wide_ifrs_purchase_line_fills_capex_only_when_the_mapped_line_is_absent():
    wide = "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets"
    y = date(2025, 12, 31)
    alone = _ifrs_with(**{wide: 70})
    alone["facts"]["ifrs-full"][wide]["units"]["USD"][0]["start"] = "2025-01-01"
    by = _by_key(facts.fact_rows(alone, "2")[0])
    assert by[("capex", "annual", y)]["value"] == 70                                   # SAP's shape: the wide line alone
    both = _ifrs_with(**{wide: 70, "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": 40})
    for tag in (wide, "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"):
        both["facts"]["ifrs-full"][tag]["units"]["USD"][0]["start"] = "2025-01-01"
    assert _by_key(facts.fact_rows(both, "2")[0])[("capex", "annual", y)]["value"] == 40   # the mapped line wins
    # the add-only lines never flip a mover's taxonomy
    assert facts.reads_ifrs(_gaap_filer_with("CashFlowsFromUsedInOperatingActivitiesContinuingOperations")) is False


# #2210 (avo, 17 Dec 2026): IFRS banks' top line = net interest income + net fee income in the two existing bank
# fields, never revenue; only when both parts are tagged, so a miner's interest on cash is not a bank.
def _ifrs_bank_shape(**flows) -> dict:
    accn, filed, end = "0000000002-26-000002", "2026-03-01", "2025-12-31"

    def flow(val):
        return {"units": {"USD": [fx._fact(val, end, accn, filed, "20-F", "FY", 2025, "2025-01-01")]}}

    ifrs = {tag: flow(val) for tag, val in flows.items()}
    ifrs["ProfitLoss"] = flow(1_000)
    ifrs["Assets"] = {"units": {"USD": [fx._fact(100_000, end, accn, filed, "20-F", "FY", 2025)]}}
    return {"cik": 2, "entityName": "IFRS Bank", "facts": {"ifrs-full": ifrs}}


def test_an_ifrs_bank_top_line_is_net_interest_plus_net_fee_never_revenue_2210():
    filer = _ifrs_bank_shape(InterestRevenueExpense=34_794, FeeAndCommissionIncomeExpense=13_343,
                             RevenueFromInterest=97_872)
    rows, company, _ = facts.fact_rows(filer, "2")
    by, y = _by_key(rows), date(2025, 12, 31)
    top = by[("revenue_net_of_interest_expense", "annual", y)]
    assert top["value"] == 48_137 and top["derived"] is True and top.get("first_value") is None
    assert by[("interest_and_dividend_income", "annual", y)]["value"] == 97_872
    assert not [r for r in rows if r["field"] == "revenue"]
    assert company["us_gaap"] is False
    # a miner tagging only interest on cash is no bank
    by = _by_key(facts.fact_rows(_ifrs_bank_shape(Revenue=100, InterestRevenueExpense=5), "2")[0])
    assert ("revenue_net_of_interest_expense", "annual", y) not in by
    assert ("interest_and_dividend_income", "annual", y) not in by
    assert by[("revenue", "annual", y)]["value"] == 100


def test_ifrs_lease_liabilities_is_collected_as_finance_lease_total_only_2210():
    with_lease = _ifrs_with(NoncurrentPortionOfNoncurrentBorrowings=900, LeaseLiabilities=3_320)
    without = _ifrs_with(NoncurrentPortionOfNoncurrentBorrowings=900)
    rows = facts.fact_rows(with_lease, "2")[0]
    y = date(2025, 12, 31)
    assert _by_key(rows)[("finance_lease_total", "annual", y)]["value"] == 3_320
    debt = [r for r in rows if r["field"] == "total_debt"]
    assert debt and debt == [r for r in facts.fact_rows(without, "2")[0] if r["field"] == "total_debt"]
