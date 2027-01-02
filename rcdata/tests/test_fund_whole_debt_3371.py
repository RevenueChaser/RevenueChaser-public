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


def test_a_credit_line_above_what_is_owed_beyond_the_year_is_the_limit():
    # Applied Materials 2010: 1 bn that it may borrow, and 519 m owed beyond the year.
    sheet = {"Assets": 10_943_000, "Liabilities": 3_407_000, "LiabilitiesCurrent": 2_888_000, "LongTermDebtNoncurrent": 204_000}
    assert _debt(**sheet, LongTermLineOfCredit=1_000_000) == 204_000
    assert _debt(**sheet, LongTermLineOfCredit=300_000) == 504_000
    # Autoliv 2011 tags the noncurrent liabilities themselves. A line that fits there alone, and not beside the notes, is no
    # second debt either.
    sheet = {"Assets": 6_117_300, "Liabilities": 2_783_900, "LiabilitiesNoncurrent": 682_400}
    for line, notes, debt in ((1_400_000, 364_000, 364_000), (500_000, 364_000, 364_000), (500_000, 164_000, 664_000)):
        assert _debt(**sheet, LongTermDebtNoncurrent=notes, LongTermLineOfCredit=line) == debt


def test_a_credit_line_that_holds_the_whole_debt_is_not_added_to_it():
    # Simpson Manufacturing 2022: the term loan of 438.75 m is in the line of 660 m; 820.5 m are owed beyond the year.
    sheet = {"Assets": 2_504_258, "Liabilities": 1_166_703, "LiabilitiesCurrent": 346_166, "LongTermDebtCurrent": 22_500}
    assert _debt(**sheet, LongTermDebt=438_750, LongTermLineOfCredit=660_164) == 438_750
    # Ironwood 2025: the whole is the convertible notes due within the year, so the line beyond it is another debt.
    sheet = {"Assets": 342_946, "Liabilities": 651_108, "LiabilitiesCurrent": 232_525, "ConvertibleDebtCurrent": 199_332}
    assert _debt(**sheet, LongTermDebt=199_332, LongTermLineOfCredit=385_000) == 584_332


def test_a_credit_line_first_reported_as_0_had_another_name():
    # Balchem 2017: the next 10-K moves the loan from the long-term debt to the credit line, and the first one says 0 there.
    def year(accn, filed, **lines):
        return {tag: _at(val, "2017-12-31", accn, filed, "10-K", "FY") for tag, val in lines.items()}
    first = year("K17", "2018-03-01", Assets=963_636, Liabilities=346_755, LongTermDebtCurrent=35_000,
                 LongTermDebtNoncurrent=183_964, LongTermLineOfCredit=0)
    then = year("K18", "2019-03-01", LongTermDebtNoncurrent=0, LongTermLineOfCredit=183_964)
    tags = {tag: [lines[tag] for lines in (first, then) if tag in lines] for tag in first}
    assert _value(_rows(tags), "annual", "2017-12-31") == 218_964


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


def test_a_discount_the_filer_names_is_found_beside_a_current_portion_or_a_fee():
    # Dragonfly Energy 2025: the 10-Q repeats the year end without its current portion, which the gap has beside the discount.
    year = {"end": "2025-12-31", "accn": "K25", "filed": "2026-02-20", "form": "10-K", "fp": "FY"}
    again = {"end": "2025-12-31", "accn": "Q26", "filed": "2026-05-05"}

    def quarter(discount):
        return _value(_rows({
            "Assets": [_at(86_549, **year), _at(86_549, **again)], "LongTermDebtCurrent": [_at(433, **year)],
            "LongTermNotesPayable": [_at(9_212, **year), _at(9_212, **again)], "LongTermDebt": [_at(19_344, **year)],
            "DebtInstrumentUnamortizedDiscount": [_at(discount, **year)]}), day="2025-12-31")
    assert (quarter(9_699), quarter(5_000)) == (9_212, 19_344)
    # Spruce Biosciences 2026: 6.5 m and its discount are the 16.6 m it borrowed; the whole has a last fee on top.
    lines = {"LongTermDebtNoncurrent": 5_464, "LongTermDebtCurrent": 1_000, "LongTermDebt": 20_409,
             "DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet": 10_136}
    assert _debt(**lines, DebtInstrumentCarryingAmount=16_600) == 6_464
    assert _debt(**lines, DebtInstrumentCarryingAmount=12_000) == 20_409
    # Helios 2023: the face value is one loan's, and the credit line that is the gap stands on the sheet.
    assert _debt(LongTermDebtNoncurrent=300_000, LongTermDebtCurrent=21_500, LongTermDebt=525_400,
                 DebtInstrumentCarryingAmount=322_300, DebtInstrumentUnamortizedDiscount=800,
                 LongTermLineOfCredit=203_900) == 525_400


def test_a_line_the_whole_debt_has_already_is_not_counted_again():
    # Westport 2020: the gap is the current portion, which ``DebtCurrent`` holds.
    lines = {"LongTermDebtAndCapitalLeaseObligations": 45_651, "DebtCurrent": 39_747, "ShortTermBorrowings": 23_445,
             "LongTermDebtAndCapitalLeaseObligationsCurrent": 16_302}
    assert (_debt(**lines, LongTermDebt=101_440), _debt(**lines, LongTermDebt=140_000)) == (85_398, 140_000)
    # Snail 2022: its whole is its combined line, with the short-term borrowings in it.
    lines = {"LongTermDebtNoncurrent": 2_825, "LongTermDebtCurrent": 79, "ShortTermBorrowings": 6_667, "LongTermDebt": 18_571}
    assert (_debt(**lines, DebtLongtermAndShorttermCombinedAmount=18_571), _debt(**lines)) == (18_571, 25_238)


def test_a_figure_of_another_day_under_this_one_is_not_read():
    """A later 10-Q gives the day a larger figure that the 10-K, before and after it, does not."""
    def total(**tags):
        rows = _rows({tag: [_at(val, accn=accn, filed=filed, form=form, fp=fp, end="2025-12-31")
                            for val, accn, filed, form, fp in found] for tag, found in tags.items()})
        return _value(rows, day="2025-12-31")
    k25, q26, k26 = ("K25", "2026-02-20", "10-K", "FY"), ("Q26", "2026-05-05", "10-Q", "Q1"), ("K26", "2027-02-20", "10-K", "FY")
    sheet = {"Assets": [(900_000, *r) for r in (k25, q26, k26)], "LongTermDebtCurrent": [(4_450, *r) for r in (k25, q26, k26)],
             "LongTermDebtNoncurrent": [(244_504, *r) for r in (k25, q26, k26)]}
    # Columbus McKinnon 2021: the whole of after its takeover. EVI 2022: the limit drawn in another year.
    assert total(**sheet, LongTermDebt=[(248_954, *k25), (545_000, *q26), (248_954, *k26)]) == 248_954
    assert total(**sheet, LongTermDebt=[(545_000, *r) for r in (k25, q26, k26)]) == 545_000
    notes = {"Assets": sheet["Assets"], "LongTermDebtNoncurrent": [(27_840, *r) for r in (k25, q26)]}
    assert total(**notes, LongTermLineOfCredit=[(28_000, *k25), (35_000, *q26)]) == 27_840
    assert total(**notes, LongTermLineOfCredit=[(35_000, *k25), (35_000, *q26)]) == 62_840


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
