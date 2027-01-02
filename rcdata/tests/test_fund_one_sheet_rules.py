"""Extraction rules counted on the SEC facts of 7,223 filers (25 Dec 2026). Every test holds the case the rule must
leave alone beside the one it changes: alone, such a case passes on the merge-base too."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

M = 1_000_000


def _rows(tags: dict[str, list[dict]], taxonomy: str = "us-gaap", cik: str = "5") -> dict[tuple, dict]:
    body = {"cik": 5, "entityName": "X", "facts": {taxonomy: {t: {"units": {"USD": found}} for t, found in tags.items()}}}
    return {(r["field"], r["period_type"], str(r["period_end"])): r for r in facts.fact_rows(body, cik)[0]}


def _year(val, year, accn=None, start=None, filed=None):
    """A figure of the 10-K for ``year``: a flow of the year unless ``start`` is None for a balance (``_at``)."""
    return fx._fact(val, f"{year}-12-31", accn or f"K{year}", filed or f"{year + 1}-02-20", "10-K", "FY", year,
                    start or f"{year}-01-01")


def _at(val, end, accn, filed, form="10-Q", fp="Q1"):
    return fx._fact(val, end, accn, filed, form, fp, int(filed[:4]))


# ── #2857: a quarter's debt beside the yearly balance sheet ─────────────────────────────────────────────────────

def _borrower(quarter_notes: float) -> dict[tuple, dict]:
    year, may, nov = ("K26", "2026-06-20", "10-K", "FY"), "2026-05-31", "2026-11-30"
    q4, q2 = ("Q26", "2026-06-21", "10-Q", "Q4"), ("Q27", "2026-12-15", "10-Q", "Q2")
    return _rows({"Assets": [_at(9_000, may, *year), _at(9_000, may, *q4), _at(9_500, nov, *q2)],
                  "LongTermNotesPayable": [_at(1_223, may, *year)], "DebtCurrent": [_at(72, may, *year)],
                  "SeniorNotes": [_at(quarter_notes, nov, *q2)]})


def test_a_quarters_lone_note_issue_is_not_the_debt_and_the_year_ends_quarter_takes_the_years():
    # ORCL: notes of 9.95 bn on 30 Nov 2026 beside 129.5 bn on 31 May, whose own quarter named no debt at all.
    rows = _borrower(100)
    assert ("total_debt", "quarterly", "2026-11-30") not in rows
    may = rows[("total_debt", "quarterly", "2026-05-31")]
    assert (may["value"], may["fiscal_year"], may["accn"]) == (1_295, None, "K26")
    assert rows[("total_debt", "annual", "2026-05-31")]["value"] == 1_295
    assert all("fallback" not in r for r in rows.values())
    # A fall to 0.6 of the year's can be a paydown: it stays.
    assert _borrower(777)[("total_debt", "quarterly", "2026-11-30")]["value"] == 777


def test_a_year_end_quarters_larger_total_is_the_years_too():
    # Host Hotels 2025: the 10-K tags one long-term line of 1,274 m; the quarter's own whole line says 5,077 m.
    def totals(whole, before=None):
        year, q4, day = ("K25", "2026-02-20", "10-K", "FY"), ("Q26", "2026-05-05", "10-Q", "Q1"), "2025-12-31"
        last = [_at(before, "2024-12-31", "K24", "2025-02-20", "10-K", "FY")] if before else []
        rows = _rows({"Assets": [_at(13_000, day, *year), _at(13_000, day, *q4), *({**f, "val": 12_000} for f in last)],
                      "LongTermDebt": [_at(1_274, day, *year), *last], "SeniorNotes": [_at(whole, day, *q4)]})
        found = [rows[("total_debt", kind, day)] for kind in ("quarterly", "annual")]
        assert [r["fiscal_year"] for r in found] == [None, 2025]
        return [r["value"] for r in found]
    assert totals(5_077) == [5_077, 5_077]
    assert totals(900) == [1_274, 1_274]
    assert totals(1_350) == [1_350, 1_274], "a few per cent more are the discount or the fees, not another line"
    # #2978: twice as much a year before is no reason to serve the smaller of the two totals of this day.
    assert totals(5_077, before=11_000) == [5_077, 5_077]


def test_one_debt_that_moved_to_the_current_line_is_counted_once():
    # Selectis Health, 31 December 2015: 35,815,772 as other long-term debt in one 10-Q, as current debt in the next.
    def debt(current, accn="Q26B", filed="2026-08-05", line="OtherLongTermDebtNoncurrent"):
        first, day = ("Q26A", "2026-05-05"), "2025-12-31"
        return _rows({"Assets": [_at(900, day, accn, filed)], line: [_at(358, day, *first)],
                      "DebtCurrent": [_at(current, day, accn, filed)]})[("total_debt", "quarterly", day)]["value"]
    assert debt(358) == debt(358, line="LongTermDebtNoncurrent") == 358
    assert debt(357) == 715
    assert debt(358, "Q26A", "2026-05-05") == 716, "one report that names both lines has two debts"


@pytest.mark.parametrize("line, beside, both", [
    ("LongTermDebtCurrent", {"LongTermDebtNoncurrent": 100}, 500),     # eBay, Accuray: the current line named twice
    ("LongTermDebt", {}, 400)])                                       # all of the debt is due within the year
def test_two_names_of_one_amount_are_one_debt(line, beside, both):
    def debt(short):
        at = lambda val: [_at(val, "2026-03-31", "Q26", "2026-05-05")]
        tags = {"Assets": at(9_000), line: at(400), "ShortTermBorrowings": at(short), **{t: at(v) for t, v in beside.items()}}
        return _rows(tags)[("total_debt", "quarterly", "2026-03-31")]["value"]
    assert (debt(400), debt(399)) == (both, both + 399)


def test_a_year_a_later_report_names_less_debt_of_still_takes_the_quarters_whole():
    # GEE Group, 30 Sep 2017: 60.9 m in the 10-K and in every 10-Q; the next 10-K names 22.3 m of it for the same day.
    day, first, second = "2025-12-31", ("K25", "2026-02-20", "10-K", "FY"), ("K26", "2027-02-20", "10-K", "FY")
    rows = _rows({"Assets": [_at(13_000, day, *first), _at(13_000, day, *second), _at(13_000, day, "Q26", "2026-05-05")],
                  "LongTermDebt": [_at(2_000, day, *first), _at(1_000, day, *second)],
                  "SeniorNotes": [_at(2_000, day, "Q26", "2026-05-05")]})
    assert rows[("total_debt", "annual", day)]["value"] == rows[("total_debt", "quarterly", day)]["value"] == 2_000


def test_long_term_notes_and_loans_are_the_debt_where_no_mapped_line_is_and_never_a_banks_loans_given():
    """#3098. ORCL's 10-Q of 30 Nov 2026: 124,927 + 9,924 m; its 10-K names the same two lines with mapped tags."""
    def debt(**tags):
        got = _rows({t: [_at(v, "2026-11-30", "Q27", "2026-12-15", "10-Q", "Q2")]
                     for t, v in {"Assets": 300_000, **tags}.items()}).get(("total_debt", "quarterly", "2026-11-30"))
        return got and got["value"]
    lines = {"LongTermNotesAndLoans": 124_927, "NotesPayableCurrent": 9_924}
    assert debt(**lines, SeniorNotes=9_951) == 134_851                       # one note issue is not the whole
    # SWBI, 31 Oct 2019: the part due within the year stands in the tag's own current half.
    assert debt(LongTermNotesAndLoans=127_796, NotesAndLoansPayableCurrent=75_000) == 202_796
    assert debt(LongTermNotesAndLoans=526_771, NotesAndLoansPayableCurrent=45_569,
                ShortTermBorrowings=0) == 572_340                            # WWD, 30 Sep 2009
    # FatPipe, 31 Mar 2025: the larger current line holds the smaller ones. Below them it is not read, nor beside one
    # with the wrong sign.
    assert debt(LongTermNotesAndLoans=46_423, NotesAndLoansPayableCurrent=4_634, LongTermDebtCurrent=3_298,
                ShortTermBorrowings=137) == 51_057
    assert debt(LongTermNotesAndLoans=46_423, NotesAndLoansPayableCurrent=4_634, ShortTermBorrowings=5_000) == 51_423
    assert debt(LongTermNotesAndLoans=1_362, NotesAndLoansPayableCurrent=1_796, DebtCurrent=-668) == 694
    # CAAS, 31 Dec 2019: beside another long-term line it is the bank loan that is counted already.
    assert debt(OtherLongTermDebtNoncurrent=4_950, ShortTermBankLoansAndNotesPayable=46_636,
                NotesAndLoansPayableCurrent=46_636) == 51_586
    assert debt(**lines, SeniorNotes=130_000) == 130_000                     # a whole line above it is
    assert debt(**lines, LongTermDebtNoncurrent=120_000) == 120_000          # a mapped line answers first
    assert debt(LongTermNotesAndLoans=1_148, Deposits=1_600) is None         # PEBK: its customers' loans
    assert debt(LongTermNotesAndLoans=1_148, Deposits=1_600, SeniorNotes=15) == 15


# ── #2853: IFRS ``Borrowings`` holds the short-term ones ────────────────────────────────────────────────────────

def test_ifrs_borrowings_and_short_term_borrowings_are_never_added():
    def debt(whole, short):
        one = lambda val: [_at(val, "2021-12-31", "F21", "2022-04-20", "20-F", "FY")]
        return _rows({"Assets": one(583_008), "Borrowings": one(whole), "ShorttermBorrowings": one(short)},
                     "ifrs-full")[("total_debt", "annual", "2021-12-31")]["value"]
    assert debt(5_000, 5_014) == 5_014                                         # DLO: one loan tagged twice
    assert debt(28_729, 682) == 28_729                                         # Novartis: the short part of the whole


# ── #3119, #3154: a debt line left out or counted twice, proven by the filer's own figures ──────────────────────

LOANS, SHORT, PORTION = "LongtermBorrowings", "ShorttermBorrowings", "CurrentPortionOfLongtermBorrowings"
BONDS = "NoncurrentPortionOfNoncurrentBondsIssued"
BONDS_NOW = "CurrentBondsIssuedAndCurrentPortionOfNoncurrentBondsIssued"
FINANCING, LEASES = "LiabilitiesArisingFromFinancingActivities", "LeaseLiabilities"
# NTR 2025: the current portion is neither in the long-term nor in the short-term line.
NUTRIEN = {LOANS: 9_350, SHORT: 873, PORTION: 513, "Borrowings": 9_863, LEASES: 1_283, FINANCING: 12_019}


def _debt(taxonomy: str, lines: dict[str, float]) -> float:
    one = lambda val: [_at(val, "2024-12-31", "F24", "2025-04-20", "20-F", "FY")]
    return _rows({"Assets": one(9_000_000), **{tag: one(val) for tag, val in lines.items()}},
                 taxonomy)[("total_debt", "annual", "2024-12-31")]["value"]


@pytest.mark.parametrize("lines, debt", [
    # TSM 2024 (bn TWD x 1,000): the bonds and the current portion, which holds the bonds' own, close with the leases.
    ({LOANS: 31_824, PORTION: 59_858, BONDS: 926_604, BONDS_NOW: 57_148, LEASES: 31_804, FINANCING: 1_050_091},
     1_018_286),
    # TSM 2020: both current lines are 2,600; one of them is added, not two.
    ({LOANS: 1_968, SHORT: 88_559, PORTION: 2_600, BONDS: 254_105, BONDS_NOW: 2_600, LEASES: 22_389,
      FINANCING: 369_620}, 347_232),
    # TSM 2023: nothing closes, but 913,900 of bonds cannot be inside loans of 4,383.
    ({LOANS: 4_383, PORTION: 9_293, BONDS: 913_900, BONDS_NOW: 6_998, LEASES: 31_492, FINANCING: 986_359}, 927_576),
    (NUTRIEN, 10_736),
    # Eni 2016: no financing figure; the two lines served and the portion are its Borrowings.
    ({LOANS: 20_564, SHORT: 3_396, PORTION: 3_279, "Borrowings": 27_239}, 27_239),
    # RELX 2020: Borrowings = long-term + portion; the short-term line may be inside the portion and is not added.
    ({LOANS: 6_276, SHORT: 307, PORTION: 847, "Borrowings": 7_123}, 7_123),
    # Equinor 2018: the same, closing on the financing figure; its Borrowings is a smaller total of another note.
    ({LOANS: 23_264, SHORT: 1_322, PORTION: 2_463, "Borrowings": 24_212, LEASES: 432, FINANCING: 25_725}, 25_727),
    # SQM 2017: Borrowings is the short-term loans only, the bonds are above it.
    ({LOANS: 0, "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": 164, "Borrowings": 164,
      BONDS: 1_040}, 1_204),
    # TSM 2025: no financing figure; the current bonds are inside the portion, so it is debt.
    ({LOANS: 39_800, PORTION: 136_926, BONDS: 856_200, BONDS_NOW: 135_806, LEASES: 33_000}, 1_032_926),
    # ChipMOS 2025 and AUO 2017: Borrowings is the long-term loans, the short-term ones are a line of their own.
    ({LOANS: 9_870, SHORT: 2_706, PORTION: 2_895, "Borrowings": 12_765, LEASES: 1_000, FINANCING: 16_491}, 15_471),
    ({LOANS: 102_453, SHORT: 3_424, PORTION: 8_155, "Borrowings": 110_608, FINANCING: 114_871}, 114_032),
])
def test_ifrs_debt_lines_left_out_are_added_when_the_filers_figures_prove_them(lines, debt):
    assert _debt("ifrs-full", lines) == debt


