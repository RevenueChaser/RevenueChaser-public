"""#3371: a bank's total debt is all it borrowed but its deposits, where its own balance sheet proves the sum. The
definition is our choice. Figures in thousands; every test has a case that changes beside those that must not."""
from __future__ import annotations

from .test_fund_whole_debt_3371 import _debt

# Arrow Financial, 31 Dec 2023: 26.5 m borrowed for a short time (20 m of it overnight, 6.5 m advances) and 20 m of
# junior subordinated notes. Its liabilities less its deposits are these 46.5 m and two lines of other liabilities.
ARROW = {"Assets": 4_169_868, "Liabilities": 3_790_096, "Deposits": 3_687_566, "OtherLiabilities": 50_964,
         "FinanceLeaseLiability": 5_066, "ShortTermBorrowings": 26_500, "FederalFundsPurchased": 20_000,
         "JuniorSubordinatedDebentureOwedToUnconsolidatedSubsidiaryTrust": 20_000, "LongTermDebt": 6_500}


def test_a_banks_borrowings_are_the_sum_that_closes_its_balance_sheet():
    assert _debt(**ARROW) == 46_500
    # One thousand off, or a line of the other liabilities missing: nothing is proven, and the lines answer as before.
    assert _debt(**{**ARROW, "Liabilities": 3_790_099}) == 33_000
    assert _debt(**{**ARROW, "FinanceLeaseLiability": 0}) == 33_000


def test_two_sums_that_close_prove_nothing():
    bank = {"Assets": 9_000, "Deposits": 7_000, "ShortTermBorrowings": 100, "LongTermDebt": 200, "SubordinatedDebt": 70}
    assert _debt(**bank, Liabilities=7_770, OtherLiabilities=400) == 370
    # 100 + 200 beside 400, or 200 + 70 beside 430.
    assert _debt(**bank, Liabilities=7_700, OtherLiabilities=400, AccruedLiabilitiesAndOtherLiabilities=430) == 300


def test_a_filer_without_deposits_is_no_bank():
    lines = {**ARROW, "Liabilities": 102_530}
    assert _debt(**{**lines, "Deposits": 0}) == 33_000
    assert _debt(**{**lines, "Liabilities": 102_531, "Deposits": 1}) == 46_500
