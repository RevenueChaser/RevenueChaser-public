"""#3371: the total debt where a small line answered for the whole. Counted on 4,914 US GAAP filers against Compustat on
31 Dec 2026; the figures are the filers' own (SEC facts), in thousands. Every test holds the case the rule must leave
alone beside the one it changes: alone, such a case passes on the merge-base too."""
from __future__ import annotations

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

DAY = "2026-09-30"


def _rows(tags: dict[str, list[dict]]) -> dict[tuple, dict]:
    body = {"cik": 5, "entityName": "X", "facts": {"us-gaap": {t: {"units": {"USD": found}} for t, found in tags.items()}}}
    return {(r["field"], r["period_type"], str(r["period_end"])): r for r in facts.fact_rows(body, "5")[0]}


def _at(val, end=DAY, accn="Q26", filed="2026-11-10", form="10-Q", fp="Q3"):
    return fx._fact(val * 1_000, end, accn, filed, form, fp, int(filed[:4]))


def _value(rows, kind="quarterly", day=DAY):
    row = rows.get(("total_debt", kind, day))
    return row and row["value"] / 1_000


def _debt(**lines: float) -> float | None:
    return _value(_rows({tag: [_at(val)] for tag, val in {"Assets": 90_000_000, "Liabilities": 80_000_000, **lines}.items()}))


def test_a_larger_credit_line_stands_beside_a_small_note():
    # Friedman Industries: a note of 3.5 m answered for 105 m.
    owes = {"Assets": 425_539, "Liabilities": 245_457}
    assert _debt(**owes, LongTermNotesPayable=3_489, LongTermLineOfCredit=101_672) == 105_161
    # Its year end of March 2025: a later report tags the note, not taken yet, as 0. The debt is not 0.
    assert _debt(Assets=226_822, Liabilities=94_397, LongTermNotesPayable=0, LongTermLineOfCredit=47_728) == 47_728
    # A line near the note can be the same loan (Winmark), a smaller one is part of it, and one that brings the debt
    # above all the filer owes is the limit it may borrow.
    assert _debt(**owes, LongTermNotesPayable=100_000, LongTermLineOfCredit=101_672) == 100_000
    assert _debt(**owes, LongTermNotesPayable=100_000, LongTermLineOfCredit=3_489) == 100_000
    assert _debt(**owes, LongTermNotesPayable=3_489, LongTermLineOfCredit=250_000) == 3_489


def test_the_whole_debt_answers_where_the_line_it_has_more_is_on_the_sheet():
    # Absci 2022: the note due within the year is tagged beside the noncurrent one, and the whole is the two of them.
    assert _debt(LongTermNotesPayable=7_984, NotesPayableCurrent=2_946, LongTermDebt=10_930) == 10_930
    # AMN Healthcare 2018: the credit line is below the notes, so the whole alone tells that it is not in them.
    assert _debt(LongTermNotesPayable=320_607, LongTermLineOfCredit=120_000, LongTermDebt=440_607) == 440_607
    # No line for the difference: the whole can be the same notes at their face value.
    assert _debt(LongTermNotesPayable=320_607, LongTermDebt=440_607) == 320_607


def test_a_whole_debt_half_as_large_again_is_not_the_face_value():
    # AMN Healthcare 2023, without its credit line.
    assert _debt(LongTermNotesPayable=844_688, LongTermDebt=1_304_688) == 1_304_688
    # What is borrowed for a short time is no part of a long-term debt, whole or not.
    assert _debt(LongTermNotesPayable=844_688, ShortTermBorrowings=50_000, LongTermDebt=1_400_000) == 1_450_000
    # Wheels Up 2023: the filer names the difference as the discount. And a whole above all the filer owes is a mistake.
    now = {"LongTermDebtNoncurrent": 235_074, "LongTermDebtCurrent": 23_998}
    assert _debt(**now, LongTermDebt=615_331, DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet=356_259) == 259_072
    assert _debt(**now, LongTermDebt=615_331, Assets=600_000, Liabilities=500_000) == 259_072