@pytest.mark.parametrize("lines, debt", [
    # GSK 2018 and DEO June 2025: Borrowings is net of cash, the two lines are the debt.
    ({LOANS: 20_271, SHORT: 5_793, "Borrowings": 21_621, FINANCING: 25_902}, 26_064),
    ({LOANS: 20_820, SHORT: 2_928, "Borrowings": 21_854, LEASES: 653, FINANCING: 24_054}, 23_748),
    # ChipMOS with 2,000 of leases in a figure of 15,600: a portion counted twice (15,471) would fill their place.
    ({LOANS: 9_870, SHORT: 2_706, PORTION: 2_895, "Borrowings": 12_765, LEASES: 2_000, FINANCING: 15_600}, 12_765),
    # BRF 2024: the short-term line is the current portion.
    ({LOANS: 19_510, SHORT: 1_230, PORTION: 1_230, "Borrowings": 20_740}, 20_740),
    # The two lines are Borrowings already; a portion of 8 is inside the tolerance and proves nothing.
    ({LOANS: 60_000, SHORT: 36_267, PORTION: 8, "Borrowings": 96_270}, 96_267),
    # The portion may be inside the short-term line and nothing says it is not.
    ({LOANS: 4_160, SHORT: 12_190, PORTION: 1_750, "Borrowings": 5_910}, 16_350),
    # Bonds above the loans, but the sum would pass the filer's own figure: they overlap.
    ({LOANS: 500, BONDS: 700, FINANCING: 1_000}, 500),
    # Nouveau Monde 2020: the "portion" is the whole of its Borrowings.
    ({LOANS: 1_100, PORTION: 1_793, "Borrowings": 1_793}, 1_100),
    # Kamada June 2023: the "portion" is another payable (its first report tags the same amount as leases).
    ({LOANS: 10_741, SHORT: 4_444, PORTION: 25_077}, 15_185),
    # PLDT 2019: the two lines are Borrowings; the portion on top comes within 0.1 % of the financing figure by chance.
    ({LOANS: 172_834, SHORT: 19_722, PORTION: 19_722, "Borrowings": 192_556, FINANCING: 212_099}, 192_556),
    # The same with a current bond line of that size instead.
    ({LOANS: 172_834, SHORT: 19_722, BONDS_NOW: 19_722, "Borrowings": 192_556, FINANCING: 212_099}, 192_556),
    # A portion without a note and without current bonds inside it is not added to the bonds, nor one of another size.
    ({LOANS: 39_800, PORTION: 136_926, BONDS: 856_200}, 896_000),
    ({LOANS: 39_800, PORTION: 136_926, BONDS: 856_200, BONDS_NOW: 140_000}, 896_000),
    ({LOANS: 39_800, PORTION: 136_926, BONDS: 856_200, BONDS_NOW: 1_000}, 896_000),
    # A short-term line that may be inside the portion: so small that the financing figure does not tell, as large as
    # the leases that are the difference, or too large to be a line of its own.
    ({LOANS: 100_000, SHORT: 1_500, PORTION: 8_000, "Borrowings": 108_000, FINANCING: 110_000}, 108_000),
    ({LOANS: 100_000, SHORT: 3_500, PORTION: 8_000, "Borrowings": 108_000, LEASES: 4_000, FINANCING: 112_000}, 108_000),
    ({LOANS: 100_000, SHORT: 10_000, PORTION: 20_000, "Borrowings": 120_000, FINANCING: 125_000}, 120_000),
    # TNL 2024: the financing figure is far above the three loan lines, so it does not say which of them overlap.
    ({LOANS: 4_843, SHORT: 1_076, PORTION: 4_188, "Borrowings": 9_031, LEASES: 5_261, FINANCING: 24_662}, 9_031),
    # Kamada's payable beside a financing figure with room for it.
    ({LOANS: 10_741, SHORT: 4_444, PORTION: 25_077, FINANCING: 50_000}, 15_185),
    # The sum is Borrowings within the tolerance: the short-term line is not taken out for the portion.
    ({LOANS: 100_000, SHORT: 150, PORTION: 100, "Borrowings": 100_180}, 100_150),
    # RELX's lines without its Borrowings: a smaller short-term line alone does not show what it is part of.
    ({LOANS: 6_276, SHORT: 307, PORTION: 847}, 6_583),
])
def test_ifrs_debt_stays_where_nothing_proves_a_line_left_out(lines, debt):
    assert _debt("ifrs-full", NUTRIEN) == 10_736
    assert _debt("ifrs-full", lines) == debt


def test_borrowings_that_hold_the_leases_prove_no_portion_left_out_3363():
    lines = {LOANS: 10_500, SHORT: 1_500, PORTION: 1_500, "Borrowings": 13_500}
    assert _debt("ifrs-full", {**lines, LEASES: 1_500}) == 12_000      # the portion is the short-term line once more
    assert _debt("ifrs-full", lines) == 13_500                         # without leases the portion is the difference
    for stays, debt in (
            # A financing note 0.4 % above the debt and the leases, one a portion below the tolerance would "close",
            # and one that is smaller than the leases: none of them says that a line is missing.
            ({LOANS: 100_000, SHORT: 3_000, PORTION: 5_000, LEASES: 2_000, FINANCING: 105_400}, 103_000),
            ({LOANS: 100_000, SHORT: 5_000, PORTION: 60, FINANCING: 105_060}, 105_000),
            ({LOANS: 500, PORTION: 700, LEASES: 1_200, FINANCING: 1_000}, 500)):
        assert _debt("ifrs-full", stays) == debt


def test_a_bond_line_of_another_report_is_not_added_by_its_size():
    def debt(bonds_report):
        one = lambda val, *report: [_at(val, "2024-12-31", *(report or ("F24", "2025-04-20")), "20-F", "FY")]
        return _rows({"Assets": one(9_000), LOANS: one(100), BONDS: one(700, *bonds_report)},
                     "ifrs-full")[("total_debt", "annual", "2024-12-31")]["value"]
    assert debt(("F24", "2025-04-20")) == 800
    assert debt(("F25", "2026-04-20")) == 100


def test_a_current_portion_inside_both_us_gaap_lines_is_counted_once():
    def debt(combined, current=1_592.9, later=523.6, **more):
        return _debt("us-gaap", {"LongTermDebt": 1_024.2, "ShortTermBorrowings": 1_592.9, "DebtCurrent": current,
                                 "LongTermNotesAndLoans": later,
                                 "DebtLongtermAndShorttermCombinedAmount": combined, **more})
    twice = 1_024.2 + 1_592.9
    assert debt(2_116.5, LoansPayableCurrent=500.6) == 2_116.5                 # CSIQ 2021
    assert debt(2_116.5, later=700, LoansPayableCurrent=500.6) == twice        # the loan may be missing in combined
    assert debt(2_116.5) == debt(2_116.5, LoansPayableCurrent=300) == twice    # nothing proves an overlap
    assert debt(2_116.5, current=2_093.5, LoansPayableCurrent=500.6) == twice  # the short line lacks the portion
    assert debt(1_024.2, NotesPayableCurrent=1_592.9) == twice              # Snail, WMT: combined repeats the long line


# ── #3185: a tag one report puts on another line ────────────────────────────────────────────────────────────────

def test_the_figures_of_a_tag_on_another_line_are_not_read():
    spend = "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"
    old = ("K2024", "2025-05-12", "20-F", "FY")

    def served(accn):
        new = (accn, "2026-05-15", "20-F", "FY")
        rows = _rows({"Assets": [_at(124_408, "2023-12-31", *old), _at(145_230, "2024-12-31", *new)],
                      "Borrowings": [_at(13_045, "2023-12-31", *old), _at(5_006, "2023-12-31", *new)],
                      LOANS: [_at(126_381, "2024-12-31", *new)], SHORT: [_at(61_834, "2024-12-31", *new)],
                      spend: [_year(3_815, 2024, "K2024"), _year(40_087, 2024, accn, filed="2026-05-15")]}, "ifrs-full")
        # The list names tags, not reports: ADSE's purchases of property are read.
        assert rows[("capex", "annual", "2024-12-31")]["value"] == 40_087
        return {k[2]: r["value"] for k, r in rows.items() if k[:2] == ("total_debt", "annual")}
    assert served("0001213900-26-057891") == {"2023-12-31": 13_045}      # ADSE's: the earlier report's loan stays
    assert served("0001213900-26-000000") == {"2023-12-31": 5_006, "2024-12-31": 188_215}      # any other is read
    # The two reports are in euros and reals: the unit makes no difference (#3363).
    loans = [_at(13_045, "2023-12-31", *old), _at(5_006, "2023-12-31", "0001213900-26-057891", "2026-05-15", "20-F", "FY")]
    body = facts._drop_wrong_tags({"facts": {"ifrs-full": {"Borrowings": {"units": {u: loans for u in ("USD", "EUR", "BRL")}}}}})
    assert body["facts"]["ifrs-full"]["Borrowings"]["units"] == {u: loans[:1] for u in ("USD", "EUR", "BRL")}


def test_itub_keeps_the_capital_spending_of_its_earlier_report():
    spend = [_year(1_833, 2024, "K2024"), _year(46_811, 2024, "0001132597-26-000132", filed="2026-04-28")]
    rows = _rows({"PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": spend}, "ifrs-full")
    assert rows[("capex", "annual", "2024-12-31")]["value"] == 1_833


def test_income_taxes_filed_as_interest_are_not_read():
    paid = [_year(13_000, 2021, "K2021", filed="2022-03-31"), _year(4_037_000, 2021, "K2022", filed="2023-03-31"),
            _year(3_320_000, 2022, "K2022", filed="2023-03-31")]
    income: list[dict] = []

    def served(cik, kind="annual"):
        rows = _rows({"Assets": [_at(400_000_000, f"{y}-12-31", "K2022", "2023-03-31", "10-K", "FY") for y in (2021, 2022)],
                      "InterestPaidNet": paid, "NetIncomeLoss": income}, cik=cik)
        return {k[2]: r["value"] for k, r in rows.items() if k[:2] == ("interest_paid", kind)}
    assert served("1777921") == {"2021-12-31": 13_000}      # AvePoint's own interest of 2021 stays
    assert served("5") == {"2021-12-31": 4_037_000, "2022-12-31": 3_320_000}      # any other company's is read
    # Nor the 80,000 of the nine months before that 10-K, which left -67,000 for the last quarter, nor the taxes of a
    # first quarter. A quarter is served where the company has an income for it.
    nine, first = ("0001437749-21-026771", "2021-11-15", "10-Q", "Q3", 2021), ("Q122", "2022-05-16", "10-Q", "Q1", 2022)
    income += [fx._fact(5, "2021-03-31", *first, "2021-01-01"), fx._fact(15, "2021-09-30", *nine, "2021-01-01"),
               fx._fact(5, "2021-09-30", *nine, "2021-07-01"), _year(20, 2021, "K2021", filed="2022-03-31")]
    paid += [fx._fact(304_000, "2021-03-31", *first, "2021-01-01"), fx._fact(80_000, "2021-09-30", *nine, "2021-01-01")]
    assert served("1777921", "quarterly") == {}
    assert served("5", "quarterly") == {"2021-03-31": 304_000, "2021-12-31": 3_957_000}


# ── #2902: a balance a later report dates a year too early as well ──────────────────────────────────────────────

def test_a_later_reports_own_balance_under_an_older_day_does_not_replace_that_days_first_report():
    first, later = ("Q24", "2024-05-06"), ("Q25", "2025-05-07")
    year_end = [_at(5_000, "2023-12-31", "K23", "2024-02-20", "10-K", "FY"), _at(5_500, "2024-12-31", "K24", "2025-02-20", "10-K", "FY")]
    rows = _rows({"Assets": [*year_end, _at(5_100, "2024-03-31", *first), _at(5_600, "2025-03-31", *later)],
                  "LongTermDebtNoncurrent": [_at(1_258, "2024-03-31", *first), _at(1_000, "2025-03-31", *later)],
                  # EEFT: 294 is the balance of March 2025, tagged for March 2024 too.
                  "DebtCurrent": [_at(675, "2024-03-31", *first), _at(294, "2024-03-31", *later), _at(294, "2025-03-31", *later),
                                  # The 10-Q restates the balance before its own year: that column stays the newest report's.
                                  _at(400, "2024-12-31", "K24", "2025-02-20", "10-K", "FY"), _at(294, "2024-12-31", *later)]})
    assert rows[("debt_current", "quarterly", "2024-03-31")]["value"] == 675
    assert rows[("total_debt", "quarterly", "2024-03-31")]["value"] == 1_258 + 675
    assert rows[("debt_current", "quarterly", "2025-03-31")]["value"] == 294
    assert rows[("debt_current", "annual", "2024-12-31")]["value"] == 400


