"""#3471: loans and bonds on two lines of the balance sheet, of which only the larger was the total debt. The figures are
the filers' own (SEC facts, read on 2 Jan 2027), in thousands. No network."""
from __future__ import annotations

from revenuechaser.rcdata.build.fundamentals import facts

from . import fund_fixture as fx

DAY, BEFORE, AFTER = "2026-09-30", "2026-06-30", "2026-12-31"
# Lumentum, 28 September 2019: 989.7 m owed beyond the year are the two debts, the leases, the taxes and the rest.
LUMENTUM = {"Assets": 2_867_800, "Liabilities": 1_306_500, "LiabilitiesCurrent": 316_800, "ConvertibleDebtNoncurrent": 356_500,
            "SecuredLongTermDebt": 483_100, "SecuredDebtCurrent": 6_200, "DeferredIncomeTaxLiabilitiesNet": 52_700,
            "OperatingLeaseLiabilityNoncurrent": 65_300, "OtherLiabilitiesNoncurrent": 32_100}


def _debt(*sheets: dict[str, float | None], day: str = DAY) -> float | None:
    """The total debt of ``day``; the sheets are of ``DAY``, ``BEFORE`` and ``AFTER``."""
    tags: dict[str, list[dict]] = {}
    for lines, (end, accn, filed, fp) in zip(sheets, ((DAY, "Q3", "2026-11-10", "Q3"), (BEFORE, "Q2", "2026-08-10", "Q2"),
                                                      (AFTER, "Q1", "2027-02-10", "Q1"))):
        for tag, val in lines.items():
            if val is not None:
                tags.setdefault(tag, []).append(fx._fact(val * 1_000, end, accn, filed, "10-Q", fp, 2026))
    body = {"cik": 5, "entityName": "X", "facts": {"us-gaap": {t: {"units": {"USD": found}} for t, found in tags.items()}}}
    return next((r["value"] / 1_000 for r in facts.fact_rows(body, "5")[0]
                 if (r["field"], r["period_type"], str(r["period_end"])) == ("total_debt", "quarterly", day)), None)


def test_debts_of_two_kinds_are_added_where_the_balance_sheet_closes_with_both():
    assert _debt(LUMENTUM) == 845_800
    # The filer gives what it owes beyond the year itself.
    assert _debt({**LUMENTUM, "LiabilitiesCurrent": None, "LiabilitiesNoncurrent": 989_700}) == 845_800
    # One current line for all of the debt is the part of both that is due.
    assert _debt({**LUMENTUM, "SecuredDebtCurrent": None, "DebtCurrent": 9_000}) == 848_600


def test_two_names_of_one_loan_are_not_added():
    assert _debt(LUMENTUM) == 845_800
    for other, why in (({"Liabilities": 1_306_400}, "nothing closes, so nothing says that they are two"),
                       ({"Liabilities": 950_000}, "the secured loan alone closes: the notes are a part of it"),
                       ({"Deposits": 10}, "a bank has its own rule")):
        assert _debt({**LUMENTUM, **other}) == 483_100, why
    # Cummins, June 2014: two main tags hold each other, whatever sum they give.
    main = {"Assets": 9_000, "Liabilities": 5_000, "LiabilitiesCurrent": 1_000, "LongTermDebtAndCapitalLeaseObligations": 1_500,
            "LongTermDebt": 1_900, "OtherLiabilitiesNoncurrent": 600}
    assert _debt(main) == 1_500
    # 3 % apart: the face value and the carrying amount of one debt.
    near = {"Assets": 9_000, "Liabilities": 3_930, "LiabilitiesCurrent": 1_000, "ConvertibleDebtNoncurrent": 1_030,
            "SecuredLongTermDebt": 1_000, "OtherLiabilitiesNoncurrent": 900}
    assert _debt(near) == 1_030


def test_the_sheet_beside_it_speaks_for_one_that_does_not_close():
    # The taxes are not tagged on this day, so the sheet does not close; the one before proves the same two debts.
    now = {**LUMENTUM, "DeferredIncomeTaxLiabilitiesNet": None, "SecuredLongTermDebt": 481_900}
    assert _debt(now, LUMENTUM) == 844_600
    assert _debt(now) == 481_900
    # Of two sheets as near, the earlier: by the later one the secured loan was paid.
    assert _debt(now, LUMENTUM, {**LUMENTUM, "SecuredLongTermDebt": None, "SecuredDebtCurrent": None, "Liabilities": 823_400}) == 844_600
    # Not where both are more than is owed beyond the year, or where one of them is gone.
    assert _debt({**now, "LiabilitiesCurrent": 600_000}, LUMENTUM) == 481_900
    assert _debt({**now, "ConvertibleDebtNoncurrent": None}, LUMENTUM) == 481_900


def test_a_line_for_other_debt_is_one_only_beside_the_other_liabilities():
    # Berkshire Hathaway Energy, 2024: the bonds of its companies stand under the tag for other debt, in round figures.
    energy = {"Assets": 130_000_000, "Liabilities": 73_000_000, "LiabilitiesCurrent": 10_000_000, "SeniorLongTermNotes": 11_457_000,
              "OtherLongTermDebtNoncurrent": 41_154_000, "DeferredIncomeTaxLiabilitiesNet": 4_500_000}
    assert _debt({**energy, "OtherLiabilitiesNoncurrent": 5_889_000}) == 52_611_000
    # Ethan Allen and Wabtec file their other liabilities under it: no line of that name, or a main line for the debt.
    assert _debt({**energy, "DeferredCompensationLiabilityClassifiedNoncurrent": 5_889_000}) == 41_154_000
    assert _debt({"Assets": 2_351_542, "Liabilities": 1_069_525, "LiabilitiesCurrent": 553_059, "LongTermDebtNoncurrent": 317_853,
                  "OtherLongTermDebtNoncurrent": 198_613, "OtherLiabilitiesNoncurrent": 21_459}) == 317_853


def test_each_debt_brings_its_own_part_due_and_none_twice():
    # Rekor, June 2022, in round figures: 3.5 m by the filer's own sum. The credit line of CPI Aerostructures (2018) stands
    # under two tags, and is no part of itself that is due.
    rekor = {"Assets": 136_984, "Liabilities": 37_635, "LiabilitiesCurrent": 17_907, "OtherLiabilitiesNoncurrent": 17_349,
             "LongTermNotesPayable": 2_000, "NotesPayableCurrent": 1_000, "LongTermLoansPayable": 379, "LoansPayableCurrent": 100}
    assert _debt(rekor) == 3_479
    cpi = {"Assets": 47_438, "Liabilities": 51_372, "LiabilitiesCurrent": 22_926, "OtherLiabilitiesNoncurrent": 531,
           "LongTermDebtNoncurrent": 3_876, "LongTermDebtCurrent": 2_435, "LongTermLineOfCredit": 24_039, "LineOfCredit": 24_039}
    assert _debt(cpi) == 30_350