def test_a_table_of_payments_with_the_interest_in_it_is_not_the_debt():
    # Willis Towers Watson 2016 (its long-term line 657 m lower): the years add up to the whole, the first year is more than the current
    # line, and the whole is more than all that is owed beyond the year.
    years = dict(zip(facts.MATURITIES, (636_000, 641_000, 391_000, 109_000, 1_032_000, 2_134_000)))
    sheet = {"LongTermDebtNoncurrent": 2_700_000, "DebtCurrent": 508_000, "LongTermDebtCurrent": 508_000,
             "LongTermDebt": 4_943_000}
    assert _debt(**sheet, **years, LiabilitiesNoncurrent=4_149_000) == 3_208_000
    # A first year that is the current line itself has no interest in it: then the years are the debt.
    years[facts.MATURITIES[0]], years[facts.MATURITIES[5]] = 508_000, 2_262_000
    assert _debt(**sheet, **years, LiabilitiesNoncurrent=4_149_000) == 4_943_000


def test_a_credit_line_is_not_added_to_the_whole_that_has_it():
    # Simpson 2022: a term loan and a credit line of 554.5 m. Near the whole line, it can be the most of it.
    assert _debt(LongTermDebt=600_000, LongTermLineOfCredit=554_539) == 600_000
    assert _debt(LongTermDebt=433_125, LongTermLineOfCredit=554_539) == 433_125
    assert _debt(LongTermDebt=22_500, LongTermLineOfCredit=554_539) == 577_039


def test_a_later_report_without_the_note_keeps_the_whole_debt():
    """The 10-K's note has the whole; the next 10-Q repeats the balance sheet of the year end and not the note."""
    year = {"end": "2025-12-31", "accn": "K25", "filed": "2026-02-20", "form": "10-K", "fp": "FY"}
    again = {"end": "2025-12-31", "accn": "Q26", "filed": "2026-05-05"}

    def total(repeated):
        rows = _rows({"Assets": [_at(9_000_000, **year), _at(9_000_000, **again)],
                      "LongTermNotesPayable": [_at(844_688, **year), _at(repeated, **again)],
                      "LongTermDebt": [_at(1_304_688, **year)]})
        return [_value(rows, kind, "2025-12-31") for kind in ("annual", "quarterly")]
    assert total(844_688) == [1_304_688, 1_304_688]
    # Restated in the 10-Q: the whole beside the old line is not the whole of the new one.
    assert total(700_000) == [1_304_688, 700_000]


def test_a_year_with_an_added_credit_line_still_judges_the_quarter_after_it():
    # #2857 beside this rule (Optimum Communications 2017): the year names its debt in full, so one note issue that a
    # later quarter tags alone is unknown and never the whole.
    year = {"end": "2025-12-31", "accn": "K25", "filed": "2026-02-20", "form": "10-K", "fp": "FY"}
    rows = _rows({"Assets": [_at(9_000_000, **year), _at(9_000_000)], "LongTermNotesPayable": [_at(100_000, **year)],
                  "LongTermLineOfCredit": [_at(900_000, **year)], "SeniorNotes": [_at(100_000)]})
    assert _value(rows, "annual", "2025-12-31") == 1_000_000
    assert _value(rows) is None


def test_a_combined_line_that_holds_the_deposits_is_not_the_debt():
    # Medallion 2025: 2,404 m, of which its customers deposited 2,084 m.
    lines = {"LongTermDebt": 215_987, "ShortTermBorrowings": 95_250, "DebtLongtermAndShorttermCombinedAmount": 2_403_916}
    assert _debt(**lines, Deposits=2_084_265) == 311_237
    assert _debt(**lines, Deposits=900_000) == 2_403_916                 # GS: its combined line is its own debt