def test_a_restated_older_day_that_another_report_repeats_stays():
    def current(*more):
        return facts._drop_misdated_debt({"facts": {"us-gaap": {"DebtCurrent": {"units": {"USD": [
            _at(675, "2024-03-31", "Q24", "2024-05-06"), _at(294, "2024-03-31", "Q25", "2025-05-07"),
            _at(294, "2025-03-31", "Q25", "2025-05-07"), *more]}}}}})["facts"]["us-gaap"]["DebtCurrent"]["units"]["USD"]
    assert len(current()) == 2
    assert len(current(_at(294, "2024-03-31", "Q24A", "2024-08-01"))) == 4


# ── #2731: a year dated as its last quarter ─────────────────────────────────────────────────────────────────────

def _q(val, start, end, accn, filed, fp):
    return fx._fact(val, end, accn, filed, "10-Q", fp, 2025, start)


def test_a_year_the_10_k_dates_as_its_last_quarter_becomes_the_year():
    # LHX: the 10-K gives the year's figures the span of the fourth quarter; two of them it gives for the year as well.
    wrong = "2025-10-01"
    nine = {"Revenues": 16_217, "CostOfRevenue": 12_000, "OperatingIncomeLoss": 1_717, "NetIncomeLoss": 1_306}
    year = {"Revenues": 21_865, "CostOfRevenue": 16_240, "OperatingIncomeLoss": 2_110, "NetIncomeLoss": 1_606}
    tags = {t: [_q(v, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(year[t], 2025, start=wrong)]
            for t, v in nine.items()}
    without_twins = _rows({**tags, "Assets": [_at(41_195, "2025-12-31", "K2025", "2026-02-20", "10-K", "FY")]})
    for t in ("OperatingIncomeLoss", "NetIncomeLoss"):
        tags[t].append(_year(year[t], 2025))
    rows = _rows({**tags, "Assets": [_at(41_195, "2025-12-31", "K2025", "2026-02-20", "10-K", "FY")]})
    got = {f: (rows[(f, "annual", "2025-12-31")]["value"], rows[(f, "quarterly", "2025-12-31")]["value"])
           for f in ("revenue", "ebit", "net_income")}
    assert got == {"revenue": (21_865, 5_648), "ebit": (2_110, 393), "net_income": (1_606, 300)}
    assert str(rows[("revenue", "annual", "2025-12-31")]["period_start"]) == "2025-01-01"
    # GoHealth 2019: no figure of the short span is the year's own, so a large last quarter stays a quarter.
    assert without_twins[("revenue", "quarterly", "2025-12-31")]["value"] == 21_865
    assert ("revenue", "annual", "2025-12-31") not in without_twins


def test_the_next_10_k_does_not_make_the_whole_year_the_last_quarter_again():
    """#2978: the 10-K for 2026 gives 2025 the right dates, a little restated, so the misdated figure is one too many. The
    research cost of the same span is a quarter's: far from the year another report gives."""
    wrong, restated, research = "2025-10-01", 21_900, "ResearchAndDevelopmentExpense"
    ebit = [_q(1_717, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(2_110, 2025, start=wrong),
            _year(2_110, 2025)]
    rows = _rows({"OperatingIncomeLoss": ebit, "NetIncomeLoss": ebit,
                  "Revenues": [_q(16_217, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"),
                               _year(21_865, 2025, start=wrong), _year(restated, 2025, "K2026", filed="2027-02-20")],
                  research: [_year(110, 2025, start=wrong), _year(450, 2025, "K2026", filed="2027-02-20")]})
    assert rows[("revenue", "annual", "2025-12-31")]["value"] == restated
    assert rows[("revenue", "quarterly", "2025-12-31")]["value"] == 5_683
    assert rows[("rd_expense", "quarterly", "2025-12-31")]["value"] == 110


def test_a_span_without_a_value_beside_a_misdated_year_is_no_error():
    ebit = [_q(1_717, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(2_110, 2025, start="2025-10-01"),
            _year(2_110, 2025)]
    rows = _rows({"OperatingIncomeLoss": ebit, "NetIncomeLoss": ebit,
                  "ResearchAndDevelopmentExpense": [_year(None, 2025, start="2025-10-01"),
                                                    _year(450, 2025, "K2026", filed="2027-02-20")]})
    assert rows[("net_income", "annual", "2025-12-31")]["value"] == 2_110


def test_a_proxys_year_does_not_take_the_misdated_one_away():
    # The pay table of a proxy gives the year too, and no year is served from a proxy.
    ebit = [_q(1_717, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(2_110, 2025, start="2025-10-01"),
            _year(2_110, 2025)]
    rows = _rows({"OperatingIncomeLoss": ebit, "NetIncomeLoss": ebit,
                  "Revenues": [_q(16_217, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"),
                               _year(21_865, 2025, start="2025-10-01"),
                               {**_year(21_865, 2025, "P2026", filed="2026-04-01"), "form": "DEF 14A"}]})
    assert rows[("revenue", "annual", "2025-12-31")]["value"] == 21_865
    assert rows[("revenue", "quarterly", "2025-12-31")]["value"] == 5_648


def test_a_balance_of_an_impossible_day_is_no_error():
    rows = _rows({"Assets": [_at(5, "2025-02-30", "Q25", "2025-05-05"), _at(7, "2025-03-31", "Q25", "2025-05-05")]})
    assert rows[("total_assets", "quarterly", "2025-03-31")]["value"] == 7


def test_what_happened_only_in_the_last_quarter_is_no_proof_of_a_wrong_date():
    """#2978: a buyback and a dividend of the last quarter are also the year's. With nothing for the nine months before,
    the two say nothing of the dates."""
    late = {"PaymentsForRepurchaseOfCommonStock": 500, "PaymentsOfDividendsCommonStock": 200}
    tags = {t: [_year(v, 2025), _year(v, 2025, start="2025-10-01")] for t, v in late.items()}
    tags["Revenues"] = [_q(900, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(1_200, 2025)]
    rows = _rows(tags)
    assert rows[("share_repurchases", "quarterly", "2025-12-31")]["value"] == 500
    assert rows[("revenue", "quarterly", "2025-12-31")]["value"] == 300
    # The number of shares, the same in every span, has nine months of its own: it is no money and proves nothing.
    shares = [_q(10, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(10, 2025), _year(10, 2025, start="2025-10-01")]
    units = {**{t: {"units": {"USD": found}} for t, found in tags.items()},
             "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": shares}}}
    body = {"facts": {"us-gaap": units}}
    assert facts._date_the_year(body) is body


# ── #2992: a side line tagged as Revenues ───────────────────────────────────────────────────────────────────────

CONTRACT = "RevenueFromContractWithCustomerExcludingAssessedTax"


def _revenue(tags) -> dict[str, float]:
    rows = _rows(tags)
    return {end[:4]: r["value"] for (field, kind, end), r in rows.items() if (field, kind) == ("revenue", "annual")}


@pytest.mark.parametrize("lines", [
    {"GrossProfit": 86_054, "CostOfRevenue": 12_900},               # GAIA
    {"OperatingIncomeLoss": -5_046, "CostsAndExpenses": 104_000},   # KOPN's lines
])
def test_a_side_line_gives_its_place_to_the_revenue_and_the_older_years_stay(lines):
    old = {2016: 17_300, 2017: 28_300}
    # The next 10-K repeats the side line alone, the one after it restates it beside the revenue, without its costs.
    got = _revenue({"Revenues": [*(_year(v, y) for y, v in old.items()), _year(2_900, 2024), _year(4_500, 2025),
                                 _year(4_500, 2025, "K2026", filed="2027-02-20"),
                                 _year(4_600, 2025, "K2027", filed="2028-02-20")],
                    CONTRACT: [_year(98_954, 2025), _year(98_954, 2025, "K2027", filed="2028-02-20")],
                    **{t: [_year(v, 2025)] for t, v in lines.items()}})
    assert got == {"2016": 17_300, "2017": 28_300, "2024": 2_900, "2025": 98_954}


def test_the_last_quarter_is_not_the_revenue_of_a_year_less_nine_months_of_a_side_line():
    nine = {"Revenues": 3_300, CONTRACT: 73_500}      # the 10-Q has no line that says which of the two is the revenue
    rows = _rows({**{t: [_q(v, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(year, 2025)]
                     for (t, v), year in zip(nine.items(), (4_500, 98_954))},
                  "GrossProfit": [_year(86_054, 2025)], "CostOfRevenue": [_year(12_900, 2025)]})
    assert rows[("revenue", "quarterly", "2025-12-31")]["value"] == 98_954 - 73_500


def test_a_proven_revenue_and_a_quarter_larger_than_the_side_line_stay():
    # The next 10-K gives another contract figure beside the side line, and no line that proves it.
    tags = {"Revenues": [_year(4_500, 2025), _year(4_500, 2025, "K2026", filed="2027-02-20"),
                         _q(20_000, "2025-01-01", "2025-03-31", "Q1", "2025-05-06", "Q1")],
            CONTRACT: [_year(98_954, 2025), _year(50_000, 2025, "K2026", filed="2027-02-20"),
                       _q(22_000, "2025-01-01", "2025-03-31", "Q1", "2025-05-06", "Q1")],
            "GrossProfit": [_year(86_054, 2025)], "CostOfRevenue": [_year(12_900, 2025)]}
    rows = _rows(tags)
    assert rows[("revenue", "annual", "2025-12-31")]["value"] == 98_954
    # A quarter of 20,000 is no part of a side line of 4,500 a year.
    assert rows[("revenue", "quarterly", "2025-03-31")]["value"] == 20_000


WMB = {"OperatingIncomeLoss": 4_350, "CostsAndExpenses": 7_600}      # its own lines add up to Revenues, 11,950


@pytest.mark.parametrize("contract, lines, accn", [
    (14_899, WMB, None),
    (14_899, {**WMB, "GrossProfit": 5_000, "CostOfRevenue": 9_899}, None),          # both are proven: Revenues stays
    (14_899, {}, None),                                                             # nothing adds up
    (11_990, {"GrossProfit": 5_000, "CostOfRevenue": 6_990}, None),                 # 0.3 % apart: the same revenue
    (25_000, {"OperatingIncomeLoss": 9_000, "CostsAndExpenses": 16_000}, "8K"),     # WTRG: the merger partner's 8-K
])
def test_a_larger_contract_figure_alone_does_not_replace_revenues(contract, lines, accn):
    def revenue(contract, lines, accn=None):
        tags = {t: [_year(v, 2025, accn)] for t, v in {CONTRACT: contract, **lines}.items()}
        whole = [_year(v, y) for v, y in ((10_907, 2023), (10_503, 2024), (11_950, 2025))]
        return _revenue({"Revenues": whole, **tags})["2025"]
    assert revenue(contract, lines, accn) == 11_950
    assert revenue(98_954, {"GrossProfit": 86_054, "CostOfRevenue": 12_900}) == 98_954


def test_an_8k_with_both_revenue_tags_does_not_replace_a_revenue_the_annual_report_adds_up_to_3363():
    def revenue(form, own_lines=WMB):
        partner = {"Revenues": 11_950, CONTRACT: 25_000, "GrossProfit": 9_000, "CostOfRevenue": 16_000}
        tags = {t: [_year(v, 2025)] for t, v in {"Revenues": 11_950, **own_lines}.items()}
        for tag, value in partner.items():
            tags.setdefault(tag, []).append(fx._fact(value, "2025-12-31", "P", "2026-04-01", form, "FY", 2025, "2025-01-01"))
        return _revenue(tags)["2025"]
    assert revenue("8-K") == 11_950
    # Another yearly report of the filer itself still proves it, and so does an 8-K that nothing speaks against.
    assert revenue("10-K/A") == revenue("8-K", {}) == 25_000


# ── #3213: a contract figure that is a part of the revenue ──────────────────────────────────────────────────────

def _three_quarters(year, *values):
    ends = ("03-31", "06-30", "09-30")
    return [_q(v, f"{year}-{start}-01", f"{year}-{end}", f"Q{n}-{year}", f"{year}-{n * 3 + 2:02}-06", f"Q{n}")
            for n, (v, start, end) in enumerate(zip(values, ("01", "04", "07"), ends), 1)]


def _nine_months(year, value):
    return _q(value, f"{year}-01-01", f"{year}-09-30", f"Q3-{year}", f"{year}-11-06", "Q3")


def _by_period(tags) -> dict[tuple, float]:
    return {(kind, end): r["value"] for (field, kind, end), r in _rows(tags).items() if field == "revenue"}


# MELI: the contract tag has the longer series, so it was the year and the quarters; 2023 has both tags in every report.
PART = [_year(5_710, 2021), _year(7_450, 2022), *_three_quarters(2022, 1_700, 1_800, 1_900), _nine_months(2022, 5_400),
        _year(10_487, 2023), *_three_quarters(2023, 2_100, 2_500, 2_800), _nine_months(2023, 7_400)]
WHOLE = [_year(10_537, 2022), _year(15_107, 2023), *_three_quarters(2023, 3_200, 3_600, 4_000), _nine_months(2023, 10_800)]


def test_the_contracts_with_customers_give_their_place_to_the_revenue_from_the_first_year_that_has_it_throughout():
    got = _by_period({CONTRACT: PART, "Revenues": WHOLE})
    assert got[("annual", "2023-12-31")] == 15_107
    assert [got[("quarterly", f"2023-{d}")] for d in ("03-31", "06-30", "09-30", "12-31")] == [3_200, 3_600, 4_000, 4_307]
    # The quarters of 2022 have the contract tag alone: that year stays on it, or its last quarter mixes the two.
    assert (got[("annual", "2022-12-31")], got[("quarterly", "2022-12-31")]) == (7_450, 2_050)


@pytest.mark.parametrize("revenues", [
    [_year(10_537, 2022), _year(15_107, 2023)],                     # NTRS: only the 10-K has it
    [f for f in WHOLE if f["end"] != "2023-06-30"],                 # one quarter lacks it
    [*WHOLE[:2], *_three_quarters(2023, 3_200, 200, 4_000), _nine_months(2023, 10_800)],      # smaller in one quarter
])
def test_a_revenue_that_does_not_stand_beside_every_contract_figure_of_the_newest_year_changes_nothing(revenues):
    alone = _by_period({CONTRACT: PART})
    assert alone[("annual", "2023-12-31")] == 10_487 and alone[("quarterly", "2023-12-31")] == 3_087
    assert _by_period({CONTRACT: PART, "Revenues": revenues}) == alone


@pytest.mark.parametrize("profit,served", [(10_187, 10_487), (14_807, 15_107), (9_000, 15_107)])
def test_the_income_statement_says_which_of_the_two_is_the_revenue(profit, served):
    # Robot Consulting: 1,228.7 as Revenues, 611.7 as contracts; its gross profit and cost add up to the second.
    statement = {"GrossProfit": [_year(profit, 2023)], "CostOfRevenue": [_year(300, 2023)]}
    assert _by_period({CONTRACT: PART, "Revenues": WHOLE, **statement})[("annual", "2023-12-31")] == served


def test_a_filer_read_from_revenues_already_gets_no_quarter_from_the_contract_tag():
    # Pfizer: once equal to Revenues, the contract tag filled older quarters, one of them a year less a restated part.
    revenues = [*WHOLE, *_three_quarters(2022, 2_200, 2_600, 2_700), _nine_months(2022, 7_500), _year(9_000, 2020), _year(8_000, 2021)]
    contract = [f for f in PART if f["end"] > "2022-12-31"] + [
        _year(5_710, 2021), *_three_quarters(2021, 1_300, 1_400, 1_500), _nine_months(2021, 4_200)]
    assert _by_period({CONTRACT: contract, "Revenues": revenues}) == _by_period({"Revenues": revenues})


def test_a_filer_whose_quarters_are_right_gets_only_its_years_replaced():
    # Lyft: its quarters were read from Revenues. Equal quarters let the contract tag fill older ones, still a part.
    quarters = [*_three_quarters(2022, 2_200, 2_600, 2_700), _nine_months(2022, 7_500)]
    contract = [*PART[:2], *_three_quarters(2021, 1_300, 1_400, 1_500), _nine_months(2021, 4_200), *PART[6:]]
    got = _by_period({CONTRACT: contract, "Revenues": [*WHOLE, *quarters]})
    assert (got[("annual", "2022-12-31")], got[("annual", "2023-12-31")]) == (10_537, 15_107)
    assert got[("quarterly", "2022-12-31")] == 3_037 and not any(k == ("quarterly", "2021-12-31") for k in got)


def test_a_smaller_quarter_only_the_cumulative_figures_give_counts_as_smaller():
    # The first quarter is equal under both tags; the second and third are differences of the cumulative figures.
    def cumulative(year, *values):
        return [_q(v, f"{year}-01-01", f"{year}-{end}", f"Q{n}-{year}", f"{year}-{n * 3 + 2:02}-06", f"Q{n}")
                for n, (v, end) in enumerate(zip(values, ("03-31", "06-30", "09-30")), 1)]
    contract = [_year(600, 2022), _year(700, 2023), _year(800, 2024), *_three_quarters(2022, 130, 140, 150),
                *cumulative(2023, 230, 350, 480), *cumulative(2024, 290, 390, 500)]
    revenues = [_year(1_000, 2023), _year(1_200, 2024), *cumulative(2023, 230, 470, 720), *cumulative(2024, 290, 590, 890)]
    got = _by_period({CONTRACT: contract, "Revenues": revenues})
    assert [got[("quarterly", f"2024-{d}")] for d in ("03-31", "06-30", "09-30", "12-31")] == [290, 300, 300, 310]


def test_a_smaller_year_is_no_smaller_quarter():
    # Bioceres: Revenues gives its years, and 6-Ks give the quarters under the contract tag alone. The last quarter would
    # be the whole year less nine months of the part.
    def six_k(year, *values):
        return [{**f, "form": "6-K"} for f in (*_three_quarters(year, *values), _nine_months(year, sum(values)))]
    contract = [_year(700, 2023), _year(800, 2024), *six_k(2023, 160, 170, 180), *six_k(2024, 190, 200, 200)]
    got = _by_period({CONTRACT: contract, "Revenues": [_year(900, 2022), _year(1_000, 2023), _year(1_200, 2024)]})
    assert (got[("annual", "2024-12-31")], got[("quarterly", "2024-12-31")]) == (1_200, 210)


def test_a_revenue_a_later_report_restated_does_not_come_back():
    # Cango: the 20-F for 2025 restates 2024 under the contract tag alone; Revenues has the figure of the year before.
    restated = [f for f in PART if f["end"] != "2023-12-31"] + [_year(9_900, 2023, accn="K2024", filed="2025-02-20")]
    assert _by_period({CONTRACT: restated, "Revenues": WHOLE})[("annual", "2023-12-31")] == 9_900


def test_a_bank_does_not_get_the_interest_it_pays_as_revenue():
    # BANC: Revenues is the interest income before the interest expense, plus the other income.
    lines = {"InterestAndDividendIncomeOperating": [_year(14_000, 2023)], "InterestIncomeExpenseNet": [_year(9_000, 2023)]}
    got = _by_period({CONTRACT: PART, "Revenues": WHOLE, **lines})
    assert got == _by_period({CONTRACT: PART}) and got[("annual", "2023-12-31")] == 10_487
    # Any other company has a little interest income too, and may pay more than it gets.
    lines = {"InterestAndDividendIncomeOperating": [_year(20, 2023)], "InterestIncomeExpenseNet": [_year(-300, 2023)]}
    assert _by_period({CONTRACT: PART, "Revenues": WHOLE, **lines})[("annual", "2023-12-31")] == 15_107


WITH_TAX = "RevenueFromContractWithCustomerIncludingAssessedTax"


@pytest.mark.parametrize("too_large, revenue, lines", [
    ("Revenues", CONTRACT, {"OperatingIncomeLoss": 11, "CostsAndExpenses": 4_690}),      # HAS: with the sales between its segments
    (CONTRACT, WITH_TAX, {"GrossProfit": 4_275, "CostOfGoodsAndServicesSold": 426}),      # TAP: the two tags are swapped
])
def test_a_figure_larger_than_the_revenue_gives_its_place_to_the_one_the_lines_prove_3213(too_large, revenue, lines):
    tags = {too_large: [_year(4_746, 2024), _year(5_366, 2025)], revenue: [_year(4_701, 2025)]}
    assert _revenue({**tags, **{t: [_year(v, 2025)] for t, v in lines.items()}})["2025"] == 4_701
    assert _revenue(tags)["2025"] == 5_366


def test_a_proven_revenue_stays_when_the_next_reports_swap_the_two_tags_3213():
    # Targa 2018: the first report tags the whole with the contract tag, the later ones with Revenues, and the last one
    # gives no gross profit any more.
    first, last = {"accn": "K2018", "filed": "2019-03-01"}, {"accn": "K2020", "filed": "2021-02-18"}
    tags = {"Revenues": [_year(9_351, 2018, **first), _year(10_484, 2018, **last), _year(8_260, 2020, **last)],
            CONTRACT: [_year(10_484, 2018, **first), _year(9_351, 2018, **last)],
            "GrossProfit": [_year(2_246, 2018, **first)], "CostOfGoodsAndServicesSold": [_year(8_238, 2018, **first)]}
    assert _revenue(tags)["2018"] == 10_484


def test_a_smaller_revenue_the_next_report_gives_up_again_is_another_basis_3213():
    # ICE: the 10-K for 2017 has the revenue less what is paid for the trades under the contract tag, and its profit and
    # costs add up to it. The next 10-K has the whole revenue under both tags, as the quarters have.
    first, last = {"accn": "K2017", "filed": "2018-02-07"}, {"accn": "K2018", "filed": "2019-02-07"}
    def moved():
        filer = {"facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}}}
        return facts._whole_revenue(filer) != filer
    lines = {"OperatingIncomeLoss": [_year(2_379, 2017, **first)], "OperatingExpenses": [_year(2_250, 2017, **first)]}
    tags = {"Revenues": [_year(5_834, 2017, **first), _year(5_843, 2017, **last), _year(6_276, 2018, **last)],
            CONTRACT: [_year(4_629, 2017, **first)], **lines}
    assert moved()
    tags[CONTRACT] += [_year(5_843, 2017, **last), _year(6_276, 2018, **last)]
    assert not moved()
    # The other way round the first proof stands: Plexus' next report has the smaller figure under both.
    tags["Revenues"][1] = _year(4_629, 2017, **last)
    tags[CONTRACT][1] = _year(4_629, 2017, **last)
    assert moved()


def test_a_shops_gross_profit_on_its_sales_alone_proves_nothing_against_its_total_revenue_3213():
    # Dillard's: 107 of service charges stand beside the sales its gross profit is made of.
    tags = {"Revenues": [_year(6_483, 2024), _year(6_590, 2025)], CONTRACT: [_year(6_483, 2025)]}
    assert _revenue({**tags, "GrossProfit": [_year(2_500, 2025)], "CostOfRevenue": [_year(3_983, 2025)]})["2025"] == 6_590


def test_the_fees_of_a_hotel_company_are_not_its_revenue_3213():
    # 5,000 of fees beside 20,000 of costs its hotels pay back; its operating expenses leave those costs out.
    tags = {"Revenues": [_year(24_000, 2024), _year(25_000, 2025)], CONTRACT: [_year(5_000, 2025)]}
    lines = {"GrossProfit": 5_000, "CostOfRevenue": 20_000, "OperatingIncomeLoss": 2_000, "OperatingExpenses": 3_000}
    assert _revenue({**tags, **{t: [_year(v, 2025)] for t, v in lines.items()}})["2025"] == 25_000


def test_a_tax_that_makes_the_other_tag_larger_is_no_proof_3213():
    # PriceSmart: only its years have the larger figure under this tag, so the last quarter would be mixed.
    got = _by_period({CONTRACT: PART, WITH_TAX: [_year(15_107, 2023)], "GrossProfit": [_year(5_107, 2023)],
                      "CostOfRevenue": [_year(10_000, 2023)]})
    assert (got[("annual", "2023-12-31")], got[("quarterly", "2023-12-31")]) == (10_487, 3_087)


@pytest.mark.parametrize("part, whole", [
    (CONTRACT, "RegulatedAndUnregulatedOperatingRevenue"),      # Sempra
    (WITH_TAX, "Revenues"),                                     # Capstone Energy Plus
])
def test_the_other_pairs_of_a_part_and_the_whole_revenue_3213(part, whole):
    got = _by_period({part: PART, whole: WHOLE})
    assert got[("annual", "2023-12-31")] == 15_107
    assert [got[("quarterly", f"2023-{d}")] for d in ("03-31", "06-30", "09-30", "12-31")] == [3_200, 3_600, 4_000, 4_307]


# ── #3120: a quarter tagged with another period's flow, or with the wrong sign ──────────────────────────────────

def _profit(*items, tag="NetIncomeLoss") -> dict[str, float]:
    rows = _rows({tag: list(items)})
    return {end: r["value"] for (field, kind, end), r in rows.items() if kind == "quarterly"}


def _half(first, second):
    """The first quarter and the first half of 2026, each from its own report."""
    return [_q(first, "2026-01-01", "2026-03-31", "Q1", "2026-05-06", "Q1"),
            _q(first + second, "2026-01-01", "2026-06-30", "Q2", "2026-08-06", "Q2")]


def test_a_quarter_that_a_later_report_gives_another_quarters_flow_keeps_its_own():
    # HRB: the report of July to September 2026 tags that quarter's loss for January to March as well.
    year = [_q(-241_123, "2025-07-01", "2025-12-31", "H1", "2026-02-03", "Q2"),
            _q(606_778, "2025-07-01", "2026-03-31", "Q3", "2026-05-06", "Q3"),
            _q(847_901, "2026-01-01", "2026-03-31", "Q3", "2026-05-06", "Q3")]
    loss = [_q(-188_478, s, e, "Q1", "2026-11-09", "Q1")
            for s, e in (("2026-01-01", "2026-03-31"), ("2026-07-01", "2026-09-30"))]
    got = _profit(*year, *loss)
    assert (got["2026-03-31"], got["2026-09-30"]) == (847_901, -188_478)
    # With no other report of the quarter, or one that knows nothing of it (Rekor's shell), the difference is served.
    nothing = _q(0, "2026-01-01", "2026-03-31", "Q3", "2026-05-06", "Q3")
    for reports in (year[:2], [*year[:2], nothing]):
        row = _rows({"NetIncomeLoss": [*reports, *loss]})[("net_income", "quarterly", "2026-03-31")]
        assert (row["value"], row["derived"], row["first_value"]) == (847_901, True, None)


def test_a_year_listed_in_reverse_gives_its_last_quarter_from_that_reports_own_figures():
    # Energy Focus: the 10-K for 2014 gives the last quarter of 2013 the first one's revenue. The next 10-K restates the
    # year for a sold business: less the old nine months it is below zero, and a hole would cut the older quarters off.
    spans = {"Q1": ("2013-01-01", "2013-03-31"), "Q2": ("2013-04-01", "2013-06-30"), "Q3": ("2013-07-01", "2013-09-30"),
             "Q4": ("2013-10-01", "2013-12-31")}
    own = [_q(v, *spans[q], q, f"2013-1{i}-01", q)
           for i, (q, v) in enumerate((("Q1", 4_458), ("Q2", 5_653), ("Q3", 4_827)))]
    table = [fx._fact(v, spans[q][1], "K2014", "2015-03-12", "10-K", "FY", 2014, spans[q][0])
             for q, v in (("Q3", 5_653), ("Q4", 4_458))]
    to_date = [_q(10_111, "2013-01-01", "2013-06-30", "Q2", "2013-11-01", "Q2"),
               _q(14_938, "2013-01-01", "2013-09-30", "Q3", "2013-12-01", "Q3")]
    years = [_year(21_533, 2013), _year(9_423, 2013, "K2015", filed="2016-03-10")]
    got = _profit(*own, *to_date, *table, *years, tag="Revenues")
    assert got == {"2013-03-31": 4_458, "2013-06-30": 5_653, "2013-09-30": 4_827, "2013-12-31": 6_595}


def test_the_years_flow_tagged_for_the_last_quarter_is_not_the_quarter():
    # TSCO: 1,096.1 m for the year and for 28 September to 27 December 2025.
    nine = _q(868_680, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3")
    year = _year(1_096_087, 2025)
    assert _profit(nine, year, _year(1_096_087, 2025, start="2025-10-01"))["2025-12-31"] == 227_407
    # Select Water 2016: a year of -1,043 after nine months of -285,359 is wrong itself. Pacira 2014: the year fits.
    for nine_months, year, quarter in ((-285_359, -1_043, -1_043), (-13_083, -5_165, 7_918)):
        assert _profit(_q(nine_months, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"), _year(year, 2025),
                       _year(year, 2025, start="2025-10-01"))["2025-12-31"] == quarter
    # AMSC's half year ending June 2024 holds the quarter's figure: there the cumulative one is the wrong one.
    assert _profit(_q(-11_111, "2026-01-01", "2026-03-31", "Q1", "2026-05-06", "Q1"),
                   *(_q(-2_524, s, "2026-06-30", "Q2", "2026-08-06", "Q2") for s in ("2026-01-01", "2026-04-01")),
                   )["2026-06-30"] == -2_524


def _second(value, accn="Q2", filed="2026-08-06"):
    return _q(value, "2026-04-01", "2026-06-30", accn, filed, "Q2")


def _loss_is_read():
    """UHAL: a loss of 36,968 tagged without its sign; the half year says it. Beside every case that must stay."""
    return _profit(*_half(105_598, -36_968), _second(36_968))["2026-06-30"] == -36_968


def test_a_sign_that_the_next_report_put_right_stays_right():
    # DOV: the reports of 2019 tag the tax below zero, those of 2020 above it, but none gives the first quarter again.
    right = [_second(51_654, "Q2B", "2027-07-22"),
             _q(84_267, "2026-01-01", "2026-06-30", "Q2B", "2027-07-22", "Q2")]
    assert _profit(*_half(-32_613, -51_654), _second(-51_654), *right)["2026-06-30"] == 51_654
    assert _loss_is_read()


@pytest.mark.parametrize("quarter, first, second, tag", [
    (3_100, 2_000, 9_876, "NetIncomeLoss"),                       # restated: no other period's figure
    (3_000, 3_000, 9_876, "NetIncomeLoss"),                       # equal, but round: 3 m twice is no proof
    (3_199, 3_199, 9_876, "NetIncomeLoss"),                       # Aptiv: four digits, each in its own report
    (95_123, 95_123, 98_765, "NetIncomeLoss"),                    # equal, and 4 % from the cumulative figures
    (43_751, 43_751, -20_000, "Revenues"),                        # Marwynn: a revenue is never below zero
    (114_193, 114_193, 0, "NetIncomeLoss"),                       # a shell: its cumulative figures say nothing
    (12_841, 12_841, 9_876, "DepreciationDepletionAndAmortization"),   # Oncotelic: the same charge each quarter
])
def test_a_quarter_that_only_differs_from_the_cumulative_figures_stays(quarter, first, second, tag):
    assert _profit(*_half(first, second), _second(quarter), tag=tag)["2026-06-30"] == quarter
    assert _loss_is_read()


def test_a_quarter_that_another_report_confirms_stays():
    twice = [_second(105_000), _second(105_598, "Q2B", "2027-08-06")]
    assert _profit(*_half(105_598, 9_876), *twice)["2026-06-30"] == 105_598
    assert _loss_is_read()


def test_the_quarters_own_report_is_no_copy_of_a_figure_filed_later():
    first = _q(105_598, "2026-01-01", "2026-03-31", "Q1", "2026-05-06", "Q1")
    half = _q(105_598 + 71_064, "2026-01-01", "2026-06-30", "Q2", "2026-08-06", "Q2")
    # The second quarter's own report repeats the first quarter: a copy, by five digits.
    copied, day = [first, half, _second(105_598)], ("quarterly", "2026-06-30")
    row = _rows({"NetIncomeLoss": copied})[("net_income", *day)]
    assert (row["value"], row["derived"], row["first_value"]) == (71_064, True, None)
    # Abundia: only the operating loss is a copy; the same report gives the figure as the net loss, so it is reported.
    row = _rows({"OperatingIncomeLoss": copied, "NetIncomeLoss": [first, half, _second(71_064)]})[("net_income", *day)]
    assert (row["value"], row["derived"], row["first_value"]) == (71_064, False, 71_064)
    # IOVA: it gives 91,935, and only a report of the next year gives the first quarter that figure too.
    later = _q(91_935, "2026-01-01", "2026-03-31", "Q1B", "2027-05-11", "Q1")
    assert _profit(first, half, _second(91_935), later)["2026-06-30"] == 91_935


def test_a_cost_below_zero_gets_its_sign_and_a_loss_written_both_ways_stays():
    # WidePoint: a share-based compensation of 202,584 tagged below zero.
    # The filed figure keeps its own rounding where the cumulative ones are a dollar off (Steven Madden).
    rows = _rows({"NetIncomeLoss": _half(1_000, 1_000), "ShareBasedCompensation": [*_half(105_598, 202_585),
                                                                                  _second(-202_584)]})
    assert rows[("share_based_compensation", "quarterly", "2026-06-30")]["value"] == 202_584
    # Creative Medical: its losses had no sign in the reports of 2022 and have one in those of 2023.
    both = [_q(-105_598, "2026-01-01", "2026-03-31", "Q1B", "2027-05-06", "Q1")]
    assert _profit(*_half(105_598, 36_968), *both, _second(-36_968, "Q2B", "2027-08-06"))["2026-06-30"] == -36_968


def test_a_loss_with_a_witness_keeps_its_sign():
    # Lightbridge: the nine months of ProfitLoss lack the sign; its NetIncomeLoss gives the quarter's loss.
    unsigned, day = [*_half(105_598, 36_968), _second(-36_968)], ("quarterly", "2026-06-30")
    rows = _rows({"ProfitLoss": unsigned, "NetIncomeLoss": [*_half(-105_598, -36_968), _second(-36_968)]})
    assert rows[("net_income_incl_minority", *day)]["value"] == -36_968
    assert _rows({"ProfitLoss": unsigned})[("net_income_incl_minority", *day)]["value"] == 36_968
    # TuHURA: a later report gives the quarter another profit, so nothing says that the first one was a loss.
    first = [*_half(105_598, -36_968), _second(36_968)]
    row = _rows({"NetIncomeLoss": [*first, _second(12_345, "Q2B", "2027-08-06")]})[("net_income", *day)]
    assert (row["value"], row["first_value"]) == (12_345, 36_968)
    # SCI: both reports lack the sign, each beside its own half year.
    restated = _q(105_598 - 40_123, "2026-01-01", "2026-06-30", "Q2B", "2027-08-06", "Q2")
    assert _profit(*first, restated, _second(40_123, "Q2B", "2027-08-06"))["2026-06-30"] == -40_123


def test_a_restated_year_gives_the_last_quarter_with_its_own_nine_months_and_the_quarters_report_goes_first():
    nine = [_q(1_981_000, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3"),
            _q(-3_547_000, "2025-01-01", "2025-09-30", "Q3B", "2027-10-30", "Q3")]
    years = [_year(-2_551_000, 2025), _year(-4_684_000, 2025, "K2026", filed="2027-02-20")]
    copy = [_q(3_269_100, s, e, "K2026", "2027-02-20", "Q4")
            for s, e in (("2025-10-01", "2025-12-31"), ("2026-07-01", "2026-09-30"))]
    # AMRC 2015: the restated year less the nine months of before would be -6,665,000.
    row = _rows({"NetIncomeLoss": [*nine, *years, *copy]})[("net_income", "quarterly", "2025-12-31")]
    assert (row["value"], row["first_value"]) == (-1_137_000, None)
    # Loop, and a first report: the 10-K of the year itself gives the quarter.
    own = _q(-4_100_000, "2025-10-01", "2025-12-31", "K2025", "2026-02-20", "Q4")
    row = _rows({"NetIncomeLoss": [*nine, *years, *copy, own]})[("net_income", "quarterly", "2025-12-31")]
    assert (row["value"], row["first_value"]) == (-4_100_000, -4_100_000)


def test_a_restated_quarter_of_nearly_the_same_days_is_not_another_quarter():
    # Motorola's third quarter of 2009, restated for a sold business and dated 1 July instead of 5 July by the 10-K.
    restated = [_q(28_971, s, e, a, d, "Q3") for s, e, a, d in (
        ("2026-04-05", "2026-07-03", "Q2A", "2026-11-02"), ("2026-04-01", "2026-06-30", "K", "2027-02-18"))]
    half = [_q(40_000, "2026-01-01", "2026-04-04", "Q1", "2026-05-06", "Q1"),
            _q(76_451, "2026-01-01", "2026-07-03", "Q2", "2026-08-06", "Q2")]
    assert _profit(*half, *restated)["2026-07-03"] == 28_971
    assert _loss_is_read()


def test_a_proxy_a_trailing_year_and_a_year_with_two_figures_do_not_speak_against_a_quarter():
    nine = _q(868_680, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3")
    last = _q(227_407, "2025-10-01", "2025-12-31", "Q3", "2026-10-30", "Q3")
    proxy = fx._fact(868_680 - 227_407, "2025-12-31", "P", "2026-04-01", "DEF 14A", None, 2025, "2025-01-01")
    trailing = _q(227_407, "2025-01-01", "2025-12-31", "Q3", "2026-10-30", "Q3")
    two = [_year(227_407, 2025), _year(1_500_000, 2025, "K2026", filed="2027-02-20")]
    for other in ([proxy], [trailing], two):
        assert _profit(nine, last, *other)["2025-12-31"] == 227_407
    # Nor does a proxy's figure of six or nine months; the same figure in a 10-Q/A does (#3363).
    for before, start, end, fp in (("2025-03-31", "2025-04-01", "2025-06-30", "Q2"),
                                   ("2025-06-30", "2025-07-01", "2025-09-30", "Q3")):
        quarter = [_q(868_680, "2025-01-01", before, "A", "2025-08-01", "Q1"),
                   _q(227_407, start, end, "B", "2026-10-30", fp)]
        for form, value in (("DEF 14A", 227_407), ("10-Q/A", -227_407)):
            part = fx._fact(868_680 - 227_407, end, "P", "2026-04-01", form, None, 2025, "2025-01-01")
            assert _profit(*quarter, part)[end] == value
    assert _loss_is_read()


# ── #3170: the rare cases of the two rules above ────────────────────────────────────────────────────────────────

NINE = _q(868_680, "2025-01-01", "2025-09-30", "Q3", "2025-10-30", "Q3")
WRONG_QUARTER = [NINE, _year(1_096_087, 2025), _year(1_096_087, 2025, start="2025-10-01")]      # TSCO: the year's figure


def test_a_quarter_is_put_right_with_the_figures_known_when_it_was_filed():
    # A pair of later reports, for July to December, gives 200,000 on another basis; it stands first in the answer.
    late = [_q(300_000, "2025-07-01", "2025-09-30", "L", "2028-10-30", "Q3"),
            _year(500_000, 2025, "KL", start="2025-07-01", filed="2028-12-30")]
    assert _profit(*late, *WRONG_QUARTER)["2025-12-31"] == 227_407


def test_a_restated_quarter_takes_no_figure_filed_years_later():
    nine = [_q(v, "2025-01-01", "2025-09-30", accn, filed, "Q3")
            for v, accn, filed in ((870_000, "Q3A", "2025-12-20"), (700_000, "Q9", "2030-10-30"))]
    assert _profit(*nine, *WRONG_QUARTER)["2025-12-31"] == 1_096_087 - 870_000


def test_a_computed_quarter_is_filed_only_under_a_tag_of_its_own_field():
    def row(tag):
        other = {tag: [_year(227_407, 2025, start="2025-10-01")]} if tag else {}
        found = _rows({"Revenues": WRONG_QUARTER, **other})[("revenue", "quarterly", "2025-12-31")]
        return found["value"], found["derived"], found["first_value"]
    assert row("CostOfRevenue") == row(None) == (227_407, True, None)      # a cost of the same size is chance
    assert row(CONTRACT) == (227_407, False, 227_407)


def test_a_computed_quarter_of_a_utilitys_regulated_revenue_is_derived_too():
    # ONE Gas (#3133): the whole revenue under a tag of its own, which the field's list of tags does not hold.
    before = _year(900_000, 2024)
    row = _rows({"RegulatedOperatingRevenue": [before, *WRONG_QUARTER], "Revenues": [before],
                 "OperatingIncomeLoss": [_year(9_000, 2025), _year(2_000, 2025, start="2025-10-01")]})[
                     ("revenue", "quarterly", "2025-12-31")]
    assert (row["value"], row["derived"], row["first_value"]) == (227_407, True, None)


def test_of_two_proven_revenues_each_report_keeps_its_own():
    # Flowserve 2018: the next 10-K restates the revenue and proves the new one too. The first report's stays the first.
    def report(revenue, gross, accn, filed):
        return {t: [_year(v, 2025, accn, filed=filed)] for t, v in (
            ("Revenues", 4_500), (CONTRACT, revenue), ("GrossProfit", gross), ("CostOfRevenue", 12_900))}
    first, second = report(98_954, 86_054, "K2025", "2026-02-20"), report(99_500, 86_600, "K2026", "2027-02-20")
    row = _rows({t: first[t] + second[t] for t in first})[("revenue", "annual", "2025-12-31")]
    assert (row["value"], row["first_value"]) == (99_500, 98_954)


# ── #2749: property income is not operating income ──────────────────────────────────────────────────────────────

def _owner(operating_income: dict[int, float], tag: str = "RealEstateInvestmentPropertyNet") -> dict[tuple, dict]:
    years = sorted(operating_income)
    flow = lambda val: [_year(val, y) for y in years]
    return _rows({"Revenues": flow(806 * M), "OperatingExpenses": flow(605 * M), "DepreciationAndAmortization": flow(295 * M),
                  "InterestExpense": flow(152 * M), "NetIncomeLoss": flow(100 * M),
                  "OperatingIncomeLoss": [_year(v * M, y) for y, v in operating_income.items()]
                  + [_q(140 * M, "2025-07-01", "2025-09-30", "Q3", "2025-10-30", "Q3")],
                  "Assets": [_at(6_000 * M, f"{y}-12-31", f"K{y}", f"{y + 1}-02-20", "10-K", "FY") for y in years],
                  tag: [_at(5_000 * M, f"{y}-12-31", f"K{y}", f"{y + 1}-02-20", "10-K", "FY") for y in years]})


def test_a_property_owners_income_before_depreciation_is_not_served_as_operating_income():
    ebit = lambda rows: {k[1:]: r["value"] / M for k, r in rows.items() if k[0] == "ebit"}
    # HIW: 545 of 806, where revenue less all costs is 201. Its 2023 figure was the real one, so it stays.
    assert ebit(_owner({2023: 201, 2024: 540, 2025: 545})) == {("annual", "2023-12-31"): 201}
    # One year with a sale gain is no property income (FRT), and neither is any of it at a filer that owns no property.
    assert ebit(_owner({2023: 201, 2024: 210, 2025: 545}))[("annual", "2025-12-31")] == 545
    assert ebit(_owner({2023: 201, 2024: 540, 2025: 545}, tag="Goodwill"))[("annual", "2025-12-31")] == 545


# ── #3187: a debt total above everything the filer owes ─────────────────────────────────────────────────────────

def _sheet(lines: dict[str, float], **balance: float) -> dict[tuple, dict]:
    day, report = "2026-08-31", ("Q26", "2026-10-08")
    return _rows({tag: [_at(val, day, *report)] for tag, val in {**balance, **lines}.items()})


@pytest.mark.parametrize("lines, debt", [
    # NEOGEN: its loans stand under the current debt too, at their face value.
    ({"LongTermDebtNoncurrent": 774.2, "LongTermDebtCurrent": 780}, 774.2),
    # The short-term line is the sum of the other two.
    ({"LongTermDebtNoncurrent": 400, "LongTermDebtCurrent": 200, "ShortTermBorrowings": 600}, 600),
    # Two lines that are no one debt: which of them is wrong is not known, so neither is served.
    ({"LongTermDebtNoncurrent": 774.2, "LongTermDebtCurrent": 600}, None),
    # RCT: the limit of its credit line, beside a small part of its debt. A long-term line of 0 is no total either.
    ({"LongTermDebtNoncurrent": 0, "LongTermDebtCurrent": 3_000, "ShortTermBorrowings": 4}, None),
    ({"LongTermDebtNoncurrent": 5_000, "LongTermDebtCurrent": 3}, None),
])
def test_debt_is_never_more_than_all_the_filer_owes(lines, debt):
    for balance in ({"Assets": 4_000, "Liabilities": 1_000}, {"Assets": 4_000, "StockholdersEquity": 3_000}):
        row = _sheet(lines, **balance).get(("total_debt", "quarterly", "2026-08-31"))
        assert (row and row["value"]) == debt, balance
        fits = _sheet({"LongTermDebtNoncurrent": 774.2, "LongTermDebtCurrent": 200}, **balance)
        assert fits[("total_debt", "quarterly", "2026-08-31")]["value"] == 974.2


@pytest.mark.parametrize("lines, due, debt", [
    ({"LongTermDebt": 1_005}, {"InYearThree": 5, "AfterYearFive": 1_000}, 1_005),                     # NXRT 2025
    ({"LongTermDebt": 1_005}, {"InYearThree": 5, "AfterYearFive": 900}, None),                        # not the same debt
    ({"LongTermDebt": 1_522}, {"InNextTwelveMonths": 22, "AfterYearFive": 1_500}, None),              # Focus Universal
    ({"LongTermDebt": 1_020}, {"InYearThree": 20, "AfterYearFive": 1_000}, None),                     # Harrow 2023: interest
    # The figure on the balance sheet goes before the face value of the same debt (NEOGEN).
    ({"LongTermDebtNoncurrent": 980, "LongTermDebtCurrent": 1_005}, {"AfterYearFive": 1_005}, 980),
])
def test_a_debt_at_face_value_stays_when_the_years_it_falls_due_add_up_to_it_3328(lines, due, debt):
    table = {f"LongTermDebtMaturitiesRepaymentsOfPrincipal{when}": val for when, val in due.items()}
    row = _sheet({**lines, **table}, Assets=1_200, Liabilities=1_000).get(("total_debt", "quarterly", "2026-08-31"))
    assert (row and row["value"]) == debt


def test_a_debt_that_is_too_large_is_unknown_and_never_reads_as_debt_free():
    # Invivyd: 1 bn it may borrow, beside liabilities of 60 m. The line stays on the record, so no board infers 0.
    from revenuechaser.module_fundamentals import debt
    rows = _sheet({"ConvertibleDebt": 1_000}, Assets=200, Liabilities=60)
    assert ("total_debt", "quarterly", "2026-08-31") not in rows
    rec = {field: r["value"] for (field, *_), r in rows.items()}
    assert rec["convertible_debt"] == 1_000 and not debt.debt_free(rec)


def test_a_part_of_a_real_debt_does_not_take_the_place_of_a_year_that_is_too_large():
    # InterGroup, 30 June 2024: mortgages of 225.7 m at face value beside all liabilities of 214.5 m. The quarter's facts
    # name one note of 2.4 m, and so do the next quarter's.
    year, q4, q1, day, later = ("K24", "2024-09-20", "10-K", "FY"), ("Q24", "2024-09-21"), ("Q25", "2024-11-14"), "2024-06-30", "2024-09-30"
    rows = _rows({"Assets": [_at(100, day, *year), _at(100, day, *q4), _at(100, later, *q1)],
                  "Liabilities": [_at(214.5, day, *year), _at(214.5, later, *q1)],
                  "LongTermDebt": [_at(225.7, day, *year)], "NotesPayable": [_at(2.4, day, *q4), _at(2.4, later, *q1)]})
    assert not [key for key in rows if key[0] == "total_debt"]
    assert all("withheld" not in r for r in rows.values())


def _next_year(owed=500, face=100, **flows) -> float | None:
    """The debt of a year that names one note of 2, after a year with a debt of ``face`` beside liabilities of 500."""
    before, now = ("2024-12-31", "K24", "2025-02-20", "10-K", "FY"), ("2025-12-31", "K25", "2026-02-20", "10-K", "FY")
    rows = _rows({"Assets": [_at(900, *before), _at(900, *now)], "Liabilities": [_at(500, *before), _at(owed, *now)],
                  "LongTermDebtNoncurrent": [_at(face, *before)], "NotesPayable": [_at(2, *now)],
                  **{tag: [_year(val, 2025)] for tag, val in flows.items()}})
    return rows.get(("total_debt", "annual", "2025-12-31"), {}).get("value")


def test_a_year_that_names_a_small_part_of_last_years_debt_is_unknown():
    # Veea 2025: one vendor's note of 1.8 m of 17.5 m. InterGroup 2026: last year's debt is itself above what it owes.
    assert _next_year() is None
    assert _next_year(face=700) is None
    assert _next_year(RepaymentsOfNotesPayable=50) is None


@pytest.mark.parametrize("proof", [
    {"RepaymentsOfLongTermDebt": 98},                                                       # LightPath 2026
    {"RepaymentsOfLongTermDebt": 60, "DebtConversionConvertedInstrumentAmount1": 40},      # a part became shares
    {"RepaymentsOfLongTermDebt": 60, "StockIssuedDuringPeriodValueConversionOfConvertibleSecurities": 40},   # TOMI 2020
    {"RepaymentsOfDebt": -98},                                                              # filed with a minus sign
    {"owed": 400},                                                                          # the liabilities fell with it
    {"face": 3},                                                                            # less than twice as large
])
def test_a_debt_the_filer_can_have_paid_down_stays(proof):
    assert _next_year(**proof) == 2


def test_a_transition_period_is_judged_by_its_own_repayments():
    # Meridian, six months to January 2020: the repayment of that span is the whole fall. One of another span proves nothing.
    def debt(start):
        before, now = ("2025-07-31", "K25", "2025-10-20", "10-K", "FY"), ("2026-01-31", "KT26", "2026-04-20", "10-KT", "FY")
        rows = _rows({"Assets": [_at(900, *before), _at(900, *now)], "Liabilities": [_at(500, *before), _at(500, *now)],
                      "LongTermDebtNoncurrent": [_at(100, *before)], "NotesPayable": [_at(2, *now)],
                      "RepaymentsOfConvertibleDebt": [fx._fact(98, "2026-01-31", "KT26", "2026-04-20", "10-KT", "FY", 2025, start)]})
        return rows.get(("total_debt", "annual", "2026-01-31"), {}).get("value")
    assert (debt("2025-08-01"), debt("2025-02-01")) == (2, None)


def test_a_year_of_an_ifrs_filer_is_not_judged():
    # Solaris Resources 2025 paid 67 m of loans back. Its repayments stand under other names, so nothing judges the year.
    before, now = ("2024-12-31", "K24", "2025-02-20", "40-F", "FY"), ("2025-12-31", "K25", "2026-02-20", "40-F", "FY")
    rows = _rows({"Assets": [_at(900, *before), _at(900, *now)], "Liabilities": [_at(500, *before), _at(500, *now)],
                  "LongtermBorrowings": [_at(100, *before)], "Borrowings": [_at(2, *now)]}, "ifrs-full")
    assert rows[("total_debt", "annual", "2025-12-31")]["value"] == 2


def test_a_years_line_of_0_does_not_stand_in_for_a_later_reports_debt_that_is_too_large():
    # Hyperion DeFi 2021: the 10-K gives a long-term note of 0; the sheet of a later 10-Q names notes and
    # bank loans above all it owes.
    year, later, day = ("K25", "2026-03-30", "10-K", "FY"), ("Q26", "2026-08-10", "10-Q", "Q2"), "2025-12-31"
    rows = _rows({"Assets": [_at(20, day, *year), _at(20, day, *later)], "Liabilities": [_at(11.2, day, *year), _at(11.2, day, *later)],
                  "LongTermNotesPayable": [_at(0, day, *year)], "NotesPayable": [_at(14.6, day, *later)]})
    assert not [key for key in rows if key[0] == "total_debt"]


def test_a_year_is_held_against_last_years_quarterly_sheet_where_the_year_itself_is_too_large():
    # CISO 2022: 6.8 m. Its 10-K gave 14.6 m for 2021, above all it owed, and a later 10-Q's sheet of that day 6.3 m.
    before, later = ("2024-12-31", "K24", "2025-02-20", "10-K", "FY"), ("2024-12-31", "Q25", "2025-05-10", "10-Q", "Q1")
    now = ("2025-12-31", "K25", "2026-02-20", "10-K", "FY")
    rows = _rows({"Assets": [_at(30, *before), _at(30, *later), _at(40, *now)],
                  "Liabilities": [_at(12, *before), _at(12, *later), _at(20, *now)],
                  "LongTermDebt": [_at(14.6, *before)], "LongTermDebtNoncurrent": [_at(6.3, *later)], "NotesPayable": [_at(6.8, *now)]})
    assert rows[("total_debt", "annual", "2025-12-31")]["value"] == 6.8


def test_a_repayment_filed_before_its_year_began_proves_nothing():
    # A planned repayment is no payment: the figures that are served leave it out, so the proof does too (#3358).
    before, now = ("2024-12-31", "K24", "2025-02-20", "10-K", "FY"), ("2025-12-31", "K25", "2026-02-20", "10-K", "FY")
    def debt(accn, filed):
        rows = _rows({"Assets": [_at(900, *before), _at(900, *now)], "Liabilities": [_at(500, *before), _at(500, *now)],
                      "LongTermDebtNoncurrent": [_at(100, *before)], "NotesPayable": [_at(2, *now)],
                      "RepaymentsOfLongTermDebt": [fx._fact(98, "2025-12-31", accn, filed, "10-K", "FY", 2025, "2025-01-01")]})
        return rows.get(("total_debt", "annual", "2025-12-31"), {}).get("value")
    assert (debt("K25", "2026-02-20"), debt("K23", "2024-02-20")) == (2, None)


def test_a_part_of_what_is_owed_is_no_bound():
    # NextEra and others tag no total of the liabilities, and the current ones alone say nothing about long-term debt.
    def debt(liabilities):
        rows = _sheet({"LongTermDebtNoncurrent": 5_000}, Assets=9_000, **{liabilities: 1_000})
        return rows.get(("total_debt", "quarterly", "2026-08-31"), {}).get("value")
    assert (debt("LiabilitiesCurrent"), debt("Liabilities")) == (5_000, None)


def test_equity_without_the_assets_of_its_report_is_no_bound():
    # Plains All American, 31 December 2015: a later report gives only an equity of -1,081 m for the day. Amneal's
    # shell gave its assets and an equity of 0.
    def debt(*later):
        day, first = "2025-12-31", ("K25", "2026-02-20", "10-K", "FY")
        rows = _rows({"Assets": [_at(4_000, day, *first)], "LongTermDebtNoncurrent": [_at(5_000, day, *first)],
                      "StockholdersEquity": [_at(val, day, *report) for val, *report in later]})
        return rows.get(("total_debt", "annual", day), {}).get("value")
    assert debt((-1_081, "Q26", "2026-05-05")) == 5_000
    assert debt((1_000, "Q26", "2026-05-05")) == 5_000
    assert debt((0, "K25", "2026-02-20", "10-K", "FY")) == 5_000
    assert debt((1_000, "K25", "2026-02-20", "10-K", "FY")) is None


def test_the_largest_liabilities_any_report_gives_for_the_day_are_the_bound():
    # SLM's day stands in two reports, and the debt is the one of the report with the larger liabilities.
    def debt(liabilities, told_later=2_000):
        day, first, later = "2025-12-31", ("K25", "2026-02-20", "10-K", "FY"), ("Q26", "2026-05-05")
        rows = _rows({"Assets": [_at(9_000, day, *first), _at(9_000, day, *later)],
                      "Liabilities": [_at(liabilities, day, *first), _at(told_later, day, *later)],
                      "LongTermDebtNoncurrent": [_at(5_000, day, *first)]})
        return rows.get(("total_debt", "annual", day), {}).get("value")
    assert (debt(8_000), debt(2_000, 8_000), debt(2_000)) == (5_000, 5_000, None)


# ── #3246: a year's figures copied from the year beside it ──────────────────────────────────────────────────────

def _reports(**tags) -> dict[tuple, dict]:
    """``{tag: {report year: {year: value}}}`` as 10-Ks, each with a balance sheet."""
    told = {tag: [_year(val, year, accn=f"K{report}", filed=f"{report + 1}-02-20")
                  for report, years in reports.items() for year, val in years.items()] for tag, reports in tags.items()}
    return _rows(told)


OLD = {2015: {2014: 100, 2015: 164}, 2016: {2014: 100, 2015: 164, 2016: 198}}


def test_a_year_copied_from_the_year_beside_it_gives_way_to_the_earlier_reports():
    # Qualys' 10-K for 2017 gives 2015 the figures of 2016; its own revenue of 2016 is right.
    rows = _reports(Revenues={**OLD, 2017: {2015: 198, 2016: 198, 2017: 231}},
                    NetIncomeLoss={2015: {2015: 16}, 2016: {2015: 16, 2016: 19}, 2017: {2015: 19, 2016: 19, 2017: 40}},
                    ResearchAndDevelopmentExpense={2015: {2015: 30}, 2016: {2015: 30, 2016: 37},
                                                   2017: {2015: 36, 2016: 37, 2017: 42}})
    got = {(field, end[:4]): r["value"] for (field, kind, end), r in rows.items() if kind == "annual"}
    assert (got["revenue", "2015"], got["net_income", "2015"], got["revenue", "2016"], got["revenue", "2017"]) == (164, 16, 198, 231)
    # The whole column is of a wrong year, so its figures that repeat no other report go too.
    assert got["rd_expense", "2015"] == 30


def test_one_copied_profit_goes_and_the_right_figures_beside_it_stay():
    # FitLife's 10-K for 2018: the profit of 2017 is that of 2018, and the rest of the year is as before or put right.
    rows = _reports(Revenues={2016: {2016: 25}, 2017: {2016: 25, 2017: 18}, 2018: {2017: 18, 2018: 17}, 2019: {2018: 17, 2019: 20}},
                    NetIncomeLoss={2017: {2017: -9}, 2018: {2017: -4, 2018: -4}, 2019: {2018: -4, 2019: 3}},
                    GrossProfit={2017: {2017: 7}, 2018: {2017: 6, 2018: 7}})
    got = {(field, end[:4]): r["value"] for (field, kind, end), r in rows.items() if kind == "annual"}
    assert (got["net_income", "2017"], got["gross_profit", "2017"], got["revenue", "2017"]) == (-9, 6, 18)


def test_a_copied_line_goes_beside_a_right_one():
    # Fidus' 10-K for 2024 gives 2021 the cash flow of 2022 too; one figure that is right kept it (#3358).
    rows = _reports(Revenues={2021: {2021: 90}, 2022: {2021: 90, 2022: 95}, 2024: {2021: 90, 2024: 120}},
                    NetIncomeLoss={2021: {2021: 116}, 2022: {2021: 116, 2022: 36}, 2024: {2021: 36, 2024: 78}},
                    NetCashProvidedByUsedInOperatingActivities={2021: {2021: 167}, 2022: {2021: 167, 2022: -105}, 2024: {2021: -105, 2024: 50}})
    got = {(field, end[:4]): r["value"] for (field, kind, end), r in rows.items() if kind == "annual"}
    assert (got["net_income", "2021"], got["operating_cash_flow", "2021"], got["revenue", "2021"]) == (116, 167, 90)


def test_a_restated_year_that_equals_its_neighbour_by_chance_stays():
    # Obsidian's 40-F for 2020 restates 2019: its revenue is that of 2018 by chance, and most other figures are new.
    def revenue(**others):
        rows = _reports(Revenues={2018: {2018: 382}, 2019: {2018: 382, 2019: 372}, 2020: {2019: 382, 2020: 280}}, **others)
        return rows[("revenue", "annual", "2019-12-31")]["value"]
    assert revenue() == 372
    assert revenue(NetIncomeLoss={2019: {2019: -788}, 2020: {2019: -780, 2020: -772}},
                   GrossProfit={2019: {2019: 90}, 2020: {2019: 100, 2020: 60}}) == 382
    # A new figure that no other year has is a restatement too.
    assert _reports(Revenues={**OLD, 2017: {2015: 170, 2016: 198, 2017: 231}})[("revenue", "annual", "2015-12-31")]["value"] == 170


# ── #3471: loans and bonds on two lines ───────────────────────────────────────────────────────────────────────

THIRD, SECOND, FOURTH = "2026-09-30", "2026-06-30", "2026-12-31"
# Lumentum, 28 September 2019: 989.7 m owed beyond the year are the two debts, the leases, the taxes and the rest.
LUMENTUM = {"Assets": 2_867_800, "Liabilities": 1_306_500, "LiabilitiesCurrent": 316_800, "ConvertibleDebtNoncurrent": 356_500,
            "SecuredLongTermDebt": 483_100, "SecuredDebtCurrent": 6_200, "DeferredIncomeTaxLiabilitiesNet": 52_700,
            "OperatingLeaseLiabilityNoncurrent": 65_300, "OtherLiabilitiesNoncurrent": 32_100}


def _lumentum(*sheets: dict[str, float | None], day: str = THIRD) -> float | None:
    """The total debt of ``day``; the sheets are of ``THIRD``, ``SECOND`` and ``FOURTH``."""
    tags: dict[str, list[dict]] = {}
    for lines, (end, accn, filed, fp) in zip(sheets, ((THIRD, "Q3", "2026-11-10", "Q3"), (SECOND, "Q2", "2026-08-10", "Q2"),
                                                      (FOURTH, "Q1", "2027-02-10", "Q1"))):
        for tag, val in lines.items():
            if val is not None:
                tags.setdefault(tag, []).append(fx._fact(val * 1_000, end, accn, filed, "10-Q", fp, 2026))
    body = {"cik": 5, "entityName": "X", "facts": {"us-gaap": {t: {"units": {"USD": found}} for t, found in tags.items()}}}
    return next((r["value"] / 1_000 for r in facts.fact_rows(body, "5")[0]
                 if (r["field"], r["period_type"], str(r["period_end"])) == ("total_debt", "quarterly", day)), None)


def test_debts_of_two_kinds_are_added_where_the_balance_sheet_closes_with_both():
    assert _lumentum(LUMENTUM) == 845_800
    # The filer gives what it owes beyond the year itself.
    assert _lumentum({**LUMENTUM, "LiabilitiesCurrent": None, "LiabilitiesNoncurrent": 989_700}) == 845_800
    # One current line for all of the debt is the part of both that is due.
    assert _lumentum({**LUMENTUM, "SecuredDebtCurrent": None, "DebtCurrent": 9_000}) == 848_600


def test_two_names_of_one_loan_are_not_added():
    assert _lumentum(LUMENTUM) == 845_800
    for other, why in (({"Liabilities": 1_306_400}, "nothing closes, so nothing says that they are two"),
                       ({"Liabilities": 950_000}, "the secured loan alone closes: the notes are a part of it"),
                       ({"Deposits": 10}, "a bank has its own rule")):
        assert _lumentum({**LUMENTUM, **other}) == 483_100, why
    # Cummins, June 2014: two main tags hold each other, whatever sum they give.
    main = {"Assets": 9_000, "Liabilities": 5_000, "LiabilitiesCurrent": 1_000, "LongTermDebtAndCapitalLeaseObligations": 1_500,
            "LongTermDebt": 1_900, "OtherLiabilitiesNoncurrent": 600}
    assert _lumentum(main) == 1_500
    # 3 % apart: the face value and the carrying amount of one debt.
    near = {"Assets": 9_000, "Liabilities": 3_930, "LiabilitiesCurrent": 1_000, "ConvertibleDebtNoncurrent": 1_030,
            "SecuredLongTermDebt": 1_000, "OtherLiabilitiesNoncurrent": 900}
    assert _lumentum(near) == 1_030


def test_the_sheet_beside_it_speaks_for_one_that_does_not_close():
    # The taxes are not tagged on this day, so the sheet does not close; the one before proves the same two debts.
    now = {**LUMENTUM, "DeferredIncomeTaxLiabilitiesNet": None, "SecuredLongTermDebt": 481_900}
    assert _lumentum(now, LUMENTUM) == 844_600
    assert _lumentum(now) == 481_900
    # Of two sheets as near, the earlier: by the later one the secured loan was paid.
    assert _lumentum(now, LUMENTUM, {**LUMENTUM, "SecuredLongTermDebt": None, "SecuredDebtCurrent": None, "Liabilities": 823_400}) == 844_600
    # Not where both are more than is owed beyond the year, or where one of them is gone.
    assert _lumentum({**now, "LiabilitiesCurrent": 600_000}, LUMENTUM) == 481_900
    assert _lumentum({**now, "ConvertibleDebtNoncurrent": None}, LUMENTUM) == 481_900


def test_a_line_for_other_debt_is_one_only_beside_the_other_liabilities():
    # Berkshire Hathaway Energy, 2024: the bonds of its companies stand under the tag for other debt, in round figures.
    energy = {"Assets": 130_000_000, "Liabilities": 73_000_000, "LiabilitiesCurrent": 10_000_000, "SeniorLongTermNotes": 11_457_000,
              "OtherLongTermDebtNoncurrent": 41_154_000, "DeferredIncomeTaxLiabilitiesNet": 4_500_000}
    assert _lumentum({**energy, "OtherLiabilitiesNoncurrent": 5_889_000}) == 52_611_000
    # Ethan Allen and Wabtec file their other liabilities under it: no line of that name, or a main line for the debt.
    assert _lumentum({**energy, "DeferredCompensationLiabilityClassifiedNoncurrent": 5_889_000}) == 41_154_000
    assert _lumentum({"Assets": 2_351_542, "Liabilities": 1_069_525, "LiabilitiesCurrent": 553_059, "LongTermDebtNoncurrent": 317_853,
                  "OtherLongTermDebtNoncurrent": 198_613, "OtherLiabilitiesNoncurrent": 21_459}) == 317_853


def test_each_debt_brings_its_own_part_due_and_none_twice():
    # Rekor, June 2022, in round figures: 3.5 m by the filer's own sum. The credit line of CPI Aerostructures (2018) stands
    # under two tags, and is no part of itself that is due.
    rekor = {"Assets": 136_984, "Liabilities": 37_635, "LiabilitiesCurrent": 17_907, "OtherLiabilitiesNoncurrent": 17_349,
             "LongTermNotesPayable": 2_000, "NotesPayableCurrent": 1_000, "LongTermLoansPayable": 379, "LoansPayableCurrent": 100}
    assert _lumentum(rekor) == 3_479
    cpi = {"Assets": 47_438, "Liabilities": 51_372, "LiabilitiesCurrent": 22_926, "OtherLiabilitiesNoncurrent": 531,
           "LongTermDebtNoncurrent": 3_876, "LongTermDebtCurrent": 2_435, "LongTermLineOfCredit": 24_039, "LineOfCredit": 24_039}
    assert _lumentum(cpi) == 30_350


def test_a_part_due_that_is_the_debt_itself_again_is_not_added():
    # Coffee Holding, October 2021: the credit line stands under the tags of both parts.
    coffee = {"Assets": 43_313, "Liabilities": 13_943, "LiabilitiesCurrent": 6_517, "OtherLiabilitiesNoncurrent": 3_612,
              "LongTermNotesPayable": 13, "NotesPayableCurrent": 4, "LongTermLineOfCredit": 3_801, "LinesOfCreditCurrent": 3_801}
    assert _lumentum(coffee) == 3_818

    def year(now: dict[str, float], then: dict[str, float]) -> float | None:
        """The debt of 2025 by the next 10-K, with lines that only the year's own has."""
        reports = (now, ("K26", "2027-02-28", "10-K", "FY")), (then, ("K25", "2026-02-28", "10-K", "FY"))
        return fx.total_debt({tag: [fx.thousands(val, "2025-12-31", *report)] for sheet, report in reports
                              for tag, val in sheet.items()}, "annual", "2025-12-31")
    # Idaho Strategic, 2020: the next 10-K moves the notes of 1.01 m beyond the year. In one report it is two notes.
    idaho, due = {"Assets": 14_669, "LiabilitiesNoncurrent": 2_196, "LongTermDebtNoncurrent": 709, "LongTermLoansFromBank": 161,
                  "ConvertibleDebtNoncurrent": 1_010, "OtherLiabilitiesNoncurrent": 316, "NotesPayableCurrent": 340}, {"ConvertibleDebtCurrent": 1_010}
    assert year(idaho, due) == 2_220
    assert year({**idaho, **due}, {}) == 2_890



def test_a_first_line_of_0_or_a_whole_line_does_not_hold_back_the_proven_debts():
    # Stem, June 2023: the notes payable are 0 beside a loan and convertible notes.
    stem = {"Assets": 1_503_490, "Liabilities": 984_146, "LiabilitiesCurrent": 307_493, "OtherLiabilitiesNoncurrent": 95_252,
            "LongTermNotesPayable": 0, "ConvertibleDebtNoncurrent": 522_506, "LongTermLoansPayable": 58_895, "LoansPayableCurrent": 18_158}
    assert _lumentum(stem) == 599_559
    # Veritone, September 2025: its whole line is the term loan alone.
    assert _lumentum({"Assets": 200_221, "Liabilities": 184_203, "LiabilitiesCurrent": 64_656, "OtherLiabilitiesNoncurrent": 11_080,
                      "LongTermDebt": 35_364, "ConvertibleDebtNoncurrent": 90_575, "LongTermLoansPayable": 17_892,
                      "LoansPayableCurrent": 7_750}) == 116_217
    # OPKO, 2024: the long-term line is none of the two that close the sheet, and the whole debt stands under the part due.
    assert _lumentum({"Assets": 2_200_000, "LiabilitiesNoncurrent": 452_020, "OtherLiabilitiesNoncurrent": 32_838,
                      "LongTermDebtNoncurrent": 3_002, "LongTermDebtCurrent": 437_203, "ConvertibleLongTermNotesPayable": 173_606,
                      "SeniorLongTermNotes": 245_576}) == 440_205
    # Creative Realities, 2020: its first report has all that is due later under the tag of the part due.
    creative = {"Assets": 20_618, "Liabilities": 16_283, "LiabilitiesCurrent": 7_333, "LongTermLoansPayable": 4_436,
                "ConvertibleLongTermNotesPayable": 2_270, "LoansPayableCurrent": 1_637, "OtherLiabilitiesNoncurrent": 2_244, "LongTermDebt": 8_258}
    tags = {tag: [fx.thousands(val, "2025-12-31", "K26", "2027-02-28", "10-K", "FY")] for tag, val in creative.items()}
    tags["LongTermDebtCurrent"] = [fx.thousands(6_706, "2025-12-31", "K25", "2026-02-28", "10-K", "FY")]
    assert fx.total_debt(tags, "annual", "2025-12-31") == 8_343



def test_the_year_and_the_quarter_that_ends_it_have_one_debt_where_the_sheet_proves_it():
    # Applied Optoelectronics, 2024, in round figures: the next 10-Qs put all of the bank loan into the part due.
    tags: dict[str, list[dict]] = {}
    for report, loan, due in ((("K25", "2026-02-28", "10-K", "FY"), 4, 22), (("Q3", "2026-11-10", "10-Q", "Q3"), 0, 26),
                              (("K26", "2027-02-28", "10-K", "FY"), 4, 22)):
        sheet = {"Assets": 547, "LongTermDebtNoncurrent": loan, "LongTermDebtCurrent": due}
        if report[2] == "10-K":
            sheet |= {"Liabilities": 318, "LiabilitiesCurrent": 170, "ConvertibleLongTermNotesPayable": 134, "OtherLiabilitiesNoncurrent": 10}
        for tag, val in sheet.items():
            tags.setdefault(tag, []).append(fx.thousands(val, "2025-12-31", *report))
    assert [fx.total_debt(tags, kind, "2025-12-31") for kind in ("annual", "quarterly")] == [160, 160]



# ── #3479, #3491, #3324, #3376: a figure beside the sheet ─────────────────────────────────────────────────────

_k = fx.thousands
YEAR, JUNE = ("2025-12-31", "K25", "2026-02-28", "10-K", "FY"), ("2026-06-30", "Q26", "2026-08-09", "10-Q", "Q2")


def _quarter(*, owed: float = 63_353, **flows: float | list[tuple[float, str]]) -> float | None:
    """The debt of June beside XPEL's year end: 26 m of the credit line then, 13 m now."""
    tags = {"Assets": [_k(193_362, *YEAR), _k(216_661, *JUNE)], "Liabilities": [_k(68_640, *YEAR), _k(owed, *JUNE)],
            "LongTermDebtNoncurrent": [_k(26_000, *YEAR)], "LongTermLineOfCredit": [_k(13_000, *JUNE)]}
    tags.update({tag: [_k(val, *JUNE, start) for val, start in (flow if isinstance(flow, list) else [(flow, "2026-01-01")])]
                 for tag, flow in flows.items()})
    return fx.total_debt(tags, "quarterly", "2026-06-30")


def test_a_quarters_fall_that_was_paid_back_is_the_debt():
    assert _quarter(ProceedsFromRepaymentsOfLinesOfCredit=-13_000) == 13_000
    assert _quarter(RepaymentsOfLinesOfCredit=20_000, ProceedsFromLinesOfCredit=7_000) == 13_000
    # A 10-Q gives the quarter's flow beside the half year's, which is the one that reaches back to the year's end.
    assert _quarter(ProceedsFromRepaymentsOfLinesOfCredit=[(-13_000, "2026-01-01"), (-2_000, "2026-04-01")]) == 13_000
    for why, flows in (("nothing says that it was paid", {}),
                       ("more was paid than the line fell: another debt took its place", {"RepaymentsOfLinesOfCredit": 20_000}),
                       ("as much was borrowed anew", {"RepaymentsOfLinesOfCredit": 13_000, "ProceedsFromIssuanceOfDebt": 13_000}),
                       ("all that is owed rose by the old debt", {"RepaymentsOfLinesOfCredit": 13_000, "owed": 94_640})):
        assert _quarter(**flows) is None, why


def test_a_credit_line_that_was_never_drawn_is_no_debt():
    # Taylor Devices: a demand line of 10 m in every 10-K, and no interest paid.
    def debt(interest, last=10_000, years=(2023, 2024, 2025)):
        tags: dict[str, list[dict]] = {}
        for y in years:
            report = f"{y}-05-31", f"K{y}", f"{y}-08-15", "10-K", "FY"
            for tag, val in {"Assets": 71_618, "LiabilitiesCurrent": 9_574, "LineOfCredit": last if y == years[-1] else 10_000}.items():
                tags.setdefault(tag, []).append(_k(val, *report))
            if interest is not None:
                tags.setdefault("InterestPaid", []).append(_k(interest, *report, f"{y - 1}-06-01"))
        return fx.total_debt(tags, "annual", f"{years[-1]}-05-31")
    assert debt(0) is None
    assert debt(12) == 10_000               # it pays for the line
    assert debt(None) == 10_000             # it does not say that it pays nothing
    assert debt(0, last=9_000) == 9_000     # a balance moves, a limit does not
    assert debt(0, years=(2024, 2025)) == 10_000


def test_a_debt_of_0_beside_liabilities_subject_to_compromise_is_unknown():
    # Wolfspeed, 28 September 2025: the long-term debt is 0 because 7.3 bn stand with the court.
    def debt(now, court):
        return fx.total_debt({"Assets": [_k(6_642_000, *JUNE)], "Liabilities": [_k(7_990_000, *JUNE)], "LongTermDebt": [_k(now, *JUNE)],
                              "LiabilitiesSubjectToCompromise": [_k(court, *JUNE)]}, "quarterly", "2026-06-30")
    assert debt(0, 7_315_300) is None
    assert debt(0, 0) == 0                  # after the plan
    assert debt(300_000, 7_315_300) == 300_000


def test_a_quarter_is_held_against_last_years_quarterly_sheet_where_the_year_is_too_large():
    # CISO, June 2022: 5.6 m. Its 10-K gave 14.6 m for 2021, above all it owed, and a later 10-Q's sheet of that day 6.3 m.
    later = "2025-12-31", "Q1", "2026-05-10", "10-Q", "Q1"
    tags = {"Assets": [_k(30_000, *YEAR), _k(30_000, *later), _k(40_000, *JUNE)],
            "Liabilities": [_k(12_000, *YEAR), _k(12_000, *later), _k(20_000, *JUNE)],
            "LongTermDebt": [_k(14_600, *YEAR)], "LongTermDebtNoncurrent": [_k(6_300, *later)],
            "NotesPayable": [_k(5_600, *JUNE)]}
    assert fx.total_debt(tags, "quarterly", "2026-06-30") == 5_600
