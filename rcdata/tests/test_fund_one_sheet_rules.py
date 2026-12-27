"""Five extraction rules counted on the SEC facts of 7,223 filers (25 Dec 2026). Every test holds the case the rule must
leave alone beside the one it changes: alone, such a case passes on the merge-base too."""
from __future__ import annotations

from datetime import date

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

M = 1_000_000


def _rows(tags: dict[str, list[dict]], taxonomy: str = "us-gaap") -> dict[tuple, dict]:
    body = {"cik": 5, "entityName": "X", "facts": {taxonomy: {t: {"units": {"USD": found}} for t, found in tags.items()}}}
    return {(r["field"], r["period_type"], str(r["period_end"])): r for r in facts.fact_rows(body, "5")[0]}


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


def test_a_year_end_quarters_larger_total_is_not_replaced_by_the_years_part_of_it():
    # Host Hotels 2025: the 10-K tags one long-term line of 1,274 m; the quarter's own whole line says 5,077 m.
    def quarter(whole):
        year, q4, day = ("K25", "2026-02-20", "10-K", "FY"), ("Q26", "2026-05-05", "10-Q", "Q1"), "2025-12-31"
        return _rows({"Assets": [_at(13_000, day, *year), _at(13_000, day, *q4)], "LongTermDebt": [_at(1_274, day, *year)],
                      "SeniorNotes": [_at(whole, day, *q4)]})[("total_debt", "quarterly", day)]["value"]
    assert quarter(5_077) == 5_077
    assert quarter(900) == 1_274


def test_long_term_notes_and_loans_are_the_debt_where_no_mapped_line_is_and_never_a_banks_loans_given():
    """#3098. ORCL's 10-Q of 30 Nov 2026: 124,927 + 9,924 m; its 10-K names the same two lines with mapped tags."""
    def debt(**tags):
        got = _rows({t: [_at(v, "2026-11-30", "Q27", "2026-12-15", "10-Q", "Q2")]
                     for t, v in {"Assets": 300_000, **tags}.items()}).get(("total_debt", "quarterly", "2026-11-30"))
        return got and got["value"]
    lines = {"LongTermNotesAndLoans": 124_927, "NotesPayableCurrent": 9_924}
    assert debt(**lines, SeniorNotes=9_951) == 134_851                       # one note issue is not the whole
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
