"""A company's XBRL facts as fact rows: every value with its accession, filed date, form and period (#43 C14).

The extraction rules are ``core/providers/sec_edgar.py``'s (``extract_annual`` / ``extract_quarterly``: the concept
priority, the YTD-derived quarters of #158, the add-only concepts), so a value here is the value the boards read
today. What this layer adds:

- **One row per value**, long: ``(cik, field, period_type, period_end)`` with ``period_type`` ``annual`` or
  ``quarterly`` on every row (or ``ytd``: the filer's own year to date, only where a quarter of it is missing),
  the period's start (flows), the unit, and ``derived`` (a YTD difference or a sum). The periods before a company
  changed between US GAAP and IFRS carry a type of their own (``OLD_ANNUAL``, ``OLD_QUARTERLY``, #3141), so no reader
  works out growth across the change (``_old_standard``).
- **Provenance on every row.** The accession and filed date the extraction records per field (``rec["accn"]`` /
  ``rec["filed"]``), and the form of that accession (read from the facts themselves). A field the extraction keeps
  no provenance for gets it here: a derived ``gross_profit`` (revenue minus cost) the newer of its two facts';
  ``short_term_investments`` (a sum of tags) the newest fact of its tags ending on the period end; anything else
  the newest fact of the field's concepts ending on the period end. A value still without an accession is not
  served (counted as ``no_provenance``).
- **Total debt from the debt lines the filer uses** (#239): a long-term part plus a current part, each line read
  once. The long-term part is the first of ``LongTermDebtNoncurrent``, ``LongTermDebtAndCapitalLeaseObligations``
  and ``LongTermNotesPayable``; the current part is then ``DebtCurrent`` (short-term borrowings and the current
  portion together) when tagged, else ``LongTermDebtCurrent`` plus the short-term line. A filer whose long-term line
  includes the current portion (``LongTermDebt``, ``LongTermDebtAndCapitalLeaseObligationsIncludingCurrent
  Maturities``) gets that plus the short-term line. The short-term line is ``ShortTermBorrowings``, else
  ``CommercialPaper`` (which ``ShortTermBorrowings`` already holds when both are tagged). Convertible notes due within
  the year (``ConvertibleNotesPayableCurrent``, ``ConvertibleDebtCurrent``) are the current line when neither
  ``DebtCurrent`` nor ``LongTermDebtCurrent`` is tagged, and are added to a whole long-term line only when that line
  is below them, so it cannot hold them (#264: NVIDIA's restated 0 for 31 Jan 2016). A line of credit is not
  added: the filers that tag one carry it inside their long-term line. With no long-term line tagged there is no
  total: a current line alone is not the whole. **When none of those lines is tagged at all** (#737), a second pass
  reads the balances a filer may tag instead (``FALLBACK_*``, ``_debt_lines``): a whole or noncurrent line of its
  own ladder, plus a current and a short-term line. The second pass never runs for a company the first one answers.
  **A total that its own sheet contradicts is not served** (#2658, ``_not_a_part``). **Nor is a quarter's fallback
  total that its yearly balance sheet contradicts** (#2857, ``_year_end_debt``). **Debts of several kinds are added
  only where the filer's own balance sheet proves that they stand beside each other** (#3471, ``_kinds_apart``). Measured on the real-data check of 2026-10-28 (PR 249): the earlier
  three-term sum served HEI 3.4 million instead of 2.17 billion (its long-term line is
  ``LongTermDebtAndCapitalLeaseObligations``), no total for ORCL (``LongTermNotesPayable`` + ``DebtCurrent``), AAPL
  without its 7.98 billion of commercial paper, and JPM its 72 billion of short-term borrowings alone (its 461
  billion long-term line is the including-current tag above). The total sits on the period end of the newest line;
  its provenance is the newest-filed line's, and it is ``derived``. The old extraction's two-term ``total_debt`` is
  not served.
- **D&A in four rungs** (#271): the extraction's two (``DepreciationDepletionAndAmortization``, then
  ``DepreciationAmortizationAndAccretionNet``), else ``DepreciationAndAmortization``, else ``Depreciation`` plus
  ``AmortizationOfIntangibleAssets`` of the same span (``_depreciation``; ``derived`` only when a line is a YTD
  difference), else ``Depreciation`` alone when no goodwill or intangible balance is held. The old store's records
  keep the first two only. ``current_assets`` / ``current_liabilities`` are served as tagged.
- **EPS** (``eps_basic``, ``eps_diluted``: ``EarningsPerShareBasic`` / ``...Diluted``, else
  ``EarningsPerShareBasicAndDiluted``, unit ``USD/shares``), which the old extraction did not read: per period the
  first concept that has one, a reported quarter only (EPS is not additive, so no YTD difference).
- **The first-reported value** (#277 A2, avo 10 Nov 2026): next to the served value (the newest filing's), the value
  the first filing gave for the same tag and span, with that filing's accession and filed date (``first_value``,
  ``first_accn``, ``first_filed``). Equal to the served value unless a later filing restated it. A derived value (a
  YTD difference, a sum) has none: no filing ever reported it as such.
- **A future schedule is not a fact** (#2158): a fact filed before the period it starts is left out.
- **A filer's wrong date is put right where its own reports prove it**: a year dated as its last quarter (#2731,
  ``_date_the_year``), a quarter that holds another period's flow or the wrong sign (#3120,
  ``_right_misdated_quarters``) and a debt balance dated a year too early as well (#2902, ``_drop_misdated_debt``).
- **A side line is not the revenue** (#2992, ``_whole_revenue``), nor is a figure larger than the revenue the statement's
  own lines prove, and neither are the contracts with customers alone where the filer tags its whole revenue beside them
  (#3213, ``_more_than_contracts``).
- **A tag a filer put on another line is not read** (#3185, ``WRONG_TAGS``), nor is a year's figure that a later report
  copied from the year beside it (#3246, ``_drop_neighbour_years``), nor income taxes filed as interest paid (#3361,
  ``TAXES_AS_INTEREST``).
- **Total debt is never more than all the filer owes on that day** (#3187, ``_within_liabilities``): one debt under two
  tags is counted once, and a loan's size at the start or a credit line's limit makes the total unknown, never 0. The
  lines keep their own fields. A debt at its face value may stand a little above it, where the filer's own table of the
  years it falls due adds up to it (#3328).
- **A year's debt that fell further than the filer can have paid down is unknown** (#3318, ``_paid_down``): the line is
  then one part of the debt.
- **A debt of 0 beside liabilities subject to compromise is unknown** (#3324, ``IN_COURT``).
- **A share count filed in thousands or millions is put right** (#3000, ``_share_units``), and is then ``derived``.
- **A credit line that never moves while no interest is paid is its size, no debt** (#3491, ``_drop_unused_line``).
- **A figure in a wrong unit gives way** where another report proves it (#3092, ``wrong_unit.py``); put right, it is
  ``derived`` too.
- **A loss per share filed without its minus gets it back** where the report's own net income and shares prove it
  (#3369, ``turned_eps.py``), and is ``derived`` then.
- **A line that two reports give with opposite signs is served with the one its statement proves** (#3354,
  ``turned_lines.py``): the tax, the operating cash flow and the profits.
- **Property income is not served as ``ebit``** (#2749, ``_drop_property_income``).
"""
from __future__ import annotations

import bisect
import itertools
from collections import Counter
from datetime import date

from ....core.providers import sec_edgar
from . import bank_revenue, hyperinflation, later_quarter, partial_cost, turned_eps, turned_lines, wrong_unit

ANNUAL, QUARTERLY = "annual", "quarterly"
# The filer's own year-to-date fact of a quarter (avo 11 Dec 2026, CRMD): served only where the quarters of that year
# to date are not all there, so the layer cannot sum them (``core/fundamentals_layer._add_ytd`` reads it then).
YTD = "ytd"
# #3141: the years a company reported under the accounting standard it left (US GAAP before IFRS, or the other way round)
OLD_STANDARD = "_old_standard"
OLD_ANNUAL, OLD_QUARTERLY = ANNUAL + OLD_STANDARD, QUARTERLY + OLD_STANDARD
PERIOD_TYPES = (ANNUAL, QUARTERLY, YTD, OLD_ANNUAL, OLD_QUARTERLY)
SOURCE = "sec/companyfacts"
# Total debt (#239, see the module docstring): the long-term lines in priority order, and the one tag read here
# that the extraction does not collect.
LONG_TERM_DEBT = ("lt_debt", "lt_debt_and_lease_noncurrent", "notes_payable_noncurrent")
COMMERCIAL_PAPER = "CommercialPaper"
WHOLE_LONG_TERM_DEBT = "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"
DEBT_LINES = LONG_TERM_DEBT + ("lt_debt_total", "debt_current", "lt_debt_current", "short_term_borrowings",
                               "convertible_debt_current")
# #737: the debt balances read ONLY when the lines above give no total at all. Each tuple is a strict priority, not
# a sum: two of these tags can describe one borrowing (``SeniorNotes`` beside ``SecuredDebt``), and which pairs
# overlap is not countable from the facts. One line of a ladder is taken, the LARGEST positive one (``_best_of``),
# so the order below is only the grouping, never a preference. A filer that tags several genuinely different
# borrowings from one ladder is therefore still understated: that is a known gap, measured on 13 Nov 2026 and
# written up in the PR, not something this rule claims to solve.
FALLBACK_WHOLE_DEBT = ("debt_and_lease_total", "convertible_debt", "convertible_notes_payable", "senior_notes",
                       "secured_debt", "notes_payable", "line_of_credit", "other_lt_debt")
FALLBACK_LONG_TERM_DEBT = ("convertible_debt_noncurrent", "senior_notes_noncurrent", "loans_payable_noncurrent",
                           "secured_debt_noncurrent", "bank_loans_noncurrent", "line_of_credit_noncurrent",
                           "other_lt_debt_noncurrent", "notes_and_loans_noncurrent")
FALLBACK_CURRENT_DEBT = ("line_of_credit_current", "loans_payable_current", "senior_notes_current",
                         "notes_payable_current",
                         # #737 item 3: three current spellings TR, CUE and DUOT tag (measured 13 Nov 2026).
                         "loans_payable_to_bank_current", "other_loans_payable_current",
                         "other_notes_payable_current")
FALLBACK_SHORT_TERM_DEBT = ("short_term_bank_loans",)
FALLBACK_DEBT_LINES = (FALLBACK_WHOLE_DEBT + FALLBACK_LONG_TERM_DEBT + FALLBACK_CURRENT_DEBT
                       + FALLBACK_SHORT_TERM_DEBT)
# #2658: a line of the same sheet this far above the total proves the total is only a part of the debt (less is the
# notes' discount, or fees). The filer's own long-term plus short-term sum then stands in; the others say only "a part".
COMBINED_DEBT = "debt_combined_total"
PROOF_LINES = ("notes_and_loans_payable", "unsecured_debt", "debt_current")
PART_OF_DEBT = 1.1
WHOLE_DEBT_TIMES = 1.5        # #3371: a whole debt this far above the total is not its face value (``_with_the_large_line``)
CURRENT_LINES = {"debt_current", "lt_debt_current", "convertible_debt_current"}
MATURITIES = tuple("LongTermDebtMaturitiesRepaymentsOfPrincipal" + t for t in (
    "InNextTwelveMonths", "InYearTwo", "InYearThree", "InYearFour", "InYearFive", "AfterYearFive"))
DEBT_DISCOUNTS = ("DebtInstrumentUnamortizedDiscount", "DebtInstrumentUnamortizedDiscountPremiumNet",
                  "DebtInstrumentUnamortizedDiscountPremiumAndDebtIssuanceCostsNet", "UnamortizedDebtIssuanceExpense",
                  "DebtInstrumentUnamortizedDiscountNoncurrent", "DebtIssuanceCostsNet", "DeferredFinanceCostsNet")
# #2857: a quarter's fallback total beside the last yearly balance sheet that names its debt in full (``_year_end_debt``).
YEAR_DEBT_DAYS, YEAR_DEBT_TIMES = 400, 2
# #3479: how near the payments must come to a quarter's fall, and the words of a tag that says what was borrowed.
PAID_BACK, NEW_DEBT = 0.05, ("Debt", "Notes", "Borrow", "Credit", "Loan", "CommercialPaper")
NO_NEW_DEBT = ("Securities", "Receivable", "SaleOf", "Collection")
# #3318: the tags of debt that became shares: it left the balance sheet without a repayment.
CONVERTED_DEBT = ("DebtConversionConvertedInstrumentAmount1", "DebtConversionOriginalDebtAmount1",
                  "StockIssuedDuringPeriodValueConversionOfConvertibleSecurities")
# #3119, #3154: debt lines an IFRS filer may state outside the lines above, each under its own
# name (``_with_parts_left_out``).
IFRS_DEBT_PARTS = ("CurrentPortionOfLongtermBorrowings", "NoncurrentPortionOfNoncurrentBondsIssued",
                   "CurrentBondsIssuedAndCurrentPortionOfNoncurrentBondsIssued")
# #3371: what a bank owes besides its deposits: the lines that are borrowed money, and those that are not
# (``_bank_borrowings``). Tags of one amount may stand side by side: only a sum that closes the balance sheet counts.
BANK_BORROWINGS = (
    "LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "DebtAndCapitalLeaseObligations",
    "DebtLongtermAndShorttermCombinedAmount", "OtherLongTermDebt", "OtherBorrowings", "ShortTermBorrowings",
    "OtherShortTermBorrowings", COMMERCIAL_PAPER, "FederalFundsPurchased", "SecuritiesSoldUnderAgreementsToRepurchase",
    "FederalFundsPurchasedAndSecuritiesSoldUnderAgreementsToRepurchase", "AdvancesFromFederalHomeLoanBanks",
    "FederalHomeLoanBankAdvancesLongTerm", "SubordinatedDebt", "SubordinatedLongTermDebt", "JuniorSubordinatedNotes",
    "JuniorSubordinatedDebentureOwedToUnconsolidatedSubsidiaryTrust", "SeniorNotes", "NotesPayable", "SecuredDebt",
    "UnsecuredDebt", "LineOfCredit")
BANK_OTHER = ("OtherLiabilities", "AccruedLiabilitiesAndOtherLiabilities", "InterestPayableAndOtherLiabilities",
              "AccountsPayableAndAccruedLiabilitiesCurrentAndNoncurrent", "InterestPayableCurrentAndNoncurrent",
              "OperatingLeaseLiability", "FinanceLeaseLiability")
# #3471: borrowed money due beyond the year, each kind with the tags of its part due within it, and the other lines that
# stand between the current liabilities and all liabilities (``_kinds_apart``).
LATER_MAIN = ("LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermNotesPayable", "LongTermDebt")
OTHER_DEBT = "OtherLongTermDebtNoncurrent"
LATER_NOTES = {"LongTermNotesPayable": ("NotesPayableCurrent",)}       # the current part of a main tag that has its own
LATER_DEBT = {"ConvertibleDebtNoncurrent": ("ConvertibleDebtCurrent", "ConvertibleNotesPayableCurrent"),
              "ConvertibleLongTermNotesPayable": ("ConvertibleNotesPayableCurrent", "ConvertibleDebtCurrent"),
              "SeniorLongTermNotes": ("SeniorNotesCurrent",), "SecuredLongTermDebt": ("SecuredDebtCurrent",),
              "UnsecuredLongTermDebt": ("UnsecuredDebtCurrent",), "LongTermLoansPayable": ("LoansPayableCurrent",),
              "LongTermLoansFromBank": ("LoansPayableToBankCurrent",), "LongTermLineOfCredit": ("LinesOfCreditCurrent",),
              OTHER_DEBT: ("OtherLongTermDebtCurrent",),
              "SubordinatedLongTermDebt": ("SubordinatedDebtCurrent",),
              "LongTermNotesAndLoans": ("NotesAndLoansPayableCurrent",)}
LATER_OTHER = (
    "OtherLiabilitiesNoncurrent", "OperatingLeaseLiabilityNoncurrent", "FinanceLeaseLiabilityNoncurrent",
    "CapitalLeaseObligationsNoncurrent", "DeferredIncomeTaxLiabilitiesNet", "DeferredTaxLiabilitiesNoncurrent",
    "DeferredIncomeTaxesAndOtherTaxLiabilitiesNoncurrent", "AccruedIncomeTaxesNoncurrent",
    "LiabilityForUncertainTaxPositionsNoncurrent", "PensionAndOtherPostretirementDefinedBenefitPlansLiabilitiesNoncurrent",
    "DefinedBenefitPensionPlanLiabilitiesNoncurrent", "OtherPostretirementDefinedBenefitPlanLiabilitiesNoncurrent",
    "DeferredCompensationLiabilityClassifiedNoncurrent", "ContractWithCustomerLiabilityNoncurrent",
    "DeferredRevenueNoncurrent", "DeferredRentCreditNoncurrent", "DeferredCreditsAndOtherLiabilitiesNoncurrent",
    "OtherDeferredCreditsNoncurrent", "DerivativeLiabilitiesNoncurrent", "AssetRetirementObligationsNoncurrent",
    "AccruedEnvironmentalLossContingenciesNoncurrent", "OtherAccruedLiabilitiesNoncurrent",
    "AccountsPayableAndAccruedLiabilitiesNoncurrent", "BusinessCombinationContingentConsiderationLiabilityNoncurrent",
    "RestructuringReserveNoncurrent", "ProductWarrantyAccrualNoncurrent", "SelfInsuranceReserveNoncurrent",
    "RegulatoryLiabilityNoncurrent", "LiabilitiesOfDisposalGroupIncludingDiscontinuedOperationNoncurrent",
    "DueToRelatedPartiesNoncurrent", "NotesPayableRelatedPartiesNoncurrent")
# #2902: the tags whose older-day balance is checked for a wrong date (``_drop_misdated_debt``).
DEBT_TAGS = tuple(sorted({c for f in DEBT_LINES + FALLBACK_DEBT_LINES + PROOF_LINES + (COMBINED_DEBT,)
                          for c in sec_edgar.CONCEPTS[f][0]} | {COMMERCIAL_PAPER, WHOLE_LONG_TERM_DEBT}
                         | set(IFRS_DEBT_PARTS)))
# #3000: how near two share counts of one filer lie, how many days from a period its cover page may be dated, the profit
# too large to be in the right unit beside revenue and assets, and, where no other figure of the filer speaks, the fewest
# shares a count is put right to and the count that is no longer taken for thousands or millions (``_share_units``).
NEAR_COUNT, COVER_DAYS, PROFIT_OVER_SIZE, LEAST_SHARES, WHOLE_COUNT = 4, 200, 10, 1e5, 1e6
# #2749: what marks a filer as a property owner, and the lines its ``OperatingIncomeLoss`` is held against.
PROPERTY_TAGS = ("RealEstateInvestmentPropertyNet", "RealEstateInvestmentPropertyAtCost",
                 "RealEstateInvestmentPropertyAccumulatedDepreciation")
ALL_COSTS = ("CostsAndExpenses", "OperatingExpenses")
PROFIT_BEFORE_TAX = tuple(sec_edgar.CONCEPTS["pretax_income"][0]) + ("ProfitLoss", "NetIncomeLoss")
EPS_CONCEPTS = {
    "eps_basic": (["EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"], "USD/shares"),
    "eps_diluted": (["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"], "USD/shares"),
}
# The forms whose facts are statements: a re-read of the company's facts is due when one of them is filed.
# #105: an IFRS filer (no us-gaap facts) is read through the same extractor, its ifrs-full concepts renamed to the
# us-gaap concept of the same meaning (plan: claude-coordinator notes/revenuechaser/plans/
# 2026-11-15_1226_fundamentals-ifrs-reader-plan.md). Attributable-to-parent figures map to the parent concepts and
# the whole-group ones to the group concepts, as ``CONCEPTS`` orders them. A value in another currency is converted
# to USD by ``_in_usd`` (#105, avo 15 Nov 2026, option B); one with no rate for its period stays as tagged and is
# counted in ``non_usd_units``. The same conversion, by the same rule, reaches a filer whose US-GAAP statements are
# in another currency -- a 20-F/40-F foreign private issuer (``reporting_currency`` / ``gaap_in_usd``, #105,
# 21 Nov 2026) -- so no filer's values are dropped merely for the unit they are tagged in.
# Debt (16 Nov 2026, Fundamentals plan step 4; BP, UL, RELX, WPP were read debt-free): each borrowing line goes to the
# us-gaap slot of the same meaning, so ``_debt_lines`` sums it under the same rules -- a noncurrent line plus the
# current ones, a whole line only when no noncurrent one is tagged, the whole ``Borrowings`` only in the fallback
# pass. ``FinanceCosts`` is an interest-PRESENCE signal only (``InterestExpenseOther``): it holds lease and other
# finance costs, so it never feeds ``interest_expense`` and the engines that read it.
IFRS_AS_GAAP = {
    "Revenue": "Revenues",
    "RevenueFromContractsWithCustomers": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "CostOfSales": "CostOfRevenue",
    "GrossProfit": "GrossProfit",
    "ProfitLossFromOperatingActivities": "OperatingIncomeLoss",
    "ProfitLossAttributableToOwnersOfParent": "NetIncomeLoss",
    "ProfitLoss": "ProfitLoss",
    "CashFlowsFromUsedInOperatingActivities": "NetCashProvidedByUsedInOperatingActivities",
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "PaymentsToAcquirePropertyPlantAndEquipment",
    "DepreciationAndAmortisationExpense": "DepreciationDepletionAndAmortization",
    "Assets": "Assets",
    "EquityAttributableToOwnersOfParent": "StockholdersEquity",
    "Equity": "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    "CashAndCashEquivalents": "CashAndCashEquivalentsAtCarryingValue",
    "InterestExpense": "InterestExpense",
    "FinanceCosts": "InterestExpenseOther",
    "NoncurrentPortionOfNoncurrentBorrowings": "LongTermDebtNoncurrent",
    "NoncurrentBorrowings": "LongTermDebtAndCapitalLeaseObligations",
    "LongtermBorrowings": "LongTermDebt",
    "CurrentPortionOfNoncurrentBorrowings": "LongTermDebtCurrent",
    "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings": "DebtCurrent",
    "ShorttermBorrowings": "ShortTermBorrowings",
    "Borrowings": "DebtAndCapitalLeaseObligations",
    "BasicEarningsLossPerShare": "EarningsPerShareBasic",
    "DilutedEarningsLossPerShare": "EarningsPerShareDiluted",
}
# Unknown-rules E4 (avo, 11 Dec 2026): two more ifrs-full lines, each under its OWN name, which
# ``sec_edgar._ADD_ONLY_CONCEPTS`` reads add-only (annual) and last-resort (quarterly). A shared target would overwrite
# the mapped line (the dict comprehension in ``as_gaap``), and a us-gaap target would let it win the pick. Measured on
# the raw store (11 Dec 2026): 66 IFRS filers tag the wide purchase line, 30 of them without the mapped one; 57 tag
# the continuing-operations cash flow. They are kept out of ``reads_ifrs``, so no mover's taxonomy flips.
IFRS_ADD_ONLY = {
    "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets":
        "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets",
    "CashFlowsFromUsedInOperatingActivitiesContinuingOperations": "CashFlowsFromUsedInOperatingActivitiesContinuingOperations",
}
# The figure of an IFRS filer's cash flow note that proves its debt lines (``_with_parts_left_out``).
IFRS_FINANCING = "LiabilitiesArisingFromFinancingActivities"
# #2210: IFRS 16 has one lease liability; served as ``finance_lease_total``, collected only (in no debt ladder).
# #2894: the minority owners' part of the profit, read only to take it out of ``ProfitLoss`` (``sec_edgar._net_income``).
# Kept out of ``IFRS_AS_GAAP`` so ``reads_ifrs`` does not count them and no filer's taxonomy flips.
IFRS_COLLECT = {"LeaseLiabilities": "FinanceLeaseLiability",
                "ProfitLossAttributableToNoncontrollingInterests": sec_edgar._MINORITY_PART,
                **{tag: tag for tag in (*IFRS_DEBT_PARTS, IFRS_FINANCING)}}
# #3185: the ``ifrs-full`` tags one report puts on another line, by accession; the SEC's answer will hold them too.
# ITUB's 20-F for 2025 tags its purchases of financial assets (40,087 m and 46,811 m BRL) as purchases of property
# (3,622 m and 1,258 m, under a tag of its own). ADSE's tags a sentence on all its loans and payables (126.4 m and
# 61.8 m EUR; its balance sheet has loans of 13.3 m), and gives the loan of December 2025 the date December 2023.
# shortcut: a list, found by hand on 212 reports; a rule when a count shows a limit that keeps restated years.
WRONG_TAGS = {
    "0001132597-26-000132": ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",),
    "0001213900-26-057891": ("Borrowings", "LongtermBorrowings", "ShorttermBorrowings"),
}
# #3361: the filers that put the income taxes they paid under the interest tag, the day of the first such report, and an
# earlier report whose interest is not right either. AvePoint's 10-K for 2021 has interest of 13,000 dollars and taxes of
# 4,037,000 dollars; the next one gives 2021 the 4,037,000 as interest. It has no debt, and read as interest the taxes say
# it has. Its report before that 10-K has 80,000 for nine months of the same year. Zedge's reports of 2026 do the same.
# shortcut: a list by hand; a rule on "the interest paid equals the taxes paid" misses AvePoint, which files no taxes.
TAXES_AS_INTEREST = {1777921: ("2022-05-16", "0001437749-21-026771"), 1667313: ("2026-03-16", None)}
# #3491: the balance days on which a credit line has to stand at one amount to be its size, and the interest that denies it.
UNUSED_DAYS, INTEREST_LINES = 3, ("interest_paid", "interest_expense", "interest_expense_borrowings", "interest_expense_other")
DUE = "LongTermDebtMaturitiesRepaymentsOfPrincipal"     # #3328: the tags of the years a debt falls due start with it
# How far a debt at its face value may stand above all the filer owes, whose own figure is less the discount. Counted on
# the SEC's frames of 2013 to 2026: 110 sheets have a ``LongTermDebt`` above the bound that their table of due years
# adds up to. The six within 1 % are all debt (NXRT, Claros, Insmed 2019, Lumentum, RVL). Further above stand tables that
# hold the interest to come: iRhythm 1.016, Harrow 1.02 and 1.245 (180.2 m of debt and 63.6 m of interest), Viveve 1.2.
# shortcut: InterGroup, Sun Communities 2014 and others with a real debt above 1 % stay unknown; more when the interest
# in such a table can be told.
FACE_VALUE = 1.01
# #3187: the equity that, taken from the assets, leaves what the filer owes (``_most_owed``).
EQUITY_TAGS = ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest")
# #3324: what a filer under Chapter 11 owes, its notes among it. A total debt of 0 beside it is not served: Wolfspeed's
# 7.3 bn of September 2025. A total above 0 stays: whether these notes are in it, no tag says.
IN_COURT = "LiabilitiesSubjectToCompromise"
# How close a sum must be to the filer's own figure to be proven by it.
CLOSES = 0.001
# How far below the financing liabilities all of an IFRS filer's loan lines may stay, and how far below two of the three
# must: that note can hold a deposit or an interest payable too, or be restated later. Seen on 135 filers: 0.1 % ChipMOS,
# 0.7 % AUO, 2.2 % KOF 2018, then 48 % TNL.
NEARLY = 0.03
# #2992: the contract tag of revenue, the sums that give a filer's revenue (a profit and the costs above it), and how
# much smaller ``Revenues`` must be before it is doubted.
CONTRACT_REVENUE = "RevenueFromContractWithCustomerExcludingAssessedTax"
REVENUE_SUMS = (("GrossProfit", ("CostOfRevenue", "CostOfGoodsAndServicesSold")), ("OperatingIncomeLoss", ALL_COSTS))
SIDE_LINE_GAP = 0.005
# #3213: the pairs of revenue tags ``_whole_revenue`` and ``_more_than_contracts`` look at: the first one gives way.
WITH_TAX = "RevenueFromContractWithCustomerIncludingAssessedTax"
# Before 2018 the whole stood under one of the sales tags; the goods alone come last, they can be a part (#3392).
LARGER_ONLY = (WITH_TAX, "SalesRevenueNet", "SalesRevenueGoodsNet")
PROVEN_PAIRS = (*(("Revenues", tag) for tag in (CONTRACT_REVENUE, "SalesRevenueNet", WITH_TAX, "SalesRevenueGoodsNet")),
                (CONTRACT_REVENUE, WITH_TAX))
PART_PAIRS = ((CONTRACT_REVENUE, "Revenues"), (WITH_TAX, "Revenues"),
              (CONTRACT_REVENUE, "RegulatedAndUnregulatedOperatingRevenue"))
# The tags a served row's value can be, by field: the ``depreciation`` row can be one of the other D&A lines.
FIELD_TAGS = {field: (*concepts, *(t for f in ("depreciation_and_amortization", "depreciation_tangible")
                                   for t in sec_edgar.CONCEPTS[f][0] if field == "depreciation"))
              for field, (concepts, _unit) in sec_edgar.CONCEPTS.items()}
FIELD_TAGS["revenue"] += (sec_edgar._REGULATED_REVENUE,)
# #3120: how far a tagged quarter must be from the difference of the cumulative figures around it to be doubted at all.
QUARTER_OFF = 0.05
# Lines that can be the same to the dollar in two quarters (Oncotelic's amortization): an equal figure proves nothing.
# Share-based pay is not one: of 1,545 filers six served quarters of it were copies, and none was right (#3170).
STEADY_LINES = ("Depreciation", "Amortization", "InterestExpense", "Dividend")
COPY_DAYS = 400
# A year's figure this many times smaller than its last quarter would be is itself in doubt: 10 at American Battery and
# 273 at Select Water, where the year was wrong; 2.7 at most (Guidewire 2024) where it was right. Counted on profit
# lines, 28 Dec 2026: a change in receivables can be small in a year after large nine months, and then stays as filed.
YEAR_REST = 5
OWN_REPORT_DAYS = 120       # the report of a quarter, or of the year it closes, is filed within these days of its end
# Lines that can be below zero: a profit, a tax, a cash flow. Any other line below zero is no figure of the filer.
TWO_SIDED_LINES = ("Income", "Profit", "Loss", "Gain", "NetCash")
# The net income of a company without minority owners, under each of these: one of them can vouch for another's sign.
NET_INCOME_TAGS = ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")
# #2273 item 2: how close an IFRS filer's Borrowings (less its leases, or not) must be to its long-term line plus its
# current borrowings for the long-term line to read as noncurrent (``_ifrs_long_term_is_noncurrent``).
IFRS_BORROWINGS_BAND = 0.005


# #3011: a balance filed more days than this before its own day is a schedule or a wrong date, no balance; a few days
# early is a fiscal quarter end the filer rounds.
PROJECTION_DAYS = 30
# A rate counts for a day when one is held at most this many days before it (weekends, holidays, a late fetch).
FX_GAP_DAYS = 7


def _gap(a: str, b: str) -> int:
    return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days


def _rate(fx: dict, cur: str, start: str | None, end: str) -> float | None:
    """USD per unit of ``cur`` for a fact: the mean daily rate over ``[start, end]`` for a flow, the rate of ``end``
    for a balance (``start`` None); None when the held rates do not reach the period's edges."""
    days, rates, sums = fx[cur]
    hi = bisect.bisect_right(days, end)
    if not hi or _gap(days[hi - 1], end) > FX_GAP_DAYS:
        return None
    if not start:
        return rates[hi - 1]
    lo = bisect.bisect_left(days, start)
    if lo >= hi or _gap(start, days[lo]) > FX_GAP_DAYS:
        return None
    return (sums[hi] - sums[lo]) / (hi - lo)


def _usd_reports(facts: dict) -> set[str]:
    """The accessions whose money facts are mostly in USD (#2840): a USD figure in one is the filer's own. In a report
    in another currency (SAP, TSM, JOYY until 2021) it is a translation. None when the filer's newest annual report is
    not one of them: DPRO reports in CAD, and one of its 6-Ks tags the CAD figures as USD."""
    reports: dict[str, list[int]] = {}
    newest = ("", "")
    for taxonomy in ("us-gaap", "ifrs-full"):
        for body in ((facts.get("facts") or {}).get(taxonomy) or {}).values():
            for unit, items in ((body or {}).get("units") or {}).items():
                cur = _money_unit(unit)
                for f in (items or []) if cur else []:
                    n = reports.setdefault(f.get("accn") or "", [0, 0])
                    n[0] += cur == "USD"
                    n[1] += 1
                    if _annual_report_fact(f):
                        newest = max(newest, (f.get("filed") or "", f.get("accn") or ""))
    in_usd = {accn for accn, (usd, every) in reports.items() if usd * 2 > every}
    return in_usd if newest[1] in in_usd else set()


def _in_usd(body: dict, fx: dict, only: str | None = None, usd_reports: set[str] = frozenset()) -> dict:
    """``body`` with its first convertible currency's facts converted and served under ``USD`` (#105). Per period
    the reporting currency wins: a USD fact is kept only for a span no converted fact covers, because an IFRS filer's
    USD figures are a single year (SAP 2017) or a convenience translation at the year-end rate (TSM). A per-share
    unit (``EUR/shares``) is converted the same way and served under ``USD/shares`` (16 Nov 2026: an ADR row held
    its net income in USD and its EPS in the home currency); it stays per ORDINARY share, never per ADS, whose ratio
    the facts do not carry. A currency with no rates stays as it is.

    ``only`` names the one currency to convert -- the filer's reporting currency (``reporting_currency``), for the
    us-gaap branch of a 20-F/40-F filer that reports in it (#105, 21 Nov 2026). Either way EVERY unit of the currency
    is converted, money and per-share alike: UBS tags one EPS concept in both ``CHF`` and ``CHF/shares`` (#2432).

    ``usd_reports`` (``_usd_reports``): a USD figure of one of these is the filer's own (#2840). It replaces the
    converted figure of the same report (GIL tags its cash in USD and, by currency, in seven others) and stays beside
    an older report's, where the reader takes the newer filing (KMDA's 2024 revenue, tagged in ILS by mistake, was
    served as 2.7 bn beside its 161 m). An annual report's converted figure gives way only to an annual report's. A
    converted fact carries ``basis`` ``converted``, and a USD one more than 10 % away from the converted one
    it stays beside ``restated``: a smaller step is the rate."""
    units = body.get("units") or {}
    out = dict(units)
    changed = False
    for unit, items in units.items():
        cur, _, per = unit.partition("/")
        if cur == "USD" or cur not in fx or (only is not None and cur != only):
            continue
        conv = []
        for f in items or []:
            day = f.get("rate_day")             # a hyperinflation report: every figure at its last day's rate
            r = _rate(fx, cur, None if day else f.get("start"), str(day or f.get("end")))
            if r is not None and isinstance(f.get("val"), (int, float)):
                conv.append({**f, "val": f["val"] * r, "basis": "converted"})
        if conv:
            only = cur                          # the IFRS path's rule: the body's first convertible currency alone
        usd = "USD" + (f"/{per}" if per else "")
        own = [f for f in out.get(usd) or [] if f.get("accn") in usd_reports and isinstance(f.get("val"), (int, float))]
        stated = {(f.get("start"), f.get("end"), f.get("accn")) for f in own}
        conv = [f for f in conv if (f.get("start"), f.get("end"), f.get("accn")) not in stated]
        if conv:
            spans = {(f.get("start"), f.get("end")) for f in conv}
            last: dict[tuple, tuple] = {}
            for f in conv:
                k = (f.get("start"), f.get("end"), _annual_report_fact(f))
                last[k] = max(last.get(k, ("", "", 0)), (f.get("filed") or "", f.get("accn") or "", f["val"]))
            mine, newer, others = {id(f) for f in own}, [], []
            for f in out.get(usd) or []:
                *filing, val = last.get((f.get("start"), f.get("end"), _annual_report_fact(f)), ("", "", None))
                if (f.get("start"), f.get("end")) not in spans:
                    others.append(f)
                elif id(f) in mine and [f.get("filed") or "", f.get("accn") or ""] > filing:
                    moved = val is not None and abs(f["val"] - val) > (PART_OF_DEBT - 1) * abs(val)
                    newer.append({**f, "basis": "restated"} if moved else f)
            out[usd] = newer + conv + others     # the reader takes the first of two facts filed on one day
            changed = True
    return {**body, "units": out} if changed else body


def _bank_top_line(ifrs: dict, fx: dict, usd_reports: set[str] = frozenset()) -> dict:
    """The IFRS bank top line bodies for ``as_gaap`` (#2210, avo 17 Dec 2026): a bank's top line is net interest
    income plus net fee income, served in the two existing bank fields, never in ``revenue``. Applies ONLY when the
    filer tags both ``InterestRevenueExpense`` and ``FeeAndCommissionIncomeExpense`` (miners and biotechs tag
    ``InterestRevenueExpense`` or ``RevenueFromInterest`` for interest on cash and must not get a bank top line).

    ``RevenuesNetOfInterestExpense`` is a sum of two parts the filer tags on one span and filing, never a part added
    to a total: items of the two converted ``USD`` bodies paired on ``(start, end, accn)``, each a copy of the
    net-interest item with the two values summed (no ``frame``) and none when either side is missing. Never
    ``RevenueFromInterest`` or gross fee income. ``InterestAndDividendIncomeOperating`` is the converted gross
    interest income ``RevenueFromInterest`` when tagged, only for such a bank. ``revenue`` and no ``IFRS_AS_GAAP``
    target is touched."""
    if "InterestRevenueExpense" not in ifrs or "FeeAndCommissionIncomeExpense" not in ifrs:
        return {}
    net = _in_usd(ifrs["InterestRevenueExpense"], fx, usd_reports=usd_reports)
    fee = _in_usd(ifrs["FeeAndCommissionIncomeExpense"], fx, usd_reports=usd_reports)
    fees = {(f.get("start"), f.get("end"), f.get("accn")): f
            for f in (fee.get("units") or {}).get("USD") or []}
    items = []
    for f in (net.get("units") or {}).get("USD") or []:
        other = fees.get((f.get("start"), f.get("end"), f.get("accn")))
        if (other is None or not isinstance(f.get("val"), (int, float))
                or not isinstance(other.get("val"), (int, float))):
            continue
        item = {**f, "val": f["val"] + other["val"]}
        item.pop("frame", None)
        items.append(item)
    out = {}
    if items:
        out["RevenuesNetOfInterestExpense"] = {**net, "units": {"USD": items}}
    if "RevenueFromInterest" in ifrs:
        out["InterestAndDividendIncomeOperating"] = _in_usd(ifrs["RevenueFromInterest"], fx, usd_reports=usd_reports)
    return out


_ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"})


def _newest_annual(branch: dict, concepts=None) -> str:
    """The newest period end of an annual-report fact in one taxonomy branch, or ``""``.

    ``concepts``, when given, counts only those concepts: for the ifrs-full branch the ones ``as_gaap`` would
    actually serve (see ``reads_ifrs``)."""
    return max((str(f.get("end")) for concept, body in branch.items()
                if concepts is None or concept in concepts
                for items in (body.get("units") or {}).values()
                for f in items or [] if f.get("form") in _ANNUAL_FORMS and f.get("end")), default="")


def reads_ifrs(facts: dict) -> bool:
    """True when the statements are read from ifrs-full: no us-gaap facts, or (#105, the movers: AEM, NAAS, TM, FMS,
    FRO) an ifrs-full annual report newer than the newest us-gaap one. A filer that moved to IFRS keeps its old
    us-gaap years in companyfacts, and reading only those left its newer years blank.

    The ifrs-full side counts only the concepts of ``IFRS_AS_GAAP`` -- the statements ``as_gaap`` keeps. Any
    ifrs-full fact used to win that comparison, including one of a concept the mapping does not name, and
    ``as_gaap`` then replaced the filer's whole us-gaap branch with the mapped concepts of an ifrs-full branch
    that has none: every field of a filer whose us-gaap statements are complete was dropped for a tag no reader
    ever looks at (#105, 22 Nov 2026)."""
    branches = facts.get("facts") or {}
    ifrs = branches.get("ifrs-full") or {}
    if not ifrs:
        return False
    gaap = branches.get("us-gaap") or {}
    return not gaap or _newest_annual(ifrs, IFRS_AS_GAAP) > _newest_annual(gaap)


def as_gaap(facts: dict, fx: dict | None = None) -> dict:
    """``facts`` itself unless ``reads_ifrs``; else a copy whose us-gaap branch is the ifrs-full concepts of
    ``IFRS_AS_GAAP`` under their us-gaap names (#105), converted to USD with ``fx`` (``fx_rates.index_rates``)
    where they are tagged in another currency. A mover's old us-gaap years are not mixed in: one taxonomy per
    company, so no year is read under two definitions."""
    branches = facts.get("facts") or {}
    ifrs = branches.get("ifrs-full") or {}
    if not reads_ifrs(facts):
        return facts
    mapped = {**IFRS_AS_GAAP, **IFRS_ADD_ONLY, **IFRS_COLLECT}
    usd = _usd_reports(facts)
    gaap = {mapped[c]: _in_usd(body, fx or {}, usd_reports=usd) for c, body in ifrs.items() if c in mapped}
    top = _bank_top_line(ifrs, fx or {}, usd)
    gaap.update(top)
    # the summed top line is no reported fact: ``fact_rows`` marks it derived, with no first-reported columns
    return {**facts, "facts": {"us-gaap": gaap}, **({"bank_top_line_summed": True}
                                                    if "RevenuesNetOfInterestExpense" in top else {})}


def _money_unit(unit: str) -> str:
    """The currency of a fact's unit (``CAD``, ``USD/shares`` -> ``USD``), or ``""`` for ``shares``, ``pure`` and
    the other non-money units."""
    cur = unit.partition("/")[0]
    return cur if len(cur) == 3 and cur.isupper() else ""


#: A foreign filer that furnishes its annual statements on a 6-K rather than in the 40-F itself (#105, measured
#: 5 Dec 2026: Canadian National Railway tags all 7,028 of its us-gaap facts on 6-K, its year at ``fp: "FY"``).
_ANNUAL_6K_FORMS = frozenset({"6-K", "6-K/A"})


def _annual_report_fact(f: dict) -> bool:
    """True for a fact an annual report carries: one on an annual form, or one a 6-K stamps ``fp: "FY"``."""
    form = f.get("form")
    return form in _ANNUAL_FORMS or (form in _ANNUAL_6K_FORMS and f.get("fp") == "FY")


def reporting_currency(facts: dict) -> str | None:
    """The currency the filer's us-gaap statements are in, when that is not USD; else None (#105, 21 Nov 2026).

    The gap scan of 21 Nov 2026 found 20 companies with a clean annual ``us-gaap:Revenues`` entry served blank --
    FTS, TRP and EMA filing 40-F in CAD, MFG, LGPS, PCLA and LAWR filing 20-F in JPY. They are not IFRS filers, so
    ``as_gaap`` leaves them alone, and the extraction reads the ``USD`` unit only, so every value was dropped and
    only the currency was recorded (``non_usd_units``, #46).

    The measure is a STRICT MAJORITY of the money facts an annual report carries, not the presence of a currency: a
    domestic filer that tags one foreign-subsidiary figure in EUR keeps reporting in USD, and converting that figure
    would let it take the span of a real USD one (the per-period rule in ``_in_usd``). A filer with no majority --
    two currencies at half each -- is left as it is rather than guessed at."""
    counts: dict[str, int] = {}
    for body in ((facts.get("facts") or {}).get("us-gaap") or {}).values():
        for unit, items in ((body or {}).get("units") or {}).items():
            cur = _money_unit(unit)
            if not cur:
                continue
            for f in items or []:
                if _annual_report_fact(f):
                    counts[cur] = counts.get(cur, 0) + 1
    if not counts:
        return None
    cur, n = max(counts.items(), key=lambda kv: (kv[1], kv[0] == "USD"))
    return cur if cur != "USD" and n * 2 > sum(counts.values()) else None


def gaap_in_usd(facts: dict, fx: dict | None = None) -> dict:
    """``facts`` itself unless its us-gaap statements are in another currency (``reporting_currency``); else a copy
    whose us-gaap branch has that currency's facts converted to USD with ``fx`` (``fx_rates.index_rates``), under
    the same rule as an IFRS filer's (#105, avo 15 Nov 2026, option B: a flow at the mean daily rate of its own
    span, a balance at its last day's rate). A currency ``fx`` holds no usable rate for stays as tagged and is
    recorded in ``non_usd_units``, exactly as before -- nothing is served at a guessed rate."""
    cur = reporting_currency(facts)
    if cur is None or cur not in (fx or {}):
        return facts
    branches = facts.get("facts") or {}
    usd = _usd_reports(facts)
    gaap = {c: _in_usd(body, fx or {}, only=cur, usd_reports=usd) for c, body in (branches.get("us-gaap") or {}).items()}
    return {**facts, "facts": {**branches, "us-gaap": gaap}}


def _drop_projections(facts: dict, counts: dict) -> dict:
    """``facts`` without the facts filed before their period starts (#2158): a filer's future amortization schedule
    tagged in an earlier 10-K is not that period's actual. ``filed < end`` is not a reason for a flow. A balance is left
    out when it was filed more than ``PROJECTION_DAYS`` before its day (#3011): PennyMac Mortgage's table of what falls
    due was served as its debt, 1,690 m for 30 Sep 2026, filed 30 Oct 2024. A fact of a day the calendar does not have
    goes out too (30 February): one of them stopped the reading of its whole company. Returns ``facts`` itself when
    nothing is dropped, else a copy with the count in ``counts["filed_before_period"]``."""
    dropped = 0
    branches = {}
    for taxonomy, branch in (facts.get("facts") or {}).items():
        concepts = {}
        for concept, body in (branch or {}).items():
            units = (body or {}).get("units") or {}
            kept_units = {}
            changed = False
            for unit, items in units.items():
                items = items or []
                kept = [f for f in items if not any(f.get(k) and not _day(f[k]) for k in ("start", "end")) and not (
                    f.get("filed") and (
                        str(f["filed"])[:10] < str(f["start"])[:10] if f.get("start")
                        else (due := _day(f.get("end"))) and (told := _day(f["filed"])) and (due - told).days > PROJECTION_DAYS))]
                if len(kept) != len(items):
                    dropped += len(items) - len(kept)
                    kept_units[unit] = kept
                    changed = True
                else:
                    kept_units[unit] = items
            concepts[concept] = {**body, "units": kept_units} if changed else body
        branches[taxonomy] = concepts
    if not dropped:
        return facts
    counts["filed_before_period"] = counts.get("filed_before_period", 0) + dropped
    return {**facts, "facts": branches}


def _date_the_sheet(facts: dict) -> dict:
    """``facts`` without the balances that a 10-Q, or a day after an annual report's year, makes a year's end (#3398).

    A 10-Q stamped ``FY`` is read as a quarter's: BXP's of June 2026 made June a year's end, and the quarter had no
    balance.
    Such a quarter is only added (``restamped``): it does not choose the tag a field is read from.

    A balance an annual report gives for a day after its year goes out: Arrive AI's cash of 10 April 2026. Where the
    report has no balance sheet of its year's end but a later one, the day is wrong and not the sheet: HeartSciences
    dates those of 30 April 2026 and 2025 as of 30 June and 31 December. Such a sheet gets its day unless another annual
    report has one for it."""
    gaap = (facts.get("facts") or {}).get("us-gaap")
    if not gaap:
        return facts
    last: dict[str, str] = {}               # annual report -> the last day of its flows
    years: dict[str, set[str]] = {}         # annual report -> the last days of its twelve-month flows
    quarters: set[str] = set()              # the 10-Qs stamped as a year
    sheets: dict[str, set[str]] = {}        # annual report -> the days of its total assets
    for tag, body in gaap.items():
        for items in ((body or {}).get("units") or {}).values():
            for f in items or []:
                accn, end = f.get("accn"), f.get("end")
                if not accn or not end:
                    continue
                if f.get("fp") == "FY" and (f.get("form") or "").startswith("10-Q"):
                    quarters.add(accn)
                elif f.get("form") not in _ANNUAL_FORMS:
                    continue
                elif f.get("start"):
                    last[accn] = max(end, last.get(accn, ""))
                    if sec_edgar._months_of(sec_edgar._span_days(f["start"], end) or 0) == 12:
                        years.setdefault(accn, set()).add(end)
                elif tag == "Assets":
                    sheets.setdefault(accn, set()).add(end)
    right: dict[str, dict[str, str]] = {}   # annual report -> the wrong days of its balance sheets, with the right ones
    for accn, days in sheets.items():
        ends = sorted(years.get(accn) or (), reverse=True)
        if ends and max(days) > ends[0] == last[accn] and all(_off(ends[0], day) for day in days):
            right[accn] = {day: end for day, end in zip(sorted(days, reverse=True), ends) if day != end}
    year_ends = set().union(*years.values())
    held = {day for accn, days in sheets.items() for day in days if day not in right.get(accn, ())}

    def put_right(unit: str, items: list[dict]) -> list[dict]:
        out = []
        twice = {(f["accn"], right[f["accn"]][f["end"]]) for f in items
                 if not f.get("start") and f.get("end") in right.get(f.get("accn"), ())}
        for f in items:
            accn, end = f.get("accn"), f.get("end") or ""
            if accn in quarters:
                # A flow in money is read by its days. A balance of a year's end stays the year's as well: no 10-K may
                # give it (Disney's debt with leases of 2021). Which quarter it is, nothing after this asks.
                if f.get("start") and unit == "USD":
                    out.append(f)
                    continue
                if not f.get("start") and end in year_ends:
                    out.append(f)
                out.append({**f, "fp": "Q1", "restamped": True})
            elif f.get("start") or accn not in last or not end:
                out.append(f)
            elif end in right.get(accn, ()):
                if right[accn][end] not in held:
                    out.append({**f, "end": right[accn][end]})
            elif (accn, end) not in twice and (end <= last[accn] or not _off(last[accn], end)):
                out.append(f)
        return out
    gaap = {tag: {**body, "units": {u: put_right(u, items or []) for u, items in (body.get("units") or {}).items()}}
            for tag, body in gaap.items() if body}
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}


def _date_the_year(facts: dict) -> dict:
    """``facts`` with a year's figures that an annual report dates as its last quarter put right (#2731).

    L3Harris' 10-K for 2025 gives the year's revenue of 21,865 m the span 4 Oct 2025 to 2 Jan 2026, so a quarter of 21.9
    bn was served and no year. The report itself proves it: over that short span at least two of its tags give exactly
    their own twelve-month figure, and none gives another one. One of them must have a figure for the nine months before
    (#2978): what happened only in the last quarter is the same in both too (GameStop's write-offs of 2011), and so is
    all of a company that began in it (MPLX 2012). In such a span a fact whose tag has no twelve-month fact for that day
    in any report gets the year's start, and one its own report also gives for twelve months is dropped. So is one another
    report gives for the year, nearer to that figure than to a quarter of it: the next 10-K repeats L3Harris' year with
    the right dates, and the whole year would be its last quarter again. Counted on 6,435 filers, 25 Dec 2026, before the
    nine months were asked: 31 facts of 10 filers dated, 128 of 42 dropped. A size test (nine months plus one quarter)
    was turned down: it also takes a large last quarter for a year (GoHealth 2019)."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    short: dict[tuple, dict[tuple, float]] = {}      # (accn, start, end) -> {(tag, unit): value}
    year: dict[tuple, dict[tuple, tuple[float, str]]] = {}      # (accn, end) -> {(tag, unit): (value, start)}
    nine: dict[tuple, list[tuple[str, str]]] = {}      # (tag, unit) -> the nine-month spans with a figure
    for tag, body in gaap.items():
        for unit, items in ((body or {}).get("units") or {}).items():
            for f in items or []:
                if not f.get("start") or not f.get("end"):
                    continue
                days = sec_edgar._span_days(f["start"], f["end"])
                if f.get("val") and days is not None and sec_edgar._months_of(days) == 9:
                    nine.setdefault((tag, unit), []).append((f["start"], f["end"]))
                if f.get("form") not in sec_edgar._ANNUAL_FORMS:
                    continue
                if days is not None and 60 <= days <= 150:
                    short.setdefault((f.get("accn"), f["start"], f["end"]), {})[(tag, unit)] = f.get("val")
                elif days is not None and sec_edgar._months_of(days) == 12:
                    year.setdefault((f.get("accn"), f["end"]), {})[(tag, unit)] = (f.get("val"), f["start"])
    proven: dict[tuple, str] = {}      # the misdated spans, with the year's start
    for (accn, start, end), quarter in short.items():
        whole = year.get((accn, end)) or {}
        twins = [k for k in quarter if k in whole]
        if (sum(bool(quarter[k]) for k in twins if k[1] == "USD") >= 2 and all(quarter[k] == whole[k][0] for k in twins)
                and any(abs(_gap(whole[k][1], since)) <= 7 and until < end
                        for k in twins if quarter[k] and k[1] == "USD" for since, until in nine.get(k, ()))):
            proven[(accn, start, end)] = min(whole[k][1] for k in twins)
    if not proven:
        return facts

    def put_right(tag: str, unit: str, items: list[dict]) -> list[dict]:
        years: dict[str, list[float]] = {}
        for f in items:
            # Annual reports alone: a proxy's pay table gives the year too, and no year is served from it.
            if f.get("form") in sec_edgar._ANNUAL_FORMS and f.get("start") and f.get("end") and (
                    f.get("val") is not None) and sec_edgar._months_of(
                    sec_edgar._span_days(f["start"], f["end"]) or 0) == 12:
                years.setdefault(f["end"], []).append(f["val"])
        out = []
        for f in items:
            span = (f.get("accn"), f.get("start"), f.get("end"))
            if span not in proven or (tag, unit) not in short.get(span, {}):
                out.append(f)
            elif f["end"] not in years:
                out.append({**f, "start": proven[span]})
            elif (tag, unit) not in year[(span[0], span[2])] and f.get("val") is not None and all(
                    abs(f["val"] - y) > abs(f["val"] - y / 4) for y in years[f["end"]]):
                out.append(f)
        return out
    gaap = {tag: {**body, "units": {u: put_right(tag, u, items or []) for u, items in ((body or {}).get("units") or {}).items()}}
            for tag, body in gaap.items() if body}
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}


def _drop_misdated_debt(facts: dict) -> dict:
    """``facts`` without a debt balance that a later report gives for its own day and, wrongly, for an older one (#2902).

    Euronet's report of March 2025 tags its 294.1 m of current debt for March 2024 as well, where the report of that
    quarter says 675.2 m, and the newest report is the one served. The newest report's figure for the older day is left
    out when it is exactly that report's figure for its own balance day, the first report gave another one, and no other
    report repeats it. The day before the report's own year (its prior year end) is kept whatever it says: it stands in a
    column of its own, and a third report confirmed such a restatement 138 times and the first figure 63 times.
    Counted on 6,435 filers, 25 Dec 2026: 128 balances (Church & Dwight, GEO, Genworth, IDEXX among them)."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    year_ends = sorted({f["end"] for f in ((gaap.get("Assets") or {}).get("units") or {}).get("USD") or []
                        if f.get("form") in sec_edgar._ANNUAL_FORMS and f.get("end")})
    changed = {}
    for tag in DEBT_TAGS:
        units = (gaap.get(tag) or {}).get("units") or {}
        held = [f for f in units.get("USD") or [] if f.get("filed") and f.get("accn") and f.get("end") and not f.get("start")]
        own_day: dict[str, str] = {}
        at: dict[str, list[dict]] = {}
        for f in held:
            own_day[f["accn"]] = max(f["end"], own_day.get(f["accn"], ""))
            at.setdefault(f["end"], []).append(f)
        own_value = {(f["accn"], f["val"]) for f in held if f["end"] == own_day[f["accn"]]}
        wrong = set()
        for end, found in at.items():
            newest = max(found, key=lambda f: (f["filed"], f["accn"]))
            first = min(found, key=lambda f: (f["filed"], f["accn"]))
            if (not newest["val"] or first["val"] == newest["val"] or own_day[newest["accn"]] <= end
                    or (newest["accn"], newest["val"]) not in own_value
                    or any(f["val"] == newest["val"] and f["accn"] != newest["accn"] for f in found)):
                continue
            before = [y for y in year_ends if y < own_day[newest["accn"]]]
            if before and abs(_gap(before[-1], end)) <= 7:
                continue
            wrong.add((end, newest["accn"]))
        if wrong:
            kept = [f for f in units["USD"] if f.get("start") or (f.get("end"), f.get("accn")) not in wrong]
            changed[tag] = {**gaap[tag], "units": {**units, "USD": kept}}
    return {**facts, "facts": {**facts["facts"], "us-gaap": {**gaap, **changed}}} if changed else facts


def _drop_taxes_as_interest(facts: dict, cik: str) -> dict:
    """``facts`` without the interest paid that is really the income taxes (``TAXES_AS_INTEREST``)."""
    since, wrong = TAXES_AS_INTEREST.get(int(cik), (None, None))
    paid = sec_edgar._gaap(facts).get("InterestPaidNet") if since else None
    if not paid:
        return facts
    units = {unit: [f for f in found if f["filed"] < since and f["accn"] != wrong] for unit, found in paid["units"].items()}
    gaap = {**facts["facts"]["us-gaap"], "InterestPaidNet": {**paid, "units": units}}
    return {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}


def _drop_unused_line(facts: dict) -> dict:
    """``facts`` without a ``LineOfCredit`` that is the size of the line and no debt (#3491): one amount on
    ``UNUSED_DAYS`` balance days or more and no other, and since the first of them the filer says it paid no interest and
    names none. Taylor Devices files its demand line of 10 m so, in every 10-K since 2023, and drew nothing."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}

    def usd(tag: str) -> list[dict]:
        return [f for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or [] if f.get("val") is not None and f.get("end")]
    line = usd("LineOfCredit")
    if len({f["end"] for f in line}) < UNUSED_DAYS or len({f["val"] for f in line}) != 1 or not line[0]["val"]:
        return facts
    since = min(f["end"] for f in line)
    paid = [f["val"] for field in INTEREST_LINES for tag in sec_edgar.CONCEPTS[field][0] for f in usd(tag) if f["end"] >= since]
    if 0 not in paid or any(paid):
        return facts
    return {**facts, "facts": {**facts["facts"], "us-gaap": {t: b for t, b in gaap.items() if t != "LineOfCredit"}}}


def _drop_wrong_tags(facts: dict) -> dict:
    """``facts`` without the figures of ``WRONG_TAGS``: an earlier report then serves its year again, and a year
    only the wrong tag gives stays unknown."""
    ifrs = (facts.get("facts") or {}).get("ifrs-full") or {}
    changed = {}
    for tag in {t for tags in WRONG_TAGS.values() for t in tags} & ifrs.keys():
        units = {unit: [f for f in found if tag not in WRONG_TAGS.get(f.get("accn"), ())]
                 for unit, found in (ifrs[tag].get("units") or {}).items()}
        if units != ifrs[tag].get("units"):
            changed[tag] = {**ifrs[tag], "units": units}
    return {**facts, "facts": {**facts["facts"], "ifrs-full": {**ifrs, **changed}}} if changed else facts


# #3246: the tags whose copied figure starts the check of a report's year.
NEIGHBOUR_TAGS = frozenset({*sec_edgar.CONCEPTS["revenue"][0], *sec_edgar.CONCEPTS["net_income"][0], "Revenue",
                            "ProfitLossAttributableToOwnersOfParent"})


def _drop_neighbour_years(facts: dict) -> dict:
    """``facts`` without the figures an annual report gives for a year but copied from the year beside it (#3246).

    Qualys' 10-K for 2017 gives 2015 the revenue of 2016 (197.9 m; both reports before it say 164.3 m), and the newest
    report is the one served. A figure is copied when no report before gave the year that figure, and more than half of
    the other reports give exactly it for the year before or after. The check starts at a revenue or a profit
    (``NEIGHBOUR_TAGS``) and then reads the report's whole year:

    - most of its figures are new ones of its own: a restatement, and all stays (Obsidian 2019: 39 new, its revenue
      equal to that of 2018 by chance);
    - none repeats what an earlier report gave: the column is a wrong year, and all of it goes (Qualys);
    - else each copied figure goes and the others stay (FitLife 2017: 21 are right; Fidus 2021: its one right figure
      kept the cash flow of 2022 beside the profit of 2021, #3358).

    A year that no earlier report gave a line keeps the copied one. Counted on the SEC facts of every listed filer:
    110 figures at 29 companies change (30 Dec 2026), and 10 more at 3 with every copied line (#3358)."""
    branches = facts.get("facts") or {}

    def years_of(items: list[dict] | None) -> dict[str, dict[str, tuple[str, float]]]:
        """Per year end, what each report said: ``{end: {accn: (filed, value)}}``."""
        found: dict[str, dict[str, tuple[str, float]]] = {}
        for f in items or []:
            if (f.get("start") and f.get("end") and f.get("accn") and f.get("filed") and f.get("val") is not None
                    and sec_edgar._months_of(sec_edgar._span_days(f["start"], f["end"]) or 0) == 12):
                found.setdefault(f["end"], {})[f["accn"]] = (f["filed"], f["val"])
        return found

    def kind(years: dict, accn: str, end: str) -> str | None:
        """What a report's figure for a year is: ``same`` as an earlier report's, ``copied``, or ``new``."""
        filed, value = years.get(end, {}).get(accn, ("", 0))
        before = [v for other, (day, v) in years.get(end, {}).items() if other != accn and day < filed]
        if not before:
            return None
        if any(_closes(v, value) for v in before):
            return "same"
        for beside, told in years.items():
            others = [v for other, (_, v) in told.items() if other != accn]
            if value and 350 <= abs(_gap(beside, end) or 0) <= 385 and 2 * others.count(value) > len(others):
                return "copied"
        return "new"

    # Money alone is judged; a share count or a figure per share only goes with a whole year.
    tags = [(taxonomy, tag, unit, items) for taxonomy in ("us-gaap", "ifrs-full")
            for tag, body in (branches.get(taxonomy) or {}).items()
            for unit, items in ((body or {}).get("units") or {}).items() if _money_unit(unit) == unit]
    suspects = {(f["accn"], f["end"]) for _, tag, _, items in tags if tag in NEIGHBOUR_TAGS for years in [years_of(items)]
                for f in items or [] if f.get("form") in _ANNUAL_FORMS and f.get("accn") in years.get(f.get("end"), {})
                and kind(years, f["accn"], f["end"]) == "copied"}
    if not suspects:
        return facts
    kinds: dict[tuple[str, str], dict[tuple, str | None]] = {s: {} for s in suspects}
    for taxonomy, tag, unit, items in tags:
        years = years_of(items)
        for suspect in suspects:
            if suspect[0] in years.get(suspect[1], {}):
                kinds[suspect][(taxonomy, tag, unit)] = kind(years, *suspect)
    drop, columns = set(), set()      # single figures, and a report's whole year
    for (accn, end), found in kinds.items():
        count = Counter(found.values())
        if count["new"] <= count["same"] + count["copied"]:
            if count["same"]:
                drop |= {(tag, accn, end) for (_, tag, _), what in found.items() if what == "copied"}
            else:
                columns.add((accn, end))
    if not drop and not columns:
        return facts

    def stays(tag: str, f: dict) -> bool:
        told = (f.get("accn"), f.get("end"))
        return ((tag, *told) not in drop and told not in columns or not f.get("start")
                or sec_edgar._months_of(sec_edgar._span_days(f["start"], f["end"]) or 0) != 12)
    cleaned = {taxonomy: {tag: {**body, "units": {unit: [f for f in items or [] if stays(tag, f)]
                                                  for unit, items in (body.get("units") or {}).items()}}
                          for tag, body in branches[taxonomy].items() if body}
               for taxonomy in ("us-gaap", "ifrs-full") if branches.get(taxonomy)}
    return {**facts, "facts": {**branches, **cleaned}}


def _whole_revenue(facts: dict, served: str = "Revenues", other: str = CONTRACT_REVENUE) -> dict:
    """``facts`` with the filer's revenue where its ``Revenues`` (``served``) is only a side line of it (#2992).

    Gaia's 10-K for 2025 tags 4.5 m as ``Revenues`` and its revenue of 98.95 m with the contract tag. The extraction
    takes one tag per field, the longest of the newest, and Gaia used ``Revenues`` for the whole until 2018. The
    contract figure takes its place where the same filing gives it for the same days, larger, and the filing's other
    lines add up to it and not to ``Revenues``: gross profit plus the cost of revenue, or operating income plus all
    costs. Leaving the fact out instead would change the tag the field is read from, and the years only ``Revenues``
    has would be lost. The larger one alone proves nothing: at Williams, Benchmark and Consolidated Edison ``Revenues``
    is the revenue. A figure larger than the revenue gives way on the same proof (#3213): Hasbro's ``Revenues`` of 2025
    counts sales between its segments, 5,365.9 m for 4,701.3 m, and Molson Coors puts its sales with the excise tax
    under the tag that says without it. One filing only: Essential Utilities' 8-K holds the figures of the company it merges with, a sum of
    another filer. So an 8-K proves nothing against a ``Revenues`` that the lines of the filer's own statement add up to,
    also where it has both tags (#3363; no company yet).

    The same with the tags of before 2018 (#3392): Hasbro's ``Revenues`` of 2015 are the sales of one segment, 1,971.9 m
    beside ``SalesRevenueNet`` of 4,447.5 m, and Crown Holdings' those between its segments. A gross profit above
    ``Revenues`` proves it as well. There only the larger figure takes the place: Cato's ``Revenues`` of 155.4 m are its
    sales of 153.7 m and its other income."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    if not all((gaap.get(tag) or {}).get("units", {}).get("USD") for tag in (served, other)):
        return facts
    filed: dict[tuple, dict[str, float]] = {}      # (accn, start, end) -> {tag: value}
    day_of: dict[str | None, str] = {}
    statements = set()
    for tag in {served, other, *(t for profit, costs in REVENUE_SUMS for t in (profit, *costs))}:
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
            if f.get("start") and f.get("val") is not None:
                filed.setdefault((f.get("accn"), f["start"], f.get("end")), {})[tag] = float(f["val"])
                day_of[f.get("accn")] = f.get("filed") or ""
                if f.get("form") in STATEMENT_FORMS:
                    statements.add(f.get("accn"))
    unproven: dict[tuple, float] = {}      # (start, end, the side line) -> the other, where no line of the filing says which
    own: dict[tuple, float] = {}      # (accn, start, end) -> the revenue its own report proves (#3170: DSS, Flowserve)
    for (accn, start, end), lines in sorted(filed.items(), key=lambda item: (day_of[item[0][0]], str(item[0]))):
        side_line, whole = lines.get(served), lines.get(other)
        if side_line is None or whole is None or abs(side_line - whole) <= abs(whole) * SIDE_LINE_GAP or (
                side_line > whole and other in LARGER_ONLY if served == "Revenues"
                else other == WITH_TAX and side_line < whole):        # a tax makes it larger: nothing is mistagged
            continue
        # A shop's gross profit stands on its sales alone, beside a right larger total (Dillard's service charges).
        # The gross profit still speaks for the larger one: a hotel's fees beside the costs it is paid back.
        by_gross, by_costs = ([lines[profit] + lines[cost] for cost in costs if profit in lines and cost in lines]
                              for profit, costs in REVENUE_SUMS)
        if side_line and any(_closes(s, side_line) for s in by_gross + by_costs):      # a loss of all costs proves no 0
            continue
        if max(side_line, 0) < lines.get("GrossProfit", 0) <= whole:        # no revenue is below its gross profit
            own[accn, start, end] = whole
            continue
        if any(_closes(s, whole) for s in (by_costs if served == "Revenues" and side_line > whole
                                           else by_gross + by_costs)):
            own[accn, start, end] = whole
        else:
            unproven[start, end, side_line] = whole
    # A later report with the larger figure under both tags says that the smaller one was another basis: ICE's 10-K for
    # 2017 has its revenue less what it pays for the trades there, the next one all of it, as every quarter has.
    both = [((start, end), day_of[accn], lines[served]) for (accn, start, end), lines in filed.items()
            if served in lines and other in lines and _closes(lines[served], lines[other])]
    undone = {key[0] for key, whole in own.items() if (side_line := filed[key][served]) > whole and any(
        span == key[1:] and day > day_of[key[0]] and abs(val - side_line) < abs(val - whole) for span, day, val in both)}
    own = {key: whole for key, whole in own.items() if key[0] not in undone}
    added_up = {(start, end, lines[served]) for (accn, start, end), lines in filed.items()
                if accn in statements and lines.get(served) and any(
                    profit in lines and cost in lines and _closes(lines[profit] + lines[cost], lines[served])
                    for profit, costs in REVENUE_SUMS for cost in costs)}
    own = {key: whole for key, whole in own.items()
           if key[0] in statements or (*key[1:], filed[key][served]) not in added_up}
    # (start, end, the side line) -> the revenue; the newest proof wins
    whole_of = {(start, end, filed[accn, start, end][served]): whole for (accn, start, end), whole in own.items()}
    if not whole_of:
        return facts
    # A part of a proven span is the same line, unless it is far larger than the whole span's (a restated one can be a
    # little larger): else the last quarter is the revenue of the year less nine side lines. Never the other way round:
    # Targa's next report has the two tags swapped, and the figure the last one proved would give way (2018).
    whole_of.update({k: v for k, v in unproven.items() if k not in whole_of and any(
        s <= k[0] and k[1] <= e and k[2] <= 2 * side_line and (v > k[2]) == (whole > side_line)
        for (s, e, side_line), whole in whole_of.items())})
    units = gaap[served]["units"]
    found = [{**f, "val": own.get((f.get("accn"), f["start"], f.get("end")), whole_of[key])}
             if (key := (f.get("start"), f.get("end"), f.get("val"))) in whole_of else f for f in units["USD"]]
    return {**facts, "facts": {**facts["facts"], "us-gaap": {
        **gaap, served: {**gaap[served], "units": {**units, "USD": found}}}}}


def _more_than_contracts(facts: dict, larger: str = "Revenues", contracts: str = CONTRACT_REVENUE) -> dict:
    """``facts`` with the filer's ``Revenues`` where the contract tag gives only a part of it (#3213).

    MercadoLibre's 10-K for 2025 tags 28.9 bn as ``Revenues`` and 20.3 bn as revenue from contracts with customers; the
    rest is interest. The extraction takes one tag per field, the longest of the newest, for the years and for the
    quarters apart, so the smaller one was the year (Banc of California: 38.8 m, its quarters 1,818.8 m). ``Revenues``
    takes its place from the first fiscal year on in which it stands beside every contract figure of the filer's annual
    and quarterly reports and is never the smaller one, for the spans the contract tag has, and only where the smaller
    figure is the one served. A filer whose newest year or a later quarter does not pass stays as it is (Northern
    Trust: its 10-Qs tag the contracts alone, and the last quarter would be the whole year less nine months of a part).
    The years before stay too, so the growth of the first whole year compares it with a part (MercadoLibre 2023). A
    bank whose ``Revenues`` still holds the interest it pays stays as well: Banc of California tags 1,818.8 m for 2025
    and calls 1,119.5 m its total revenue, a figure no tag gives. So does a filer whose profit and costs of the newest
    year add up to the contracts: Robot Consulting's 20-F for 2026 tags 1,228.7 m yen as ``Revenues`` in a note, and its
    gross profit of 602.9 m and cost of 8.8 m give the 611.7 m of its income statement. ``larger`` and ``contracts`` can
    be another such pair: Sempra's 10-Qs have the whole under ``RegulatedAndUnregulatedOperatingRevenue``."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    units = [((gaap.get(tag) or {}).get("units") or {}).get("USD") or [] for tag in (larger, contracts)]
    newest: list[dict[tuple, tuple]] = [{}, {}]      # per tag: (start, end) -> (filed, value) of the newest report
    for rows, by_span in zip(units, newest):
        for f in rows:
            start, end, val = f.get("start"), f.get("end"), f.get("val")
            if start and end and val is not None and f.get("form") in STATEMENT_FORMS and sec_edgar._months_of(
                    sec_edgar._span_days(start, end) or 0):
                by_span[start, end] = max(by_span.get((start, end), ("", 0.0)), (f.get("filed") or "", float(val)))
    whole, part = newest
    years = sorted(k for k in part if sec_edgar._months_of(sec_edgar._span_days(*k)) == 12)
    # A larger ``Revenues`` filed before the contract figure is the one a later report restated (Cango 2024).
    since = max((end for (start, end), (day, val) in part.items()
                 if (start, end) not in whole or whole[start, end][1] < val * (1 - CLOSES)
                 or whole[start, end][0] < day and whole[start, end][1] > val * (1 + SIDE_LINE_GAP)), default="")
    since = max([since, *(end for start, end in {*years, *whole} if start < since < end
                          and sec_edgar._months_of(sec_edgar._span_days(start, end)) == 12)])  # one tag per fiscal year
    if not years or years[-1][0] < since:
        return facts

    def last_year(tag: str) -> float | None:
        return {(f.get("start"), f.get("end")): f["val"] for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []
                if f.get("val") is not None}.get(years[-1])

    by_contract = part[years[-1]][1]
    if whole[years[-1]][1] > by_contract * (1 + SIDE_LINE_GAP) and any(
            (profit := last_year(tag)) is not None and (cost := last_year(line)) is not None
            and _closes(profit + cost, by_contract) for tag, costs in REVENUE_SUMS for line in costs):
        return facts                                   # its own statement starts from the contracts (Robot Consulting)
    interest, net = map(last_year, ("InterestAndDividendIncomeOperating", "InterestIncomeExpenseNet"))
    if interest and net is not None and net < interest and whole[years[-1]][1] / 2 < interest <= whole[years[-1]][1]:
        return facts                                   # a bank's interest before what it pays for it (Banc of California)
    smaller = {k for k, (_, val) in part.items() if k[0] >= since and whole[k][1] > val * (1 + SIDE_LINE_GAP)}
    by_year, by_quarter = (any(
        (k := (f.get("start"), fact[1])) in smaller and f["val"] < whole[k][1] * (1 - SIDE_LINE_GAP)
        for fact in read(facts, sec_edgar.CONCEPTS["revenue"][0], "USD").values()
        # The six or nine months tell of a quarter no report gives; twelve are the year's own business (Bioceres).
        for f in ({**fact.info, "val": fact[0]}, fact.info.get("ytd") or {}) if f.get("months") != 12)
        for read in (sec_edgar._annual_facts, sec_edgar._quarterly_facts))
    if not by_year and not by_quarter:
        return facts                                   # read from ``Revenues`` already (Pfizer)
    # Only the spans the contract tag has: a longer series could be picked where ``Revenues`` was. Only the years where
    # the quarters are right: equal quarters would let the contract tag fill older ones beside them (Lyft 2018).
    taken = {k for k in part if k[0] >= since
             and (by_quarter or sec_edgar._months_of(sec_edgar._span_days(*k)) == 12)}
    rows = [f for tag, mine in zip(units, (True, False)) for f in tag if ((f.get("start"), f.get("end")) in taken) is mine]
    contract = gaap[contracts]
    return {**facts, "facts": {**facts["facts"], "us-gaap": {
        **gaap, contracts: {**contract, "units": {**contract["units"], "USD": rows}}}}}


def _digits(value: float) -> int:
    """How many figures of its own ``value`` has: 3 m has one, 188,478,000 six. Equal figures of few prove nothing."""
    return len(str(abs(int(round(value)))).rstrip("0"))


def _copies(quarters: list[tuple[str, str]], spans: dict[tuple[str, str], list[dict]], off: set[tuple]) -> set[tuple]:
    """The ``(quarter, value)`` of ``off`` that hold another quarter's figure, one its own cumulative figures do not
    contradict. An equal figure alone is chance too often once a business is sold and every old quarter restated:
    Becton Dickinson's cost of 2,619 m for March 2025 is also that of March 2018, and Aptiv has such a pair. So the
    filing itself has to show the copy: it gives the figure for both quarters (H&R Block), or it copies two quarters or
    more of the tag (Energy Focus lists a year in reverse), or the figure has five digits and is at most ``COPY_DAYS``
    away. Counted on the 263 filers the first draft changed, 27 Dec 2026: equal figures further away than that had four
    digits 25 times of 28. What the report of the quarter itself says is no copy of a figure filed later: Iovance gave
    919,350 for the second quarter of 2014 in August 2014, and for the first quarter only in May 2015."""
    held: dict[float, list[dict]] = {}      # a value nothing contradicts -> its facts
    for q in quarters:
        for f in spans[q]:
            if (q, f["val"]) not in off:
                held.setdefault(f["val"], []).append(f)
    found: dict[tuple, tuple[set, set, int]] = {}      # -> (its filings, those of the other quarter, days between)
    for q, v in off:
        own = [f for f in spans[q] if f["val"] == v]
        first = min(f.get("filed") or "" for f in own)
        others = [f for f in held.get(v, ()) if _digits(v) >= 4 and abs(_gap(f["end"], q[1])) >= 60 and (
            (f.get("filed") or "") <= first or _gap(q[1], first) > OWN_REPORT_DAYS)]
        if others:
            found[q, v] = ({f.get("accn") for f in own}, {f.get("accn") for f in others},
                           min(abs(_gap(f["end"], q[1])) for f in others))
    filings = [accn for accns, _, _ in found.values() for accn in accns]
    return {key for key, (accns, others, days) in found.items()
            if accns & others or any(filings.count(accn) > 1 for accn in accns)
            or (_digits(key[1]) >= 5 and days <= COPY_DAYS)}


def _without_tables(gaap: dict, tables: set[tuple]) -> dict:
    """``gaap`` without the quarters of ``tables``, the ``(report, quarter)`` of a table that stands a year off (#3248):
    Chesapeake Utilities' 10-K for 2021 gives 2020 the quarters of 2019.

    A figure goes where the other reports give the quarter another one, and one of them this one to the same quarter a
    year apart; with three such copies the rest of it goes too (Trimble, December 2016). The tags of a field speak
    together: AeroVironment's 10-K for 2019 has the revenue of its table under a tag of its own. The newest other figure
    takes the place, because a hole would cut that tag's older quarters off."""
    changed: dict[str, dict] = {}
    for tags in FIELD_TAGS.values():
        said: dict[tuple, list[tuple[str, dict]]] = {}
        given: dict[float, set[tuple]] = {}      # a figure -> the reports and quarters that give it
        for tag in tags:
            for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
                if f.get("start") and f.get("end") and f.get("val") is not None:
                    q = f["start"], f["end"]
                    said.setdefault(q, []).append((tag, f))
                    given.setdefault(f["val"], set()).add((f.get("accn"), q))
        def others(q, f) -> list[dict]:
            """What the reports without such a table give the quarter, where none of them agrees with ``f``."""
            found = [g for _, g in said[q] if (g.get("accn"), q) not in tables]
            return [] if any(g["val"] == f["val"] for g in found) else found
        copied = [(q, tag, f) for q, found in said.items() for tag, f in found if (f.get("accn"), q) in tables
                  and _digits(f["val"]) >= 4 and others(q, f) and any(
                      accn != f.get("accn") and all(abs(abs(_gap(a, b)) - 365) <= 7 for a, b in zip(span, q))
                      for accn, span in given[f["val"]])]
        whole = Counter(f.get("accn") for _, _, f in copied)
        gone = copied + [(q, tag, f) for q, found in said.items() for tag, f in found if whole[f.get("accn")] >= 3
                         and (f.get("accn"), q) in tables and (q, tag, f) not in copied and others(q, f)]
        for q, tag, f in gone:
            body = changed.get(tag, gaap[tag])
            rows = [g for g in body["units"]["USD"] if g is not f]
            if not any((g.get("start"), g.get("end")) == q for g in rows):
                rows.append(max(others(q, f), key=lambda g: (g.get("filed") or "", g.get("accn") or "")))
            changed[tag] = {**body, "units": {**body["units"], "USD": rows}}
    return {**gaap, **changed}


def _right_misdated_quarters(facts: dict, moved: set[tuple] = frozenset()) -> dict:
    """``facts`` with a three-month flow that its own report tagged wrongly put right (#3120).

    H&R Block's report of November 2026 gives its loss of July to September, 188.5 m, the dates January to March, where
    the report of that quarter says a profit of 847.9 m, and a reported quarter is served before the difference of two
    cumulative figures. A quarter is wrong only when both hold:

    * it is more than ``QUARTER_OFF`` away from the difference of the two cumulative figures around it, whichever filed
      values of the two are taken, so a restated quarter stays. Two equal ones (a shell's zeros) say nothing, nor does
      a cost or a revenue below zero: the two are then not of one scope (Marwynn sold a business in between);
    * the mistake shows itself to the dollar: the figure is that of the whole year ending the same day (Tractor Supply
      2025: 1,096.1 m for the fourth quarter; the year must fit its own nine months, ``YEAR_REST``), or a copy of
      another quarter (H&R Block, ``_copies``), or the difference with the other sign (U-Haul, a loss of 37.0 m tagged
      as a profit) where no figure was filed with both signs (Dover's tax of 2019, put right by its next report).

    It is left out where another report gives the quarter: one the cumulative figures do not contradict, or the
    quarter's own report (Loop). Where none does, the difference takes its place, of the cumulative figures as they
    stood then: a hole would cut the tag's older quarters off (Energy Focus, whose 10-K for 2014 lists its quarters in
    reverse). Those are named in ``computed_quarters``: they are derived, no first report gave them, and they are known
    from the day the last of their figures was filed. A figure with the wrong sign gets the other sign. Where a
    cumulative figure was already restated by then, the other may still be the old one (Ameresco 2015): the newest of
    both are taken, as ``sec_edgar._flow_quarters`` does, unless they give a revenue below zero (Energy Focus), but none
    filed more than ``COPY_DAYS`` after the quarter's own report: a later basis is another one (#3170).

    A report with three copies has its whole table under the wrong year (#3248). The second round, without
    ``_without_tables``, knows it from ``moved``, its ``(tag, report)``: the quarters left of such a table go where
    another report or the cumulative figures give them."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    changed, computed, tables, found_moved = {}, set(), set(), set()
    net_income: dict[tuple, set[str]] = {}      # (accn, start, end, value) -> the net income tags that give it
    for tag in NET_INCOME_TAGS:
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
            net_income.setdefault((f.get("accn"), f.get("start"), f.get("end"), f.get("val")), set()).add(tag)
    for tag, body in gaap.items():
        units = (body or {}).get("units") or {}
        spans: dict[tuple[str, str], list[dict]] = {}
        months: dict[tuple[str, str], int] = {}
        for f in units.get("USD") or []:
            if not f.get("start") or not f.get("end") or f.get("val") is None:
                continue
            span = (f["start"], f["end"])
            length = sec_edgar._months_of(sec_edgar._span_days(*span) or 0)
            form = f.get("form") or ""
            if length is None or "14A" in form or "14C" in form:
                continue
            if length == 12 and form not in sec_edgar._ANNUAL_FORMS:
                continue
            months[span] = length
            spans.setdefault(span, []).append(f)
        values = {span: {f["val"] for f in found} for span, found in spans.items()}
        quarters = [s for s in spans if months[s] == 3]
        around: dict[str, list[tuple[str, str]]] = {}
        for span in spans:
            around.setdefault(span[0], []).append(span)
        cumulative = {}      # the quarter's (start, end) -> [(the span up to its start, the span up to its end)]
        for q in quarters:
            for same_start in around.values():
                for b in same_start:
                    if b[1] != q[1] or months[b] == 3:
                        continue
                    for a in same_start:
                        if months[b] - months[a] == 3 and 0 < _gap(a[1], q[0]) <= 7:
                            cumulative.setdefault(q, []).append((a, b))
        two_sided = any(word in tag for word in TWO_SIDED_LINES)
        off = set()
        for q, pairs in cumulative.items():
            apart = [y - x for a, b in pairs for x in values[a] for y in values[b]]
            if 0 not in apart and (two_sided or max(apart) > 0):
                off |= {(q, v) for v in values[q] if all(abs(v - d) > QUARTER_OFF * max(abs(v), abs(d)) for d in apart)}
        copies = set() if any(word in tag for word in STEADY_LINES) else _copies(quarters, spans, off)

        def turned(q, v) -> tuple | None:
            """The cumulative facts whose difference is ``v`` with the other sign; none where the filer gave one of the
            figures with both (Creative Medical wrote its losses without a sign, then with one)."""
            for a, b in cumulative[q] if two_sided or v < 0 else ():
                filed = values[a] | values[b] | values[q]
                for x, y in ((x, y) for x in spans[a] for y in spans[b] if not any(-n in filed for n in filed)):
                    if abs(v + y["val"] - x["val"]) <= CLOSES * abs(v):
                        return x, y
            return None

        def other_sign(q, v) -> tuple | None:
            """``turned``, unless the sign has a witness: another report gives the quarter another figure of that sign,
            not turned itself (TuHURA), or the same report gives this one as its net income under another tag
            (Lightbridge, whose nine months of ``ProfitLoss`` lack the sign)."""
            if any(w * v > 0 and w != v and not turned(q, w) for w in values[q]):
                return None
            if any(net_income.get((f.get("accn"), *q, v), {tag}) - {tag} for f in spans[q]) and tag in NET_INCOME_TAGS:
                return None
            return turned(q, v)
        wrong = copies | {(q, v) for q, v in off if _digits(v) >= 4 and (
            any(months[b] == 12 and values[b] == {v} and min(abs(v - x) for x in values[a]) <= YEAR_REST * abs(v)
                for a, b in cumulative[q]) or other_sign(q, v))}
        # Another report that says nearly the same confirms the figure, whatever the cumulative ones say (Lase).
        wrong -= {(q, v) for q, v in wrong for w in values[q]
                  if (q, w) not in wrong and abs(v - w) <= QUARTER_OFF * abs(v)}
        if not wrong and tag not in {t for t, _ in moved}:
            continue

        def put_right(q, f) -> dict | None:
            """``f`` with the difference of the two cumulative facts that give the quarter as of the day it was filed
            (of the first ones where they came later). Of several pairs of spans the first one both of whose figures
            were filed by then is taken, and the next one where a pair gives none (#3170)."""
            day = f.get("filed") or ""
            sign, tried = other_sign(q, f["val"]), []
            for spans_of in cumulative[q]:
                facts_of = [sorted(spans[span], key=lambda f: (f.get("filed") or "", f.get("accn") or ""))
                            for span in spans_of]
                known = [[f for f in found if (f.get("filed") or "") <= day] for found in facts_of]
                by_then = [seen or found[:1] for seen, found in zip(known, facts_of)]
                restated = any(len({f["val"] for f in found}) > 1 for found in by_then)
                soon = [[f for f in found if f is found[0] or _gap(day, f.get("filed") or day) <= COPY_DAYS]
                        for found in facts_of] if day else facts_of
                tried.append((not all(known), [restated and [found[-1] for found in soon],
                                               [found[-1] for found in by_then]]))
            for pair in (sign, *(p for _, pairs in sorted(tried, key=lambda t: t[0]) for p in pairs)):
                right = -f["val"] if sign else pair[1]["val"] - pair[0]["val"] if pair else 0
                if right > 0 or right and two_sided:
                    return {**f, "val": right, "filed": max(day, *(x.get("filed") or "" for x in pair))}
            return None
        by_report = Counter(f.get("accn") for q in quarters for f in spans[q] if (q, f["val"]) in copies)
        tables |= {(f.get("accn"), q) for q in quarters for f in spans[q] if by_report[f.get("accn")] >= 3}
        found_moved |= {(tag, accn) for accn, n in by_report.items() if n >= 3}
        out = []
        for f in units["USD"]:
            q = (f.get("start"), f.get("end"))
            if (q, f.get("val")) not in wrong:
                others = {g["val"] for g in spans.get(q, ()) if g.get("accn") != f.get("accn")}
                if (tag, f.get("accn")) not in moved or months.get(q) != 3 or f["val"] in others or not (
                        others or cumulative.get(q)):
                    out.append(f)
            elif all((q, g["val"]) in off and (
                    (q, g["val"]) in wrong or not g["val"] or _gap(q[1], g.get("filed") or q[1]) > OWN_REPORT_DAYS)
                    for g in spans[q]):
                right = put_right(q, f)
                if right:
                    out.append(right)
                    computed.add((tag, f.get("accn"), *q, right["val"]))
        changed[tag] = {**body, "units": {**units, "USD": out}}
    if tables and not moved:
        gaap = _without_tables(gaap, tables)
        return _right_misdated_quarters({**facts, "facts": {**facts["facts"], "us-gaap": gaap}}, found_moved)
    if not changed:
        return facts
    # The same figure for the same quarter in the same report under another tag of the same field: a filing did give it.
    # Under a tag of another field it is chance (#3170).
    given = {(tag, f.get("accn"), f.get("start"), f.get("end"), f.get("val")) for tag, body in gaap.items()
             for f in ((body or {}).get("units") or {}).get("USD") or []}
    computed = {(tag, *fact) for tag, *fact in computed if not any(
        tag in tags and any((other, *fact) in given for other in tags if other != tag) for tags in FIELD_TAGS.values())}
    return {**facts, "computed_quarters": computed | set(facts.get("computed_quarters") or ()),
            "facts": {**facts["facts"], "us-gaap": {**gaap, **changed}}}


def _debt_gone(facts: dict, since: date, until: date) -> float:
    """The most debt the reports say left between two balance days (#3318): each repayment and each conversion into
    shares under ``CONVERTED_DEBT``, added up. Two tags can name one payment, and some filers give a
    payment a minus sign. ``since`` lets a transition period of six months count (Meridian, January 2020)."""
    gone: dict[str, float] = {}
    for tag, body in ((facts.get("facts") or {}).get("us-gaap") or {}).items():
        if tag.startswith("Repayments") or tag in CONVERTED_DEBT:
            for f in (body.get("units") or {}).get("USD") or []:
                start = _day(f.get("start"))
                if start and start >= since and _day(f.get("end")) == until and f.get("val") is not None:
                    gone[tag] = max(abs(f["val"]), gone.get(tag, 0))
    return sum(gone.values())


def _paid_down(last: dict, now: dict, owed: dict[str, float], facts: dict | None) -> bool:
    """Whether the filer's own figures leave room for the fall from ``last``'s debt to ``now``'s. ``facts`` None: the
    reports are not in USD or not us-gaap, so nothing judges the year."""
    if facts is None:
        return True
    fall, before, after = last["value"] - now["value"], str(last["period_end"]), str(now["period_end"])
    return (_debt_gone(facts, last["period_end"], now["period_end"]) >= fall
            or (before in owed and after in owed and owed[before] - owed[after] >= fall))


def _borrowed(facts: dict, since: date, until: date) -> float:
    """The debt the reports say came in between two balance days, added up as ``_debt_gone`` is; a line that nets the two
    (``ProceedsFromRepaymentsOf...``) counts with its sign, on the longest span: the quarter alone is a part of it."""
    came: dict[str, float] = {}
    net: dict[str, tuple[date, float]] = {}
    for tag, body in ((facts.get("facts") or {}).get("us-gaap") or {}).items():
        if tag.startswith("ProceedsFrom") and any(w in tag for w in NEW_DEBT) and not any(w in tag for w in NO_NEW_DEBT):
            for f in (body.get("units") or {}).get("USD") or []:
                start = _day(f.get("start"))
                if start and start >= since and _day(f.get("end")) == until and f.get("val") is not None:
                    if not tag.startswith("ProceedsFromRepaymentsOf"):
                        came[tag] = max(abs(f["val"]), came.get(tag, 0))
                    elif start <= net.get(tag, (start,))[0]:
                        net[tag] = start, f["val"]
    return sum(came.values()) + sum(val for _, val in net.values())


def _paid_back(last: dict, now: dict, owed: dict[str, float], facts: dict | None) -> bool:
    """Whether a quarter's fall from the yearly ``last`` is what the cash flow statement says was paid back, less what
    was borrowed anew, within ``PAID_BACK`` (#3479): XPEL's credit line went from 26 m to 13 m by June 2023. Narrower than
    ``_paid_down``, which only leaves room: of the 97 quarters with that room 46 were a part of the debt. No proof where
    what the filer owes in all rose by that debt or more (American Homes 4 Rent 2014: the line fell, a loan of 993 m came)."""
    if facts is None:
        return False
    fall, before, after = last["value"] - now["value"], owed.get(str(last["period_end"])), owed.get(str(now["period_end"]))
    span = facts, last["period_end"], now["period_end"]
    return (abs(_debt_gone(*span) - _borrowed(*span) - fall) <= PAID_BACK * fall
            and bool(before and after) and after - before < last["value"])


def _one_sheet_one_debt(debt: list[dict]) -> None:
    """Gives a year and the quarter that ends it one total debt where the balance sheet proved one of them (``_all_kinds``,
    #3471): the two are read from different reports, and only one may name every kind (Applied Optoelectronics 2024: 161.2 m
    and 26.7 m). The year's counts where both are proven; a total that is not stays where it is the larger."""
    quarters = {r["period_end"]: r for r in debt if r["period_type"] == QUARTERLY and not r["withheld"]}
    for year in debt:
        quarter = quarters.get(year["period_end"]) if year["period_type"] == ANNUAL and not year["withheld"] else None
        if quarter and (year["proven"] or quarter["proven"]):
            right, other = (year, quarter) if year["proven"] else (quarter, year)
            if other["proven"] or right["value"] > other["value"]:
                other.update({k: v for k, v in right.items() if k not in ("period_type", "fiscal_year")},
                             fallback=year["fallback"] and quarter["fallback"])


def _year_end_debt(rows: list[dict], owed: dict[str, float], facts: dict | None) -> list[dict]:
    """``rows`` with the quarters' total debt held against the yearly balance sheet (#2857). A yearly total counts only
    when the debt lines of #239 gave it, never a fallback one. Before that ``_one_sheet_one_debt``.

    **The same day** is the same balance sheet, so a quarter with no total of its own takes the year's (ORCL 31 May 2026:
    129.5 bn, where the quarter's facts gave none), and so does one with a smaller fallback total. A larger one stays,
    and where it is more than ``PART_OF_DEBT`` times the year's it is the year's too: the 10-K's ``LongTermDebt`` is then
    one part (Host Hotels 2025: 5,077 m beside 1,274 m; #2978). The quarters beside it are no judge: they name the same
    part (Sachem Capital 2018: 0.3 m, while its credit line of 27.2 m stands on the 10-K's own sheet). It holds where a
    later 10-K names less for the year too: that was no restatement but another line (GEE Group 2017: 22.3 m beside 60.9 m;
    Rollins 2019: the 203 m of the year after beside 291.5 m; Ligand 2013: 0 beside 9.1 m).

    **Any other quarter** loses a fallback total when the newest yearly total of the last ``YEAR_DEBT_DAYS`` is at least
    ``YEAR_DEBT_TIMES`` as large: one note issue is then read as the whole (ORCL 30 Nov 2026: senior notes of 9.95 bn).
    It stays where the payments of those months are the fall (``_paid_back``, #3479).
    Judged by the next balance of the #239 lines, on 6,435 filers, 25 Dec 2026: 374 such totals were too low, 45 right (a
    real paydown) and 4 too high. From 1.5 to 2 times it was 140 against 59, so that band stays.

    **A year** loses its fallback total the same way, but only where the filer cannot have paid that much down
    (``_paid_down``, #3318): InterGroup's year to June 2026 names only a mortgage of 1.8 m that was repaid in 2025; the
    193.2 m it owes stand under tags of its own. Counted on 5,885 filers, 29 Dec 2026: 21 years. Without that proof it was
    71, real paydowns among them (LightPath 2026). Where last year's own total is ``withheld``, a quarterly sheet of that
    day judges instead, a quarter too (CISO 2021: 6.3 m, not 14.6 m; #3376). A filer not in USD or not us-gaap is not judged.

    **A yearly total above all the filer owes** (``withheld``, #3187) is not served, and judges the quarters all the same:
    else a small part of a real debt would take its place (InterGroup 30 June 2024: 2.4 m of 226 m at face value). A
    quarter's total above all it owes (Hyperion DeFi 2021: 14.7 m) takes a smaller year of the same day with it."""
    debt = [r for r in rows if r["field"] == "total_debt"]
    _one_sheet_one_debt(debt)
    years = sorted((r for r in debt if r["period_type"] == ANNUAL and not r["fallback"]), key=lambda r: r["period_end"])
    by_day = {r["period_end"]: r for r in years}
    quarters = {r["period_end"] for r in rows if r["period_type"] == QUARTERLY and r["field"] == "total_assets"}
    named = {r["period_end"]: r for r in debt if r["period_type"] == QUARTERLY and not (r["fallback"] or r["withheld"])}
    told = {r["period_end"] for r in debt if r["period_type"] == QUARTERLY and not r["withheld"]}
    whole = {r["period_end"]: r for r in debt if r["period_type"] == QUARTERLY and r["fallback"]
             and not (r["withheld"] and r["period_end"] in told) and (year := by_day.get(r["period_end"])) and not year.get("withheld") and r["value"] > PART_OF_DEBT * year["value"]}
    out, answered = [], set()
    for r in rows:
        if r.get("withheld"):
            continue
        if r["field"] == "total_debt" and r is by_day.get(r["period_end"]) and r["period_end"] in whole:
            r = {**whole[r["period_end"]], "period_type": ANNUAL, "fiscal_year": r["fiscal_year"]}
            if r["withheld"]:
                continue
        if r["field"] == "total_debt" and r["fallback"]:
            yearly, same = r["period_type"] == ANNUAL, by_day.get(r["period_end"])
            if not yearly and same is not None and same["value"] > r["value"] and r["period_end"] in quarters:
                continue
            last = next((y for y in reversed(years) if y["period_end"] < r["period_end"]), None)
            if last is not None and last["withheld"]:
                last = named.get(last["period_end"], last)
            if (same is None and last is not None and (r["period_end"] - last["period_end"]).days <= YEAR_DEBT_DAYS
                    and last["value"] >= YEAR_DEBT_TIMES * r["value"]
                    and not (_paid_down if yearly else _paid_back)(last, r, owed, facts)):
                continue
        if r["field"] != "total_debt" or r["period_type"] != QUARTERLY:
            out.append(r)
            continue
        answered.add(r["period_end"])
        out.append(r)
    out += [{**by_day[day], "period_type": QUARTERLY, "fiscal_year": None} for day in sorted(quarters & set(by_day) - answered)
            if not whole.get(day, by_day[day])["withheld"]]
    for r in out:
        for key in ("fallback", "withheld", "proven"):
            r.pop(key, None)
    return out


STATEMENT_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT", "10-KT/A", "10-QT", "10-QT/A",
                             "20-F", "20-F/A", "40-F", "40-F/A"})
# One of these makes a period of the old standard a statement (``_old_standard``).
STATEMENT_LINES = frozenset({"revenue", "net_income", "total_assets"})
# The served fields: the extraction's, total debt and EPS.
FIELDS = tuple(sec_edgar.CONCEPTS) + ("total_debt",) + tuple(EPS_CONCEPTS)

FACT = [("cik", "TEXT"), ("field", "TEXT"), ("period_type", "TEXT"), ("fiscal_year", "INTEGER"),
        ("period_start", "DATE"), ("period_end", "DATE"), ("value", "DOUBLE"), ("unit", "TEXT"), ("accn", "TEXT"),
        ("filed", "DATE"), ("form", "TEXT"), ("derived", "BOOLEAN"), ("preliminary", "BOOLEAN"),
        ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT"),
        ("first_value", "DOUBLE"), ("first_accn", "TEXT"), ("first_filed", "DATE")]
COMPANY = [("cik", "TEXT"), ("entity_name", "TEXT"), ("is_us", "BOOLEAN"), ("non_usd_units", "TEXT"),
           ("us_gaap", "BOOLEAN"), ("facts_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def _day(text) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10]) if text else None
    except ValueError:
        return None


class _Index:
    """What the facts say about every accession and fact span: the form of an accession, per ``(concept, start,
    end)`` the newest ``(filed, accn)`` and the USD value that newest filing gave (``start`` is ``""`` for an
    instant), and per ``(concept, end)`` the newest of any span ending that day. A quarter, its fiscal year and the
    balance sheet can all end on one day, so a lookup asks for its own span first (the Opus review's N5). Per
    ``(concept, start, end, unit)`` also the oldest ``(filed, accn, value)``: the first-reported value (#277 A2).
    ``basis``: ``(accn, end, value)`` to the ``basis`` ``_in_usd`` gave the fact (#2840). ``owed``: ``_most_owed``.
    ``da_in_reports``: what each annual report gave a D&A line (``DA_LINES``) on a span, in USD (#3344). ``due``: ``_falling_due``.
    ``sheets``: the days with a balance sheet that parts the current liabilities (``_kinds_apart``)."""

    def __init__(self, facts: dict):
        self.form: dict[str, str] = {}
        self.at_end: dict[tuple[str, str], tuple[str, str]] = {}
        self.at_span: dict[tuple[str, str, str], tuple[str, str]] = {}
        self.usd_at_span: dict[tuple[str, str, str], float] = {}
        self.first_at_span: dict[tuple[str, str, str, str], tuple[str, str, float]] = {}
        self.basis: dict[tuple, str] = {}
        self.da_in_reports: dict[tuple[str, str, str], dict[str, float]] = {}
        da_tags = {c for line in DA_LINES for c in line}
        self.owed = _most_owed(facts)
        self.due = _falling_due(facts)
        self.sheets: set[str] = set()
        computed = facts.get("computed_quarters") or ()      # #3120: no filing gave these, so none is a first report
        for taxonomy in (facts.get("facts") or {}).values():
            for concept, body in (taxonomy or {}).items():
                for unit, units in ((body or {}).get("units") or {}).items():
                    for f in units or []:
                        accn, filed, end = f.get("accn"), f.get("filed") or "", f.get("end") or ""
                        if accn and f.get("form"):
                            self.form.setdefault(accn, f["form"])
                        if not (accn and filed and end):
                            continue
                        if concept == "LiabilitiesCurrent":
                            self.sheets.add(end)
                        if (filed, accn) > self.at_end.get((concept, end), ("", "")):
                            self.at_end[(concept, end)] = (filed, accn)
                        if f.get("basis"):
                            self.basis[(accn, _day(end), f.get("val"))] = f["basis"]
                        span = (concept, f.get("start") or "", end)
                        val = f.get("val")
                        if isinstance(val, (int, float)) and (filed, accn) < self.first_at_span.get(
                                span + (unit,), ("~", "~", 0.0))[:2] and (concept, accn, *span[1:], val) not in computed:
                            self.first_at_span[span + (unit,)] = (filed, accn, float(val))
                        if concept in da_tags and unit == "USD" and f.get("form") in _ANNUAL_FORMS and isinstance(val, (int, float)):
                            self.da_in_reports.setdefault(span, {})[accn] = float(val)
                        held = self.at_span.get(span, ("", ""))
                        # The USD copy of a converted fact (``_in_usd``) carries the same filing as its original
                        # unit, which comes first: it still gives the span its USD value (#2434).
                        if (filed, accn) > held or ((filed, accn) == held and unit == "USD" and span not in self.usd_at_span):
                            self.at_span[span] = (filed, accn)
                            if unit == "USD" and isinstance(f.get("val"), (int, float)):
                                self.usd_at_span[span] = float(f["val"])
                            else:
                                self.usd_at_span.pop(span, None)

    def newest(self, concepts, end: str | None, start: str | None = None) -> tuple[str, str] | None:
        """The newest ``(filed, accn)`` of ``concepts`` over ``start`` (None: an instant) to ``end``; when the facts
        hold no such span, the newest of any span ending on ``end``."""
        if not end:
            return None
        found = [self.at_span[(c, start or "", end)] for c in concepts if (c, start or "", end) in self.at_span]
        found = found or [self.at_end[(c, end)] for c in concepts if (c, end) in self.at_end]
        return max(found) if found else None


def _first(index: _Index, concepts, unit: str, start, end, served: tuple[str, str] | None, value=None) -> dict:
    """The first-reported columns of a served value (#277 A2): the oldest filing of the same span, in the tag the
    served filing used (else the first of ``concepts`` that has the span). Where that filing uses two, the one that
    gives ``value`` (Entergy, #3337). Empty when the facts hold no such span."""
    spans = [(c, start or "", str(end), unit) for c in concepts if (c, start or "", str(end), unit) in index.first_at_span]
    if not spans:
        return {}
    used = [s for s in spans if index.at_span.get(s[:3]) == served] or spans[:1]
    own = next((s for s in used if index.usd_at_span.get(s[:3]) == value), used[0])
    filed, accn, value = index.first_at_span[own]
    return {"first_value": value, "first_accn": accn, "first_filed": _day(filed)}


def _newer(a: tuple[str, str] | None, b: tuple[str, str] | None) -> tuple[str, str] | None:
    return max(x for x in (a, b) if x) if (a or b) else None


def _rows_of(facts: dict, rec: dict, period_type: str, index: _Index, counts: dict,
             ifrs: bool = False) -> list[dict]:
    """The fact rows of one extracted record (an annual year or a quarter); ``ifrs``: read from ifrs-full."""
    quarterly = period_type == QUARTERLY
    ends = {} if quarterly else (rec.get("period_ends") or {})
    starts = rec.get("period_starts") or {}
    filed, accn = rec.get("filed") or {}, rec.get("accn") or {}
    derived = set(rec.get("derived") or [])
    fiscal_year = None if quarterly else int(rec["fiscal_year"])
    out: dict[str, dict] = {}
    prov: dict[str, tuple[str, str] | None] = {}
    # A derived gross profit takes its provenance from revenue and cost, so it comes last.
    order = sorted(sec_edgar.CONCEPTS, key=lambda f: f == "gross_profit")
    for field in order:
        concepts, unit = sec_edgar.CONCEPTS[field]
        if field == "cash":      # one tag group per period (#2063 T13), or a mapped value's first report moves to ``Cash``
            concepts = [c for c in concepts if (c in sec_edgar._CASH_ADD_ONLY) == bool(rec.get("cash_add_only"))]
        if field == "revenue" and rec.get("revenue_regulated"):
            concepts = [sec_edgar._REGULATED_REVENUE]
        income_from = rec.get("net_income_from") if field == "net_income" else None
        if field == "net_income" and income_from != sec_edgar.LESS_MINORITY:      # one of its two tags, never the other's report
            concepts = concepts[1:] if income_from else concepts[:1]
        value = rec.get(field)
        if value is None:
            continue
        end = rec["period"] if quarterly else ends.get(field)
        if end is None:
            # A field the record keeps no end for (the bank top lines, ``_OMIT_WHEN_ABSENT``): its own series' end.
            end = _annual_end(facts, rec, concepts, unit)
        if field in filed and field in accn:
            p = (filed[field], accn[field])
        elif field == "gross_profit" and rec.get("gross_profit_derived"):
            uncorrected = rec.get("gross_profit_from")      # the other one is not the served figure (#3140)
            p = prov.get(uncorrected) if uncorrected else _newer(prov.get("revenue"), prov.get("cost_of_revenue"))
            derived.add(field)
        else:
            p = index.newest(concepts, end, starts.get(field))
        # A net income computed from two tags was first reported by no filing.
        no_first = field in derived or income_from == sec_edgar.LESS_MINORITY
        prov[field] = p
        if p is None or end is None:
            counts["no_provenance"] = counts.get("no_provenance", 0) + 1
            continue
        out[field] = {"field": field, "period_type": period_type, "fiscal_year": fiscal_year,
                      "period_start": _day(starts.get(field)), "period_end": _day(end), "value": float(value),
                      "unit": unit, "accn": p[1], "filed": _day(p[0]), "form": index.form.get(p[1]),
                      "derived": field in derived,
                      **({} if no_first else _first(index, concepts, unit, starts.get(field), end, p, float(value)))}
    da = None if rec.get("depreciation_suspect") else _depreciation(out, index)
    if da:
        out["depreciation"] = da
    balance_end = rec["period"] if quarterly else ends.get("total_assets")
    found = _debt_lines(out, index, balance_end, ifrs)
    # A total that is too large is not served, but ``_year_end_debt`` still holds the others against it.
    fits = _within_liabilities(found, index)
    terms = fits or found
    court = _tagged(index, IN_COURT, balance_end)
    if terms and not (court and court["value"] > 0 and not any(r["value"] for r in terms)):
        newest = max(terms, key=lambda r: (r["filed"], r["accn"]))
        out["total_debt"] = {"field": "total_debt", "period_type": period_type, "fiscal_year": fiscal_year,
                             "period_start": None, "period_end": max(r["period_end"] for r in terms),
                             "value": sum(r["value"] for r in terms), "unit": "USD", "accn": newest["accn"],
                             "filed": newest["filed"], "form": newest["form"], "derived": True,
                             # Taken off again by ``_year_end_debt``, which needs to know which pass answered.
                             "fallback": any(r["field"] in FALLBACK_DEBT_LINES for r in terms),
                             "proven": any(r.get("proven") for r in terms),
                             "withheld": not fits}
    return list(out.values())


def _ytd_rows(quarterly: list[dict], index: _Index, counts: dict) -> list[dict]:
    """The filer's 6- and 9-month year-to-date facts (``rec["ytd"]``) of the quarters whose year to date has a quarter
    missing for that field, so the discrete quarters cannot add up to it (CRMD: no Q1 2024 revenue fact)."""
    out = []
    for rec in quarterly:
        for field, ytd in (rec.get("ytd") or {}).items():
            months = int(ytd.get("months") or 0)
            if months not in (6, 9) or field not in sec_edgar.CONCEPTS:
                continue
            start, end = ytd.get("start"), rec["period"]
            if not start:
                continue
            held = [q for q in quarterly if q.get(field) is not None and start <= str(q["period"]) <= end
                    and str((q.get("period_starts") or {}).get(field) or "") >= start]
            if len(held) >= months // 3:
                continue
            concepts, unit = sec_edgar.CONCEPTS[field]
            if field == "revenue" and rec.get("revenue_regulated"):
                concepts = [sec_edgar._REGULATED_REVENUE]
            # The fact itself (Gemini review of #2099): its own span, the tag whose value it is, never another tag's
            # filing or a span merely ending that day.
            spans = [(c, start, end) for c in concepts if (c, start, end) in index.at_span]
            same = [index.at_span[s] for s in spans if index.usd_at_span.get(s) == float(ytd["val"])]
            p = max(same or [index.at_span[s] for s in spans], default=None)
            if p is None:
                counts["no_provenance"] = counts.get("no_provenance", 0) + 1
                continue
            out.append({"field": field, "period_type": YTD, "fiscal_year": None, "period_start": _day(start),
                        "period_end": _day(end), "value": float(ytd["val"]), "unit": unit, "accn": p[1],
                        "filed": _day(p[0]), "form": index.form.get(p[1]), "derived": False})
    return out


# The balances whose presence means a filer has something to amortize (#271, avo 8 Nov 2026).
INTANGIBLE_BALANCES = ("Goodwill", "IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet",
                       "IndefiniteLivedIntangibleAssetsExcludingGoodwill", "IntangibleAssetsNetIncludingGoodwill")


def _depreciation(out: dict[str, dict], index: _Index) -> dict | None:
    """The D&A row when the extraction's two rungs gave none for the period (#271): rung 3
    ``DepreciationAndAmortization``, else rung 4 ``Depreciation`` + ``AmortizationOfIntangibleAssets`` of the same
    span, each line read once. ``Depreciation`` alone is the whole D&A only when the filer holds no goodwill or
    intangible balance (``INTANGIBLE_BALANCES``, none tagged or all zero) on the period's end: there is then
    nothing to amortize (avo, 8 Nov 2026: 305 of the 384 rung-4 filers with no amortization line). A negative line is
    never summed, and the sum is ``derived`` only when a line is (a YTD difference), so a sum of two reported
    quarters stays in the board's TTM. The caller skips a period the extraction flagged ``depreciation_suspect``."""
    if "depreciation" in out:
        return None
    if "depreciation_and_amortization" in out:
        return {**out["depreciation_and_amortization"], "field": "depreciation"}
    dep, amort = out.get("depreciation_tangible"), out.get("amortization_intangibles")
    if dep and not amort and dep["value"] >= 0:
        end = dep["period_end"].isoformat()
        held = {c: r["value"] for c in INTANGIBLE_BALANCES if (r := _tagged(index, c, end))}
        # Without a balance that is amortized tagged as zero the other periods are asked (``_drop_narrow_quarters``).
        ended = held.keys() - {"Goodwill", "IndefiniteLivedIntangibleAssetsExcludingGoodwill"}
        return None if any(held.values()) else {**dep, "field": "depreciation", "alone": not ended}
    if (not dep or not amort or dep["value"] < 0 or amort["value"] < 0
            or (dep["period_start"], dep["period_end"]) != (amort["period_start"], amort["period_end"])):
        return None
    newest = max((dep, amort), key=lambda r: (r["filed"], r["accn"]))
    return {**newest, "field": "depreciation", "value": dep["value"] + amort["value"],
            "derived": dep["derived"] or amort["derived"], "first_value": None, "first_accn": None, "first_filed": None}


# #2172 (K1, avo 14 Dec 2026 "K1 A"): a year's D&A narrower than its four quarters, where the annual report itself
# tags a wider line on the year. JAZZ FY2025: `DepreciationDepletionAndAmortization` 41.6 m, the tangible part, tagged
# on the 10-K only, against four quarters of `Depreciation` + `AmortizationOfIntangibleAssets` (696.3 m), a sum the
# 10-K tags on the year too (41.636 + 654.661 m). Research R3 on the newest year of 3,455 companies: 51 of the 170 years
# off by more than 2 % land inside it, none is lowered. The lines, in the extraction's rung order (``_depreciation``).
DA_LINES = (("DepreciationDepletionAndAmortization",), ("DepreciationAmortizationAndAccretionNet",),
            ("DepreciationAndAmortization",), ("Depreciation", "AmortizationOfIntangibleAssets"))
DA_TOLERANCE = 0.02


def _da_on_span(index: _Index, concepts: tuple[str, ...], start: str,
                end: str) -> tuple[float, tuple[str, str], set[float]] | None:
    """A D&A line an annual report tags on ``start``-``end``: ``(value, newest (filed, accn), every value an annual
    report gave it)``, a two-tag line only when both are tagged on that span and neither is negative (never a sum the
    filer did not tag); None otherwise."""
    parts = [(index.usd_at_span.get((c, start, end)), index.at_span.get((c, start, end))) for c in concepts]
    if any(v is None or p is None or v < 0 or index.form.get(p[1]) not in _ANNUAL_FORMS for v, p in parts):
        return None
    value, given = sum(v for v, _ in parts), [index.da_in_reports.get((c, start, end), {}) for c in concepts]
    return value, max(p for _, p in parts), {value} | {
        sum(g[accn] for g in given) for accn in given[0] if all(g.get(accn, -1) >= 0 for g in given)}


def _widen_year_da(rows: list[dict], index: _Index) -> None:
    """The one-way rule of #2172, on ``rows`` in place: a year's ``depreciation`` whose four quarters add up to more
    than ``DA_TOLERANCE`` above it takes the wider line its annual report tags on the year's own span, when that line
    is within ``DA_TOLERANCE`` of the four quarters. Never lower (the line must be larger), never without four
    quarters, never a line the quarters do not add up to (LFUS: wide quarters, no such line on the 10-K, untouched).
    The line is held against the quarters in every value an annual report gave it, and served in its newest: a last
    quarter nobody files is the year less nine months as they stood before a restatement, so Salesforce's four of the
    year to January 2018 add up to the 752.6 m of the first report and not to the 784 m of the next (#3344). The
    quarters count as they were first reported too (Better Home & Finance 2025). Where an older value of the year's own
    line fits the quarters, that line was restated and is theirs: another line must then fit as it stands today.
    shortcut: "the quarters use that line" is read as "the four quarters add up to it", not by each quarter's tag;
    one year in the research differs (XAIR, lifted 3.1 -> 3.25 m against quarters of 3.2 m)."""
    quarters = [r for r in rows if r["field"] == "depreciation" and r["period_type"] == QUARTERLY]
    for year in (r for r in rows if r["field"] == "depreciation" and r["period_type"] == ANNUAL):
        start, end = year.get("period_start"), year.get("period_end")
        if start is None or end is None:
            continue
        held = {q["period_end"]: q for q in quarters if start < q["period_end"] <= end}
        total = sum(q["value"] for q in held.values())
        if len(held) != 4 or total <= 0 or total <= year["value"] * (1 + DA_TOLERANCE):
            continue
        first_total = sum(q["value"] if q.get("first_value") is None else q["first_value"] for q in held.values())

        def off(value: float) -> float:
            return min(abs(value / t - 1) for t in (total, first_total) if t > 0)
        lines = [(c, *hit) for c in DA_LINES if (hit := _da_on_span(index, c, start.isoformat(), end.isoformat()))]
        own = any(value == year["value"] and min(map(off, given)) <= DA_TOLERANCE for _, value, _, given in lines)
        # Only a line filed with the served year or later: a restated year is never lifted back to an older 10-K's
        # line (Fable review of PR 2232, F4).
        wider = [hit for hit in lines
                 if hit[1] > year["value"] and min(map(off, [hit[1]] if own else hit[3])) <= DA_TOLERANCE
                 and (year.get("filed") is None or _day(hit[2][0]) >= year["filed"])]
        if not wider:
            continue
        # A line that fits as it stands today goes before one that fits only as an older report gave it.
        concepts, value, p, _ = min(wider, key=lambda w: now if (now := abs(w[1] / total - 1)) <= DA_TOLERANCE
                                    else 1 + min(map(off, w[3])))
        first = {"first_value": None, "first_accn": None, "first_filed": None}
        if len(concepts) == 1:
            first.update(_first(index, concepts, "USD", start.isoformat(), end.isoformat(), p))
        year.update(value=value, accn=p[1], filed=_day(p[0]), form=index.form.get(p[1]), derived=False, **first)


def _drop_narrow_quarters(rows: list[dict], index: _Index) -> list[dict]:
    """``rows`` without a quarter's ``depreciation`` that is the ``Depreciation`` line alone (``_depreciation``) at a
    company whose other periods show that this line leaves something out (#3339): unknown is right there. IDACORP names
    its whole D&A for six months only, and with the first quarter's report missing April to June 2026 was served as
    66.3 m of depreciation beside quarters that hold the amortization too.

    The witnesses are its year, the year before, the quarters beside it and the one a year ago, where they file both
    lines; another quarter of ``Depreciation`` alone is none. A quarter whose intangible assets are tagged as zero is not
    asked: the amortization has ended. One of them within ``DA_TOLERANCE`` of that line keeps the quarter, and so does
    having no witness: a company without a wider line keeps ``Depreciation`` (#271). So does its own year to date where one
    report gives both lines and the wider one is no larger (Seadrill, June 2023); a line restated by a later report proves
    nothing beside the other one of before (Lucky Strike, December 2020). A wider line of just a thousand times the other one is the same figure in a wrong
    unit (InspireMD's years: 476 m of dollars beside 476,000)."""
    alone = [r for r in rows if r.pop("alone", False) and r["period_type"] == QUARTERLY]
    if not alone:
        return rows
    narrow = {(r["period_type"], r["period_end"]): r["value"] for r in rows if r["field"] == "depreciation_tangible"}
    mine = {id(q) for q in alone}
    def alike(wide: float, line: float) -> bool:
        return wide <= line * (1 + DA_TOLERANCE) or abs(wide - 1000 * line) <= DA_TOLERANCE * 1000 * line
    witnesses = [(r, alike(r["value"], narrow[key])) for r in rows
                 if r["field"] == "depreciation" and id(r) not in mine and (key := (r["period_type"], r["period_end"])) in narrow]
    low, high = sec_edgar._QUARTER_DAYS

    def told(r: dict, quarter: dict) -> bool:
        days = (quarter["period_end"] - r["period_end"]).days
        if r["period_type"] == ANNUAL:
            return -300 < days <= 380
        return low <= abs(days) <= high or 350 <= days <= 380

    def to_date(quarter: dict) -> bool:
        end = quarter["period_end"].isoformat()
        lines = [k for k in index.usd_at_span if (k[0], k[2]) == ("Depreciation", end)]
        return any(alike(index.usd_at_span[wide], index.usd_at_span[k]) for k in lines for line in DA_LINES[:3]
                   if (wide := (*line, *k[1:])) in index.usd_at_span and index.at_span[wide] == index.at_span[k])
    out = set()
    for q in alone:
        near = [same for r, same in witnesses if told(r, q)]
        if near and not any(near) and not to_date(q):
            out.add(id(q))
    return [r for r in rows if id(r) not in out]


def _drop_property_income(rows: list[dict], index: _Index) -> list[dict]:
    """``rows`` without the ``ebit`` of a property owner whose ``OperatingIncomeLoss`` is its property income: rent less
    the costs of the buildings, before depreciation and overhead (#2749: HIW, REG, SLG, AVB).

    Asked per year, never per quarter: a sale gain inside one quarter looks the same (FRT, UDR). A year is property
    income when its figure lies at least 0.9 times the depreciation above revenue less all costs, and at least half of it
    above pretax profit plus interest where those are tagged; without a cost line, 0.9 times above the latter. When the
    two newest years that can be asked both are, the figure is not served from the first year of that run on, quarters
    included. Counted on 25 Dec 2026: 20 filers. Unknown is right here: which costs are left out differs by filer."""
    years: dict[int, dict[str, dict]] = {}
    for r in rows:
        if r["period_type"] == ANNUAL and r["field"] in ("ebit", "revenue", "depreciation"):
            years.setdefault(r["fiscal_year"], {})[r["field"]] = r
    if not any((t, str(y["ebit"]["period_end"])) in index.at_end for y in years.values() if "ebit" in y for t in PROPERTY_TAGS):
        return rows

    def property_income(year: dict[str, dict]) -> bool | None:
        ebit, revenue, da = (year.get(f) for f in ("ebit", "revenue", "depreciation"))
        if not (ebit and revenue and da) or ebit["value"] <= 0 or da["value"] <= 0:
            return None

        def tagged(concepts) -> float | None:
            spans = ((c, str(ebit["period_start"]), str(ebit["period_end"])) for c in concepts)
            return next((index.usd_at_span[k] for k in spans if k in index.usd_at_span), None)
        costs, before_tax = tagged(ALL_COSTS), tagged(PROFIT_BEFORE_TAX)
        above_tax = None if before_tax is None else (
            ebit["value"] - before_tax - (tagged(sec_edgar.CONCEPTS["interest_expense"][0]) or 0))
        if costs is None:
            return None if above_tax is None else above_tax >= 0.9 * da["value"]
        return (ebit["value"] - (revenue["value"] - costs) >= 0.9 * da["value"]
                and (above_tax is None or above_tax >= 0.5 * da["value"]))
    run = []
    for year in sorted(years, reverse=True):
        answer = property_income(years[year])
        if answer is False:
            break
        if answer:
            run.append(years[year]["ebit"])
    if len(run) < 2:
        return rows
    since = run[-1]["period_start"] or run[-1]["period_end"]
    return [r for r in rows if r["field"] != "ebit" or r["period_end"] < since]


def _cover_counts(facts: dict) -> list[tuple]:
    """``[(day, shares, accn)]`` of the filer's cover pages: the count it states beside its weighted averages."""
    units = ((facts.get("facts") or {}).get("dei") or {}).get("EntityCommonStockSharesOutstanding") or {}
    return [(day, f["val"], f.get("accn")) for f in (units.get("units") or {}).get("shares") or []
            if (f.get("val") or 0) > 0 and (day := _day(f.get("end")))]


def _share_units(rows: list[dict], counts: dict, covers: list[tuple] = ()) -> None:
    """Share counts a filer wrote in thousands or millions, or as many times too large, put right on ``rows`` in place and
    counted in ``counts["share_units"]`` (#3000: TEM's 181,311 shares gave an EPS of -1,044).

    Net income over EPS is the count in shares. Where it is a scale of ``sec_edgar.SHARE_SCALES`` times the filed count
    (between half and twice that: a small EPS is rounded), one of the three figures has the wrong unit. The cover page
    nearest in time (``covers``) says which: the count is put right when that stands near the corrected one and not near
    the filed one, and left the other way round (Universe Pharmaceuticals: its money is a thousand times too large). Else
    the nearest periods before and after where the three agree say it in the same way (Halliburton, September 2022: EPS
    filed as 600,000), without those their own cover page contradicts (Great Southern, September 2019: profit and count
    both in thousands). Where they say neither, or there are none, a count too small is put right unless the profit is what is out
    of scale (above ``PROFIT_OVER_SIZE`` times both revenue and assets), the corrected count is no more than
    ``LEAST_SHARES`` (a company before its listing has 100 shares) or the filed one is ``WHOLE_COUNT`` or more (then the
    EPS or the profit can as well be the wrong one); a count too large is left. A reverse split keeps its
    counts: net income over EPS is each of them.

    Any other count follows when its nearest neighbours, once put right, are all the same scale away: no EPS beside it, or
    one in the wrong unit too (Taboola, September 2026: 60 a share)."""
    per_share = {"diluted_shares": "eps_diluted", "basic_shares": "eps_basic"}
    periods: dict[tuple, dict[str, dict]] = {}
    for r in rows:
        periods.setdefault((r["period_type"], r["period_end"]), {})[r["field"]] = r
    right, wrong, silent = [], [], []

    def near(values: list[float], count: float, times: float) -> bool:
        return any(1 / times < v / count < times for v in values)

    def cover(end) -> list[float]:
        near_by = [c for c in covers if abs((c[0] - end).days) <= COVER_DAYS]
        return [min(near_by, key=lambda c: abs((c[0] - end).days))[1]] if near_by else []

    for (_type, end), at in periods.items():
        for field, eps_field in per_share.items():
            count = at.get(field)
            if not count or count["value"] <= 0:
                continue
            eps, profit = ((at.get(f) or {}).get("value") or 0 for f in (eps_field, "net_income"))
            # An EPS of an older report than a count restated for a split says nothing of it (PMGC, 1 for 1,400).
            split = (at.get(eps_field) or count)["accn"] != count["accn"] and (first := count.get("first_value")) and not any(
                near([first], count["value"] * s, 1.05) for s in (1, *sec_edgar.SHARE_SCALES))
            ratio = profit / eps / count["value"] if eps and profit and not split else 0
            scale = next((s for s in (1, *sec_edgar.SHARE_SCALES) if 0.5 < ratio / s < 2), None)
            if scale == 1:
                if not any(near(cover(end), count["value"] * s, NEAR_COUNT) for s in sec_edgar.SHARE_SCALES):
                    right.append((end, count["value"]))
            elif scale:
                size = max((abs(at[f]["value"]) for f in ("revenue", "total_assets") if f in at), default=0)
                wrong.append((end, count, scale, not size or abs(profit) <= PROFIT_OVER_SIZE * size))
            else:
                silent.append((end, count))

    def beside(held: list[tuple], end) -> list[float]:
        sides = ([h for h in held if h[0] <= end], [h for h in held if h[0] > end])
        return [min(side, key=lambda h: abs((h[0] - end).days))[1] for side in sides if side]

    def scaled(count: dict, scale: float) -> None:
        filed = count["value"]
        count.update(value=filed * scale, derived=True)
        if count.get("first_value") and near([count["first_value"]], filed, NEAR_COUNT):
            count["first_value"] *= scale
        counts["share_units"] = counts.get("share_units", 0) + 1
    # A report whose own cover page bears out one of its counts as filed has another figure in the wrong unit, all through.
    kept = {count["accn"] for _end, count, scale, _sound in wrong for c in covers if c[2] == count["accn"]
            and near([c[1]], count["value"], NEAR_COUNT) and not near([c[1]], count["value"] * scale, NEAR_COUNT)}
    right += [(end, count["value"]) for end, count, _scale, _sound in wrong if count["accn"] in kept]
    held = list(right)
    for end, count, scale, sound in wrong:
        if count["accn"] in kept:
            continue
        filed = count["value"]
        for around in (cover(end), beside(right, end)):
            as_filed, corrected = near(around, filed, NEAR_COUNT), near(around, filed * scale, NEAR_COUNT)
            if corrected != as_filed:
                break
        if corrected != as_filed:
            put = corrected
        else:
            put = scale > 1 and sound and filed < WHOLE_COUNT and filed * scale > LEAST_SHARES
        if put:
            scaled(count, scale)
            held.append((end, count["value"]))
        else:
            silent.append((end, count))
    if len(held) == len(right):
        return
    for end, count in silent:
        around = beside(held, end)
        scale = next((s for s in sec_edgar.SHARE_SCALES
                      if all(0.5 < v / (count["value"] * s) < 2 for v in around)), None)
        if scale:
            scaled(count, scale)


def _debt_lines(out: dict[str, dict], index: _Index, balance_end: str | None, ifrs: bool = False) -> list[dict]:
    """The rows total debt sums (module docstring): each debt line of the balance sheet once, or none when no
    long-term line is tagged (a current line alone is not the whole, so the total stays unknown).

    Every line comes from the one balance sheet dated ``balance_end`` (the record's ``total_assets`` end; the newest
    debt line's end when it has none). An annual record is keyed by calendar year and each field keeps its own end,
    so a filer that moved its year end holds two balance dates in one record; a line of the other date is left out,
    as ``sec_edgar._fill_gross_profit`` leaves out a cost of another period (the Opus review's M1).

    Two passes (#737). The first reads the lines of #239; the second runs only when the first returns nothing, so its
    tags never move a total the first one gives. The second
    adds the fallback ladders (``FALLBACK_*``), the balances a filer may tag instead of ``LongTermDebtNoncurrent``
    and its neighbours. Measured on the stored companyfacts, 12 Nov 2026 (claude-coordinator
    ``notes/revenuechaser/2026-11-12_1400_fundamentals-tags-and-ifrs-measurement.md``): 654 scored fiscal years
    carry no total, and 104 of them carry one of these balances. The rule that a current line alone is not the
    whole is **kept** in both passes, so a year whose only fallback line is a current one still has no total.
    """
    if not ifrs and (bank := _bank_borrowings(index, balance_end)):
        return bank
    first = _lines_on_one_sheet(out, index, balance_end, DEBT_LINES, fallback=False, ifrs=ifrs)
    kinds = [] if ifrs else _kinds_apart(index, balance_end)
    if first:
        if not ifrs:
            large, several = _with_the_large_line(first, out, index), _all_kinds(first, kinds, out, index, balance_end)
            first = several if several and sum(r["value"] for r in several) > sum(r["value"] for r in large) else large
        first = _not_a_part(first, out, index)
        return _with_parts_left_out(first, index) if ifrs else _without_overlap(first, out)
    second = _lines_on_one_sheet(out, index, balance_end, DEBT_LINES + FALLBACK_DEBT_LINES, fallback=True,
                                 ifrs=ifrs)
    # A second-pass total of 0 would say "debt-free", which these tags cannot support: no line of the first pass
    # was tagged, so a zero here is the absence of a reading, not a filer's own zero. The total stays unknown.
    second = _all_kinds(second, kinds, out, index, balance_end) or second
    return _not_a_part(second, out, index) if sum(r["value"] for r in second) > 0 else []


def _bank_borrowings(index: _Index, end: str | None) -> list[dict]:
    """The borrowings of a bank on ``end``, all but its deposits, when its own balance sheet proves them (#3371).

    A bank has no line for its whole debt: overnight funds, advances, notes and subordinated debt stand beside each
    other, some of them twice (a detail and its sum). So a sum of ``BANK_BORROWINGS`` counts only where it is, to the
    thousand, all liabilities less the deposits less lines of ``BANK_OTHER``, and no other sum is. Else nothing: the
    rules for every other filer answer, as before. That deposits are left out and overnight money is not is our choice."""
    def lines(tags) -> dict[float, dict]:
        """One line per amount, in thousands."""
        found = [row for tag in tags if (row := _tagged(index, tag, end)) and row["value"] > 0]
        return {round(row["value"] / 1e3): row for row in reversed(found)}

    deposits, owed = _tagged(index, "Deposits", end), _tagged(index, "Liabilities", end)
    if not (deposits and owed and 0 < deposits["value"] < owed["value"]):
        return []
    rest, borrowed, other = round((owed["value"] - deposits["value"]) / 1e3), lines(BANK_BORROWINGS), lines(BANK_OTHER)
    others = {sum(some) for n in range(1, len(other) + 1) for some in itertools.combinations(other, n)}
    proven = {sum(some): some for n in range(len(borrowed), 0, -1) for some in itertools.combinations(borrowed, n)
              if rest - sum(some) in others}
    return [borrowed[amount] for amount in next(iter(proven.values()))] if len(proven) == 1 else []


def _later_debt(index: _Index, end: str) -> dict[float, dict]:
    """The lines of borrowed money due beyond the year on ``end``, one per amount; of the main tags the first alone, they
    hold each other (Cummins, June 2014). ``OTHER_DEBT`` counts only beside a line of other liabilities and no main
    tag: Ethan Allen, Balchem and Wabtec file those liabilities under it."""
    main = next((tag for tag in LATER_MAIN if (row := _tagged(index, tag, end)) and row["value"] > 0), None)
    found = [row for tag in [*filter(None, [main]), *LATER_DEBT] if (row := _tagged(index, tag, end)) and row["value"] > 0]
    rest = _tagged(index, "OtherLiabilitiesNoncurrent", end)
    return {row["value"]: row for row in reversed(found)
            if row["field"] != OTHER_DEBT or not main and rest and rest["value"] not in (0, row["value"])}


def _closing_debt(index: _Index, end: str) -> list[dict]:
    """The lines of ``_later_debt`` that are, together, all the filer borrowed beyond the year, where its own balance
    sheet proves it (#3471): with lines of ``LATER_OTHER`` they are to the dollar what it owes beyond the year, and no
    other set of them is. Two amounts within ``PART_OF_DEBT`` of each other can be one loan all the same."""
    later, owed, soon = (_tagged(index, tag, end) for tag in ("LiabilitiesNoncurrent", "Liabilities", "LiabilitiesCurrent"))
    if not (later or owed and soon):
        return []
    rest, sums = later["value"] if later else owed["value"] - soon["value"], [0.0]
    for amount in {row["value"] for tag in LATER_OTHER if (row := _tagged(index, tag, end)) and row["value"] > 0}:
        sums += [amount + other for other in sums if amount + other <= rest + 1]
    sums.sort()

    def closes(amount: float) -> bool:
        at = bisect.bisect_left(sums, rest - amount - 1)
        return at < len(sums) and sums[at] <= rest - amount + 1
    borrowed = _later_debt(index, end)
    proven = {round(sum(some)): some for n in range(len(borrowed), 0, -1)
              for some in itertools.combinations(borrowed, n) if closes(sum(some))}
    amounts = sorted(next(iter(proven.values()))) if len(proven) == 1 else []
    return [] if any(b <= PART_OF_DEBT * a for a, b in itertools.pairwise(amounts)) else [borrowed[a] for a in amounts]


def _kinds_apart(index: _Index, end: str | None) -> list[dict]:
    """The debts beyond the year that stand beside each other on ``end``, by the filer's own balance sheet
    (``_closing_debt``), or by its nearest one within ``YEAR_DEBT_DAYS`` that proves the same tags, of two as near the
    earlier (AMN Healthcare, September 2016: by December its credit line was paid). Two tags can be one loan (#737), so
    nothing less tells two loans from one named twice."""
    borrowed = _later_debt(index, end) if end and not _tagged(index, "Deposits", end) else {}
    if len(borrowed) < 2:
        return []
    found = _closing_debt(index, end)
    if not found:
        days = [day for day in index.sheets if day != end and abs(_gap(day, end)) <= YEAR_DEBT_DAYS]
        for day in sorted(days, key=lambda day: (abs(_gap(day, end)), day)):
            if proof := _closing_debt(index, day):
                tags = {row["field"] for row in proof}
                found = [row for row in borrowed.values() if row["field"] in tags]
                if len(found) < len(tags) or sum(row["value"] for row in found) > _beyond_the_year(index, end):
                    return []
                break
    return found


def _beyond_the_year(index: _Index, end: str) -> float:
    """The most the filer can owe beyond the year on ``end``."""
    later, soon = (_tagged(index, tag, end) for tag in ("LiabilitiesNoncurrent", "LiabilitiesCurrent"))
    return later["value"] if later else index.owed.get(end, 0) - (soon["value"] if soon else 0)


def _all_kinds(terms: list[dict], kinds: list[dict], out: dict[str, dict], index: _Index, end: str | None) -> list[dict]:
    """``kinds`` (``_kinds_apart``) with their parts due within the year, where that is more than ``terms``; else nothing.

    Lumentum, 28 Sep 2019: a secured loan of 483.1 m was served, beside convertible notes of 356.5 m and 6.2 m of the loan
    due within the year. A noncurrent line of the first pass must be one of them: OPKO's 3.0 m of 2024 is not, and its tag
    for the part due holds the whole 437.2 m. A 0 is no such line (Stem, June 2023: 0 beside 581 m), and a whole line can be
    less than all of them (Veritone, September 2025). ``DebtCurrent`` or ``LongTermDebtCurrent`` answers for every kind, as in
    ``_lines_on_one_sheet``; without them each kind has a tag of its own. A part due that is the line itself again is none: a
    credit line under both tags (Coffee Holding 2021: 3.8 m), or an amount that another report moved to the other tag (Idaho
    Strategic 2020; the sum of the lines, Creative Realities 2020). Two kinds may have one amount (Culp, CleanSpark)."""
    fields = {r["field"] for r in terms}
    if len(kinds) < 2 or fields & set(LONG_TERM_DEBT) and terms[0]["value"] and not any(_closes(terms[0]["value"], r["value"]) for r in kinds):
        return []
    day = _day(end)

    def line(*names: str) -> dict | None:
        """The first of ``names``, fields or tags, with an amount; a field a record lacks is read from its tags."""
        rows = ((out.get(f), *(_tagged(index, tag, end) for tag in sec_edgar.CONCEPTS.get(f, ((f,),))[0])) for f in names)
        return next((r for r in itertools.chain.from_iterable(rows) if r and r["period_end"] == day and r["value"] > 0), None)

    def part(due: dict | None, of: dict) -> dict | None:
        same = due and due["value"] == of["value"] and (due["accn"] != of["accn"] or of["field"] == "LongTermLineOfCredit")
        return None if same else due
    every, portion = line("debt_current"), line("lt_debt_current")
    if portion and portion["accn"] not in {r["accn"] for r in kinds} and _closes(portion["value"], sum(r["value"] for r in kinds)):
        portion = None
    if portion and portion["value"] not in {r["value"] for r in terms}:       # left out by the first pass for the same reason
        for r in kinds:
            portion = part(portion, r) if r["field"] in LATER_MAIN else portion
    parts = [every] if every else [*([portion] if portion else [
        part(line(*{**LATER_NOTES, **LATER_DEBT}.get(r["field"], ())), r) for r in kinds]),
        line("short_term_borrowings", COMMERCIAL_PAPER, "short_term_bank_loans")]
    soon = list({r["value"]: r for r in parts if r}.values())       # one amount is one debt (#2978)
    other = _best_of({f: r for f, r in out.items() if r["period_end"] == day and r["value"] not in {k["value"] for k in kinds}},
                     ("convertible_debt_current", *FALLBACK_CURRENT_DEBT))
    if not every and other and other["value"] > sum(r["value"] for r in soon):
        soon = [other]
    answered = terms[0]["field"] if terms else FALLBACK_LONG_TERM_DEBT[0]      # tells ``_year_end_debt`` which pass it was
    lines = [{**r, "field": answered, "proven": True} for r in kinds + soon]
    return lines if sum(r["value"] for r in lines) > sum(r["value"] for r in terms) * (1 + CLOSES) else []


def _near(a: float, b: float) -> bool:
    """Whether ``b``, an amount above 0, and the filer's figure ``a`` are one."""
    return b > 0 and abs(abs(a) - b) <= NEARLY * b


def _closes(a: float, b: float) -> bool:
    return abs(a - b) <= CLOSES * max(abs(a), abs(b))


def _most_owed(facts: dict) -> dict[str, float]:
    """Per balance day the most the filer owes in all by any of its reports (#3187): ``Liabilities``, or the assets less
    the equity where one report gives both. The current liabilities alone are no bound: they are a part."""
    gaap = (facts.get("facts") or {}).get("us-gaap") or {}
    sheets: dict[tuple[str, str], dict[str, float]] = {}
    for tag in ("Liabilities", "Assets", *EQUITY_TAGS):
        for f in ((gaap.get(tag) or {}).get("units") or {}).get("USD") or []:
            if f.get("end") and not f.get("start") and f.get("val") is not None:
                sheets.setdefault((f["end"], f.get("accn")), {})[tag] = f["val"]
    owed: dict[str, float] = {}
    for (end, _), sheet in sheets.items():
        equity = [sheet[t] for t in EQUITY_TAGS if sheet.get(t)]      # an equity of 0 is a shell's (Amneal 2017)
        rest = sheet["Assets"] - min(equity) if equity and sheet.get("Assets") else 0
        most = max(sheet.get("Liabilities", 0), rest)
        if most > 0:
            owed[end] = max(most, owed.get(end, 0))
    return owed


def _falling_due(facts: dict) -> dict[str, list[float]]:
    """Per balance day the sum of each report's table of the years its debt falls due (#3328)."""
    sums: dict[tuple[str, str], float] = {}
    for tag, body in ((facts.get("facts") or {}).get("us-gaap") or {}).items():
        if tag.startswith(DUE):
            facts_of = (body.get("units") or {}).get("USD") or []
            for end, accn, value in {(f.get("end"), f.get("accn"), f.get("val")) for f in facts_of}:
                if end and value:
                    sums[(end, accn)] = sums.get((end, accn), 0) + value
    due: dict[str, list[float]] = {}
    for (end, _), total in sums.items():
        due.setdefault(end, []).append(total)
    return due


def _within_liabilities(terms: list[dict], index: _Index) -> list[dict]:
    """``terms``, unless their sum is more than everything the filer owes that day (#3187).

    One debt under two tags is counted once. A line goes that is the sum of the others, or that repeats one of them
    within ``NEARLY``, because one of the two is often the face value; the long-term line stays. NEOGEN's 774.2 m of loans stand under the current debt
    too, as 780 m. A total the filer's table of due years adds up to is a debt at its face value and stays (#3328, up to
    ``FACE_VALUE``: NXRT 2025). Every other total that is too large is unknown: the limit of a credit line (RCT), the
    1 bn a lender may lend Invivyd, payments with their interest (Focus Universal, Harrow), or a real debt further above
    the bound (InterGroup). No smaller line takes its place: it was the debt in some of these sheets and a small part of
    it in others, and neither the notes' discount nor a second tag of one amount tells the two apart (they answer 5 and
    11 of 236 sheets, 3 of the 5 wrongly).
    Counted on every listed filer, 29 Dec 2026: of 169,462 totals 61 are smaller, 350 unknown."""
    def total(lines: list[dict]) -> float:
        return sum(r["value"] for r in lines)

    def repeats(line: dict, kept: list[dict]) -> bool:
        return _closes(line["value"], total(kept)) or any(abs(line["value"] - r["value"]) <= NEARLY * r["value"] for r in kept)

    day = max(r["period_end"] for r in terms).isoformat() if terms else ""
    most = index.owed.get(day, 0) * (1 + CLOSES)
    if not most or total(terms) <= most:
        return terms
    subsets = ([terms[0], *others] for n in range(len(terms)) for others in itertools.combinations(terms[1:], n))
    whole = [kept for kept in subsets if all(repeats(r, kept) for r in terms if r not in kept)]
    at_face = [kept for kept in whole if total(kept) <= FACE_VALUE * most
               and any(_closes(total(kept), due) for due in index.due.get(day, ()))]
    return max([kept for kept in whole if total(kept) <= most] or at_face, key=total, default=[])


def _with_parts_left_out(terms: list[dict], index: _Index) -> list[dict]:
    """``terms`` plus the lines of ``IFRS_DEBT_PARTS`` they lack, when the filer's own figures prove it (#3119, #3154).

    1. The sum closes on ``LiabilitiesArisingFromFinancingActivities``, with or without leases, or on ``Borrowings``.
       TSM 31 Dec 2024 (bn TWD): loans of 31.8 were served, beside bonds of 926.6 and a current portion of 59.9; with
       leases of 31.8 that is its 1,050.1. A sum that closes on the first without a part stays (GSK, DEO: ``Borrowings``
       is net of cash there), and ``Borrowings`` that are the sum plus the leases prove no part (#3363; no company yet).
    2. A bond line of the same report that is above the whole sum, and above ``Borrowings``, is in neither (TSM 2023:
       bonds of 913.9, loans of 4.4 served). The total stays within the financing liabilities. A current portion of
       that size counts beside it only, and only within that figure: alone it can be another payable (Kamada). Without
       that figure it counts where current bonds are the larger part of it (TSM 2025: 135.8 of 136.9).
    3. One of those figures is the long-term line plus the current portion: the short-term line is below that portion
       and may be inside it, so it is not added again (RELX 2020: 6,276 + 847 = 7,123, beside a short-term 307), unless
       only ``Borrowings`` says so, and the three together nearly give the financing liabilities where the two stay
       well below (ChipMOS 2025: 15,471 of 15,491, where 12,765 is ``Borrowings``; AUO 2017, KOF 2018).

    A converted line is never added to a restated one (``_not_a_part``, #2840)."""
    if not terms or any(r["value"] < 0 for r in terms):
        return terms
    end, total = max(r["period_end"] for r in terms).isoformat(), sum(r["value"] for r in terms)
    parts = [p for p in (_tagged(index, tag, end) for tag in IFRS_DEBT_PARTS) if p and p["value"] > 0]
    bases = {index.basis.get((r["accn"], r["period_end"], r["value"])) for r in [*terms, *parts] if r["value"]}
    if not parts or bases >= {"converted", "restated"}:
        return terms
    whole, leases, borrowings = (row["value"] if (row := _tagged(index, tag, end)) else 0.0 for tag in (
        IFRS_FINANCING, IFRS_COLLECT["LeaseLiabilities"], "DebtAndCapitalLeaseObligations"))
    if _closes(total, whole) or _closes(total, whole - leases):
        return terms
    served, top = _closes(total, borrowings), max(total, borrowings) * (1 + CLOSES)
    # A sum that is Borrowings holds the portion (PLDT 2019): only a bond line above it can be left out (SQM 2017).
    lines = [p for p in parts if not served or p["field"] != IFRS_DEBT_PARTS[0] and p["value"] > top]
    subsets = [list(c) for n in range(1, len(lines) + 1) for c in itertools.combinations(lines, n)]
    with_leases = leases > 0 and _closes(total, borrowings - leases)
    for targets in ((whole, whole - leases), () if served or with_leases else (borrowings,)):
        # The fewest lines that close; of two as short (TSM 2020: both current lines are 2.6 bn) the nearest.
        near = [(len(c), abs(new - t), i) for i, c in enumerate(subsets) for t in targets
                if t > 0 and _closes(new := total + sum(p["value"] for p in c), t)]
        if near:
            return terms + subsets[min(near)[2]]
    portion, bonds, bonds_now = (next((p for p in parts if p["field"] == tag), None) for tag in IFRS_DEBT_PARTS)
    reports = {r["accn"] for r in terms}
    outside = [p for p in (portion, bonds) if p and p["accn"] in reports and p["value"] > top]
    room = whole - leases
    noted = room > whole * CLOSES                      # else no note, or only the leases in it (Chunghwa)
    if not noted and not (portion and bonds_now
                          and portion["value"] / 2 <= bonds_now["value"] <= portion["value"] * (1 + CLOSES)):
        outside = [p for p in outside if p is bonds]
    if bonds in outside and (not noted or total + sum(p["value"] for p in outside) <= room * (1 + CLOSES)):
        return terms + outside
    long = terms[0]["value"]
    if (portion and not served and terms[0]["field"] == "lt_debt_total" and total - long < portion["value"]
            and any(t > total and _closes(long + portion["value"], t) for t in (borrowings, whole, whole - leases))):
        proven, all_three = long + portion["value"], total + portion["value"]
        # Without the leases: with them in the figure, a short-term line counted twice could fill their place.
        if (not any(_closes(proven, t) for t in (whole, room))
                and proven < room * (1 - NEARLY) <= all_three <= room * (1 + CLOSES)):
            return [*terms, portion]
        return [terms[0], portion]
    return terms


def _without_overlap(terms: list[dict], out: dict[str, dict]) -> list[dict]:
    """``terms``, unless they count a current portion twice (#3154): a whole ``LongTermDebt`` holds it, and so does a
    short-term line that is the filer's ``DebtCurrent``. CSIQ 31 Dec 2021: 1,024.2 + 1,592.9 m, its own combined line
    2,116.5 m, and the 500.5 m between them is ``LoansPayableCurrent``, which with the noncurrent 523.6 m is the long
    line. Then the combined line is the total. One that only repeats the long-term line proves nothing (WMT, Snail: the
    short-term borrowings are left out of it)."""
    if len(terms) != 2 or terms[0]["field"] != "lt_debt_total":
        return terms
    sheet = {f: r["value"] for f, r in out.items() if r["period_end"] == terms[0]["period_end"]}
    (whole, short), combined = (r["value"] for r in terms), sheet.get(COMBINED_DEBT, 0)
    portions = [sheet[f] for f in ("lt_debt_current", *FALLBACK_CURRENT_DEBT) if f in sheet]
    # Proofs only, so a bank's ``LongTermNotesAndLoans`` needs no guard here (#3098, ``_lines_on_one_sheet``).
    later = [sheet[f] for f in (*LONG_TERM_DEBT, *FALLBACK_LONG_TERM_DEBT) if f in sheet]
    if (_closes(sheet.get("debt_current", 0), short) and combined > whole * (1 + CLOSES)
            and any(_closes(whole + short - combined, p) and any(_closes(whole - p, n) for n in later)
                    for p in portions if p > 0)):
        return [out[COMBINED_DEBT]]
    return terms


def _not_a_part(terms: list[dict], out: dict[str, dict], index: _Index) -> list[dict]:
    """``terms``, unless a debt line of the same balance sheet shows that their sum is only a part of the debt (#2658:
    GS was served its secured 11.6 bn beside 444.8 bn of combined debt, DE 5.5 bn beside 15.1 bn of current debt).

    Measured 23 Dec 2026 against Compustat's debt, with and without the leases, within 5 %. Beside a larger
    ``DebtLongtermAndShorttermCombinedAmount``: the sum was right on 46 of 575 sheets (35 of them one company's), the
    combined amount on 361, so it is the total. Beside a larger line of ``PROOF_LINES``: the sum was right on 22 of 532
    and no replacement on more than half, so the total stays unknown. Only a sheet's own lines count: a total that equals
    the part of a contradicted sheet within 400 days was right on 170 of 310.

    A line filed before the total must also be above the total as first reported: a debt line restated since then is
    not contradicted by the old report's figure. A total below 0 is no debt (#2758: MGLD 2011, ESE 2014): the sheet's
    positive combined amount stands in, itself checked once, or the total stays unknown.

    A converted line and one the filer restated in USD since are no sum either (#2840): NBIS's 2023 noncurrent line is
    the 642 m of its RUB report, and its current line the 7 m of the USD report that restated the year without Yandex.
    CP's USD commercial paper beside its CAD debt is one, and so is DEO's 2022 debt, which only changed currency.

    A ``LongTermDebt`` whose own report states a current portion of 0 and a larger ``DebtCurrent`` holds none of the
    latter, so the two are added (#2733): CTVA 30 Sep 2026, 3,458 m + 3,988 m, each in its half of the sheet's
    liabilities; Vylor the same day. Of 5,280 companies these two sheets have that shape (29 Dec 2026)."""
    total, end = sum(r["value"] for r in terms), max(r["period_end"] for r in terms)
    # shortcut: the first values may come from different reports, compare line by line when a live sheet needs it (#2733).
    first, filed = sum(r.get("first_value", r["value"]) for r in terms), max(r["filed"] for r in terms)

    def above(field: str) -> bool:
        line = out.get(field)
        if line is None or line["period_end"] != end:
            return False
        return line["value"] > max(total, first if line["filed"] < filed else 0, 0) * PART_OF_DEBT
    deposits = _tagged(index, "Deposits", end.isoformat())
    # #3371: a bank's combined line can hold what its customers deposited (Medallion 2025: 2,404 m, 2,084 m of it).
    if above(COMBINED_DEBT) and not (deposits and deposits["value"] > 0 and abs(
            out[COMBINED_DEBT]["value"] - total - deposits["value"]) <= NEARLY * out[COMBINED_DEBT]["value"]):
        return _not_a_part([out[COMBINED_DEBT]], out, index)
    now, portion = out.get("debt_current"), out.get("lt_debt_current")
    if (len(terms) == 1 and terms[0]["field"] == "lt_debt_total" and total > 0 and above("debt_current")
            and portion and portion["value"] == 0 and portion["period_end"] == end
            and terms[0]["accn"] == now["accn"] == portion["accn"]):
        return _not_a_part([terms[0], now], out, index)
    # A zero line is the same in every currency.
    bases = {index.basis.get((r["accn"], r["period_end"], r["value"])) for r in terms if r["value"]}
    return [] if total < 0 or bases >= {"converted", "restated"} or any(above(f) for f in PROOF_LINES) else terms


def _with_the_large_line(terms: list[dict], out: dict[str, dict], index: _Index) -> list[dict]:
    """``terms``, unless a small line answers for the whole debt while the large one is tagged beside it (#3371).

    The whole ``LongTermDebt`` stands in where the debt line it has more than ``terms`` is on the sheet too, or where it
    is more than ``WHOLE_DEBT_TIMES`` as large. In between it is as often the same debt at its face value. It never
    stands in where the difference is the discount the filer names (Wheels Up), or where it is the sum of a table of
    payments with the interest in it (Willis Towers Watson).
    Beside a noncurrent line a larger long-term credit line is added; near it, it can be the same loan (Winmark), and
    beside a whole line it must be ``WHOLE_DEBT_TIMES`` as large (Simpson's whole has it). Neither may bring the debt
    above all the filer owes, nor a credit line above what it owes beyond the year. Measured on
    4,914 filers, 1 Jan 2027: the numbers stand in the issue."""
    total, end = sum(r["value"] for r in terms), max(r["period_end"] for r in terms)
    if total < 0 or _tagged(index, "Deposits", end.isoformat()):
        return terms                       # a bank: ``_bank_borrowings`` and ``_not_a_part``

    def tagged(tag: str) -> dict | None:
        return _tagged(index, tag, end.isoformat())

    def line(field: str) -> dict | None:
        """The line on this day; a quarter's record lacks one that stands in the 10-K's note alone."""
        if field in out and out[field]["period_end"] == end:
            return out[field]
        found = next((row for tag in sec_edgar.CONCEPTS[field][0] if (row := tagged(tag))), None)
        return found and {**found, "field": field}

    def amount(tag: str) -> float:
        return (tagged(tag) or {"value": 0})["value"]

    most = index.owed.get(end.isoformat(), float("inf")) * (1 + CLOSES)
    whole, credit, fields = line("lt_debt_total"), line("line_of_credit_noncurrent"), {r["field"] for r in terms}
    # A later report may repeat the balance sheet and not its note: the older whole counts while the line is unchanged.
    # Where the newest report's whole is the total, another report's is of another day (Columbus McKinnon 2021).
    if (whole and terms[0]["field"] != "lt_debt_total" and whole["value"] > PART_OF_DEBT * total
            and not _near(amount("LongTermDebt"), total)
            and (whole["accn"] == terms[0]["accn"] or terms[0].get("first_value") == terms[0]["value"])):
        gap, held, now = whole["value"] - total, {r["value"] for r in terms}, line("lt_debt_current")
        # ``DebtCurrent`` holds the other current lines (Westport 2020).
        inside = ("lt_debt_current", "short_term_borrowings", "convertible_debt_current") if "debt_current" in fields else ()
        others = (line(f) for f in DEBT_LINES + FALLBACK_DEBT_LINES if f != "lt_debt_total" and f not in inside)
        named = any(_near(r["value"], gap) for r in others if r and r["value"] not in held)
        short = [r for r in terms if r["field"] in ("short_term_borrowings", COMMERCIAL_PAPER)]
        # A whole that is the filer's combined line has the short-term one (Snail 2022).
        lines = [whole, *([] if _near(amount("DebtLongtermAndShorttermCombinedAmount"), whole["value"]) else _others(short, whole))]
        if ((named or whole["value"] > WHOLE_DEBT_TIMES * total) and sum(r["value"] for r in lines) <= most
                and not _is_discount(gap, total, None if fields & CURRENT_LINES else now, named, amount)
                and not _payments_with_interest(whole["value"], now, amount)):
            terms, total = lines, sum(r["value"] for r in lines)
    times, later = WHOLE_DEBT_TIMES if terms[0]["field"] == "lt_debt_total" else PART_OF_DEBT, amount("LiabilitiesNoncurrent")
    # A long-term line above all that is owed beyond the year is the limit, not the loan (Applied Materials 2010: 1 bn). A
    # later report may have moved the loan to the current ones: the smaller figure counts (Optical Cable 2023). A first
    # figure of 0 says nothing: the loan stood under another tag (Balchem 2017).
    soon = (row := tagged("LiabilitiesCurrent")) and min(row["value"], row.get("first_value") or row["value"])
    room = max(later, most - soon if soon else 0) or most
    # It has to fit in there beside what the total has beyond the year, or it holds that loan too (Simpson 2022).
    due = max(amount(tag) for f in CURRENT_LINES for tag in sec_edgar.CONCEPTS[f][0]) if times == WHOLE_DEBT_TIMES else 0
    beyond = max(terms[0]["value"] - due, 0)
    if credit and min(credit["value"], credit.get("first_value") or credit["value"]) > times * total and (
            total + credit["value"] <= most and beyond + credit["value"] <= room * (1 + CLOSES)):
        return [*terms, {**credit, "field": "LongTermLineOfCredit"}]       # not a fallback total (``_year_end_debt``)
    return terms


def _is_discount(gap: float, total: float, now: dict | None, named: bool, amount) -> bool:
    """Whether ``gap``, what the whole line has more than ``total``, is a discount by the filer's own figures (#3371).

    It is all of it (Wheels Up), or all but the current portion ``now`` that ``total`` lacks (Dragonfly 2025). Or it leads
    from the total to the face value, no other line is the gap, and the whole has a fee on top (Spruce 2026)."""
    discounts, face = [abs(amount(tag)) for tag in DEBT_DISCOUNTS], amount("DebtInstrumentCarryingAmount")
    return any(d and (_near(d, gap) or (now and _near(d, gap - now["value"]))
                      or (face and not named and _closes(total + d, face))) for d in discounts)


def _payments_with_interest(whole: float, now: dict | None, amount) -> bool:
    """Whether ``whole`` is the sum of a table of payments with the interest in it (Willis Towers Watson; #3371)."""
    later = amount("LiabilitiesNoncurrent")
    return bool(now and later and amount(MATURITIES[0]) > PART_OF_DEBT * now["value"] and whole > later + now["value"]
                and _closes(whole, sum(amount(tag) for tag in MATURITIES)))


def _best_of(lines: dict[str, dict], fields: tuple[str, ...]) -> dict | None:
    """The largest positive line of a fallback ladder, or None (#737, the real-data check of 13 Nov 2026).

    **Largest, not first.** The ladder's own order says nothing about size, and a filer that tags several of these
    is served only one of them, so taking the first understated 14 of the 157 companies the fallback fills: BABA
    tags ``SeniorLongTermNotes`` 17.0 bn, ``ConvertibleDebtNoncurrent`` 8.1 bn and ``LongTermLoansFromBank`` 6.9 bn
    on 31 Mar 2026, and the first of those in the ladder is the 8.1 bn one. The largest is never a double count:
    whichever two of these tags overlap, the larger is the more complete statement of the same borrowing.

    **A zero line is skipped.** ``total_debt = 0`` is read downstream as debt-free, which a NULL is not, and a tag
    carried at zero said nothing: 26 of the 157 gains were zero totals, MHO's off a ``LineOfCredit`` of 0 while it
    carried ``OtherLongTermDebt`` 52 m. This applies to the fallback ladders only — a zero in the lines of #239 is
    a filer's own statement and still counts (NVIDIA's restated ``LongTermDebt`` of 0, #264). Nor is it absolute
    in the fallback: see ``_zero_long_term`` for the zero that does carry a meaning.
    """
    found = [lines[f] for f in fields if f in lines and lines[f]["value"] > 0]
    return max(found, key=lambda r: r["value"]) if found else None


def _zero_long_term(lines: dict[str, dict], current: list[dict]) -> dict | None:
    """A fallback long-term or whole line the filer tagged at exactly **zero**, but only when a positive current or
    short-term line stands beside it (#737, the second real-data check of 13 Nov 2026).

    ``_best_of`` drops a zero because a zero line usually hides a larger one: MHO tags ``LineOfCredit`` 0 next to
    ``OtherLongTermDebt`` 52 m, and serving 0 would call it debt-free. Dropped on its own, though, the zero took
    five real totals back to NULL: OKTA tags ``ConvertibleDebtNoncurrent`` 0 and ``ConvertibleNotesPayableCurrent``
    350.0 m, and there the zero is the filer's own statement that nothing is due beyond the year, so the current
    line is the whole debt (QTWO, ASAN, CRCL and OCC are the same shape). The two are told apart by what stands
    beside the zero: a positive current line makes the structure a statement, nothing beside it leaves the total
    unknown rather than zero.
    """
    if not any(r["value"] > 0 for r in current):
        return None
    return next((lines[f] for f in FALLBACK_WHOLE_DEBT + FALLBACK_LONG_TERM_DEBT
                 if f in lines and lines[f]["value"] == 0), None)


def _lines_on_one_sheet(out: dict[str, dict], index: _Index, balance_end: str | None, fields: tuple[str, ...],
                        fallback: bool, ifrs: bool = False) -> list[dict]:
    """One pass of ``_debt_lines`` over ``fields``; ``fallback`` adds the #737 ladders to each of the three slots."""
    lines = {f: r for f, r in out.items() if f in fields}
    if balance_end is None and lines:
        balance_end = max(r["period_end"] for r in lines.values()).isoformat()
    lines = {f: r for f, r in lines.items() if r["period_end"] == _day(balance_end)}
    short = (lines.get("short_term_borrowings") or _tagged(index, COMMERCIAL_PAPER, balance_end)
             or (_best_of(lines, FALLBACK_SHORT_TERM_DEBT) if fallback else None))
    short = [short] if short else []
    convertible = lines.get("convertible_debt_current")
    # #264: convertible notes due within the year are the current line only when no other current line is tagged
    # (DebtCurrent and LongTermDebtCurrent hold them when they are), so they are never read twice.
    current_line = (lines.get("lt_debt_current") or convertible
                    or (_best_of(lines, FALLBACK_CURRENT_DEBT) if fallback else None))
    # DebtCurrent is the short-term borrowings and the current portion together, so nothing is added beside it.
    # Two of these lines with one amount to the dollar are one debt under two names (eBay, Accuray; #2978).
    current = ([lines["debt_current"]] if "debt_current" in lines
               else ([current_line] if current_line else []) + _others(short, current_line))
    long_term = next((lines[f] for f in LONG_TERM_DEBT if f in lines), None)
    whole = lines.get("lt_debt_total") or _tagged(index, WHOLE_LONG_TERM_DEBT, balance_end)
    if ifrs and long_term is None and whole is not None and current and _ifrs_long_term_is_noncurrent(
            index, balance_end, whole, current):
        long_term, whole = whole, None
    if fallback and long_term is None and whole is None:
        # The fallback asks for a WHOLE line before a noncurrent one, the other way round from the lines above.
        # There, the current portion has its own standard tag (``DebtCurrent``, ``LongTermDebtCurrent``) and a
        # noncurrent line plus that tag is the more exact pair. Here it has not: a filer that tags
        # ``ConvertibleDebt`` 300 and ``ConvertibleDebtNoncurrent`` 280 and no current tag at all states its whole
        # debt only in the first, and reading the second would quietly drop the 20 due within the year.
        whole = _best_of(lines, FALLBACK_WHOLE_DEBT)
        # #3098: all long-term notes and loans stand above the "whole" line only when that one is a single issue (ORCL
        # 30 Nov 2026: 124.9 bn beside senior notes of 9.95 bn). A bank tags the loans it GAVE with it (PEBK: 1.1 bn).
        if _tagged(index, "Deposits", balance_end):
            lines.pop("notes_and_loans_noncurrent", None)
        loans = lines.get("notes_and_loans_noncurrent")
        if loans and whole and loans["value"] > whole["value"]:
            whole = None
        if whole is None:
            long_term = _best_of(lines, FALLBACK_LONG_TERM_DEBT) or _zero_long_term(lines, current)
            # Its own current half is read beside it and nowhere else (SWBI 31 Oct 2019: 127.8 m and 75.0 m): beside
            # another line it repeats a loan that is already counted (CAAS's bank loans, Sonida's mortgages). It takes
            # the place of smaller current lines and is never added to them, because it often holds them (FatPipe,
            # March 2025; Titan Machinery, January 2020).
            due = _tagged(index, "NotesAndLoansPayableCurrent", balance_end) if loans and long_term is loans else None
            if due and 0 <= sum(r["value"] for r in current) < due["value"]:
                current = [due]
    if long_term is not None:
        # One amount to the dollar in two reports is one debt that moved from the long-term to the current line
        # (Selectis Health, 31 Dec 2015: 35,815,772 in both, #2978). In one report it can be two equal notes (Genuine
        # Parts 2010: 250 m due in 2011 and 250 m in 2013).
        return [long_term] + [r for r in current if r["accn"] == long_term["accn"] or r["value"] != long_term["value"]]
    if not whole:
        return []
    # A whole long-term line holds its current portion, so it is never below the convertible notes due within the
    # year; one that is (NVIDIA's LongTermDebt of 31 Jan 2016 as restated: 0, beside 1.41 billion of them) leaves
    # them out, and they are added (#264).
    if fallback and ifrs:
        # #2853: ``Borrowings`` holds the short-term ones by its definition, so the two are never added. Counted on 788
        # foreign filers, 25 Dec 2026: 61 sheets take this path; on 32 the two are one loan (DLO 5.000 m and 5.014 m),
        # and on none is the short line more than 2 % above. AB InBev 2019: 102,974 m = 97,564 m noncurrent + 5,410 m.
        return [max([whole] + short, key=lambda r: r["value"])]
    return [whole] + ([convertible] if convertible and whole["value"] < convertible["value"] else []) + _others(short, whole)


def _others(lines: list[dict], line: dict | None) -> list[dict]:
    """``lines`` without one that has the amount of ``line``."""
    return [r for r in lines if line is None or r["value"] != line["value"]]


def _ifrs_long_term_is_noncurrent(index: _Index, end: str | None, long_term: dict, current: list[dict]) -> bool:
    """True when an IFRS filer's ``LongtermBorrowings`` (served as ``lt_debt_total``) is its NONCURRENT line, so the
    current borrowings beside it are added (#2273 item 2, MR01 G3 D1).

    The ifrs-full definition makes ``LongtermBorrowings`` long-term by original maturity, current portion included,
    which is why it maps to the whole ``LongTermDebt``. Many filers tag their balance sheet's noncurrent line with
    it instead: AZN 31 Dec 2025 ``LongtermBorrowings`` 24,715 m, ``CurrentBorrowingsAndCurrentPortionOf
    NoncurrentBorrowings`` 3,104 m, ``Borrowings`` 29,622 m = both plus its ``LeaseLiabilities`` of 1,803 m (SEC
    companyfacts read 21 Dec 2026). The filer's own whole line tells the two apart: its ``Borrowings`` on the same
    sheet, with or without its lease liabilities, IS the long-term line plus every current line (within
    :data:`IFRS_BORROWINGS_BAND`: the values are converted at a rate, so an exact test would turn on rounding).
    "At least the sum" is not enough: leases inside ``Borrowings`` can lift a whole long-term line's sum past it.
    Without ``Borrowings`` the line stays whole, as before. On the 13 Dec copies (MR01 verify, G3 T3) 80 20-F/40-F
    filers had total_debt = lt_debt_total beside a positive debt_current, 62 with ``Borrowings`` at least that sum;
    how many of the 62 meet this narrower test is counted on the Dell after the build."""
    whole = _tagged(index, "DebtAndCapitalLeaseObligations", end)
    if whole is None:
        return False
    target = long_term["value"] + sum(r["value"] for r in current)
    leases = _tagged(index, IFRS_COLLECT["LeaseLiabilities"], end)
    return any(abs(b - target) <= IFRS_BORROWINGS_BAND * max(abs(b), abs(target))
               for b in (whole["value"], whole["value"] - (leases["value"] if leases else 0.0)))


def _tagged(index: _Index, concept: str, end: str | None) -> dict | None:
    """A tag the extraction does not collect, on ``end``, as a row (its USD value, newest filing and first report)."""
    value, p = index.usd_at_span.get((concept, "", end or "")), index.at_span.get((concept, "", end or ""))
    if value is None or p is None:
        return None
    return {"field": concept, "value": value, "period_end": _day(end), "accn": p[1], "filed": _day(p[0]),
            "form": index.form.get(p[1]), **_first(index, (concept,), "USD", None, end, p)}


def _annual_end(facts: dict, rec: dict, concepts: list[str], unit: str) -> str | None:
    series = sec_edgar._annual_facts(facts, concepts, unit)
    hit = series.get(str(rec["fiscal_year"]))
    return hit[1] if hit else None


def _eps_rows(facts: dict, index: _Index) -> list[dict]:
    out = []
    for field, (concepts, unit) in EPS_CONCEPTS.items():
        for period_type, fn in ((ANNUAL, sec_edgar._annual_facts), (QUARTERLY, sec_edgar._quarterly_facts)):
            # sec_edgar's own per-period priority rule (a private helper of the one extraction, read, not changed).
            for key, fact in sec_edgar._series_by_priority(fn, facts, concepts, unit).items():
                value, end = fact
                info = getattr(fact, "info", {}) or {}
                p = (info["filed"], info["accn"]) if info.get("filed") and info.get("accn") else \
                    index.newest(concepts, end, info.get("start"))
                if p is None:
                    continue
                out.append({"field": field, "period_type": period_type,
                            "fiscal_year": int(key) if period_type == ANNUAL else None,
                            "period_start": _day(info.get("start")), "period_end": _day(end), "value": float(value),
                            "unit": unit, "accn": p[1], "filed": _day(p[0]), "form": index.form.get(p[1]),
                            "derived": False, **_first(index, concepts, unit, info.get("start"), end, p)})
    return out


def _year_records(facts: dict, non_usd: set[str]) -> tuple[list[tuple[dict, dict]], list[dict]]:
    """``(annual, sheets)``: each annual record with the facts it was read from, its balances of the day the year ended
    (#3141), and the balance sheets of another day that gave way to those, as records of their own day.

    A record is keyed by the calendar year and takes the balance filed last in it: Lifecore's year to May 2020 had the
    balance sheet of 29 November 2020, after it moved its year end, and Tyson's of 2018 one of December. A year whose
    own balance sheet nobody filed keeps what it has (ServiceNow's of June 2011, before its listing)."""
    annual = sec_edgar.extract_annual(facts, non_usd)
    year_end: dict[str, str] = {}
    for rec in annual:
        ends, starts = rec["period_ends"], rec.get("period_starts") or {}
        flows = Counter(ends[f] for f in starts if f in ends)
        # Revenue, else net income, says when the year ended; the other lines can be another year's (Smithfield 2013).
        said = [ends[f] for f in ("revenue", "net_income") if f in starts and f in ends]
        day = said[0] if said else max(flows, key=lambda e: (flows[e], e), default=None)
        if len(said) == 2 and _off(*said) and _shells_revenue(facts, rec):
            day = said[1]
        if day and any(_off(day, e) for f, e in ends.items() if f not in starts):
            year_end[rec["fiscal_year"]] = day
    if not year_end:
        return [(rec, facts) for rec in annual], []

    def stays(f: dict) -> bool:
        day = None if f.get("start") else year_end.get(sec_edgar._year_key(f.get("end") or ""))
        return day is None or not _off(day, f["end"])

    gaap = {concept: {**(body or {}), "units": {unit: [f for f in items or [] if stays(f)]
                                                for unit, items in ((body or {}).get("units") or {}).items()}}
            for concept, body in sec_edgar._gaap(facts).items()}
    own = {**facts, "facts": {**facts["facts"], "us-gaap": gaap}}
    at_year_end = {rec["fiscal_year"]: rec for rec in sec_edgar.extract_annual(own)}
    out, sheets = [], []
    for rec in annual:
        year, sheet = rec["fiscal_year"], rec["period_ends"].get("total_assets")
        if year not in year_end or (at_year_end.get(year) or {}).get("total_assets") is None:
            out.append((rec, facts))
            continue
        out.append((at_year_end[year], own))
        if _off(year_end[year], sheet):
            starts = rec.get("period_starts") or {}
            same = [f for f, (concepts, unit) in sec_edgar.CONCEPTS.items() if rec.get(f) is not None and f not in starts
                    and (rec["period_ends"].get(f) or _annual_end(facts, rec, concepts, unit)) == sheet]
            sheets.append({"period": sheet, **{f: rec[f] for f in same}, **{
                k: {f: v for f, v in (rec.get(k) or {}).items() if f in same} for k in ("filed", "accn")}})
    return out, sheets


def _shells_revenue(facts: dict, rec: dict) -> bool:
    """True when the year's revenue is the shell's a company merged into and its net income the company's own (Relmada
    2013: 13,070 to August beside a loss of 19.9 m to December): the loss is the larger, comes from a later report, and
    that report has no figure of the revenue's day. Autolus's has (2017: a loss dated three months late in one report),
    and where the net income is the shell's the revenue is the larger (Skillsoft 2020: 514 m beside a loss of 72 m)."""
    filed, day, accn = rec.get("filed") or {}, rec["period_ends"]["revenue"], (rec.get("accn") or {}).get("net_income")
    return (abs(rec["net_income"]) > rec["revenue"] and (filed.get("net_income") or "") > (filed.get("revenue") or "")
            and not any(f.get("accn") == accn and f.get("end") == day for body in sec_edgar._gaap(facts).values()
                        for items in ((body or {}).get("units") or {}).values() for f in items or []))


def _off(year_end: str, day: str) -> bool:
    """True when ``day`` is not the year's end, a 52/53-week filer's few days aside."""
    return abs(_gap(year_end, day)) > sec_edgar._SAME_YEAR_DAYS


def _old_standard(facts: dict, cik: str, fx: dict | None, ifrs: bool, rows: list[dict], sic: str | None) -> list[dict]:
    """The rows of the periods the company reported under the standard it left, each with a period type that says so
    (#3141): those in no year the served ``rows`` tell a profit or revenue of, up to the newest such year. A company can
    change twice, so they can stand between two served years too. A period without one of ``STATEMENT_LINES`` is a stray
    tag of the other standard and stays out."""
    branches = facts.get("facts") or {}
    left, now = ("us-gaap", "ifrs-full") if ifrs else ("ifrs-full", "us-gaap")
    years = {(r["period_start"], r["period_end"]) for r in rows if r["period_type"] == ANNUAL and r["period_start"]
             and r["field"] in ("revenue", "net_income")}
    if not branches.get(left) or not years:
        return []
    newest = max(end for _, end in years)

    def told(day) -> bool:
        return day > newest or any((day - start).days > sec_edgar._SAME_YEAR_DAYS
                                   and (day - end).days <= sec_edgar._SAME_YEAR_DAYS for start, end in years)
    old = fact_rows({**facts, "facts": {t: b for t, b in branches.items() if t != now}}, cik, fx, sic)[0]
    named = {ANNUAL: OLD_ANNUAL, QUARTERLY: OLD_QUARTERLY}
    old = [r for r in old if r["period_type"] in named and not told(r["period_end"])]
    whole = {(r["period_type"], r["period_end"]) for r in old if r["field"] in STATEMENT_LINES}
    return [{**r, "period_type": named[r["period_type"]]} for r in old if (r["period_type"], r["period_end"]) in whole]


def fact_rows(facts: dict, cik: str, fx: dict | None = None, sic: str | None = None) -> tuple[list[dict], dict, dict]:
    """``(rows, company, counts)`` of one company's ``companyfacts`` answer (no stamps: the caller adds them).

    ``company``: ``entity_name``, ``is_us``, ``non_usd_units`` (the currencies a money concept was tagged in instead
    of USD and NO rate could convert, #46 -- a currency the rates reach is served in USD and is not listed, the same
    for an IFRS filer and for a 20-F/40-F filer whose us-gaap statements are in it) and ``us_gaap`` (False: no
    us-gaap statements are read -- none at all, or an IFRS filer or mover whose ifrs-full ones are read through
    ``as_gaap``, #105, in USD at the rates of ``fx``). ``counts``: ``no_provenance``, values left out for want of an
    accession; ``share_units``, share counts whose unit was put right.
    """
    counts: dict[str, int] = {}
    facts = _drop_neighbour_years(_drop_taxes_as_interest(_drop_unused_line(_drop_wrong_tags(facts)), cik))
    # Both read from the filer's own facts, before ``as_gaap`` keeps only the mapped concepts (the 16 Nov review:
    # 60 IFRS filers got ``is_us`` NULL off the forms of 17 concepts). ``us_gaap`` False: the statements are read
    # from ifrs-full (no us-gaap facts, or a mover), so the board does not infer debt from absent tags (#737, #946).
    is_us = sec_edgar._is_us_filer(facts)
    ifrs = reads_ifrs(facts)
    us_gaap = bool(sec_edgar._gaap(facts)) and not ifrs
    as_filed = facts
    facts = as_gaap(hyperinflation.own_reports(_drop_projections(facts, counts)), fx)
    # #105 (21 Nov 2026): a 20-F/40-F filer that reports in CAD or JPY under us-gaap is not an IFRS filer, so
    # ``as_gaap`` leaves it alone and the extraction's ``USD`` unit found nothing. Its reporting currency is
    # converted here, after ``as_gaap``, whose output is already in USD (``reporting_currency`` then says None).
    facts = _date_the_sheet(gaap_in_usd(facts, fx))
    facts = turned_lines.right_signs(_right_misdated_quarters(_date_the_year(wrong_unit.right_units(facts))))
    facts = turned_eps.right_signs(facts, as_filed)
    facts = bank_revenue.with_revenue(facts, sec_edgar.CONCEPTS["revenue"][0], sic)
    for served, other in PROVEN_PAIRS:
        facts = _whole_revenue(facts, served, other)
    for part, whole in PART_PAIRS:
        facts = _more_than_contracts(facts, whole, part)
    facts = _drop_misdated_debt(facts)
    non_usd: set[str] = set()
    annual, sheets = _year_records(facts, non_usd)
    quarterly = sec_edgar.extract_quarterly(facts, non_usd)
    for later in later_quarter.later_figures(facts, [rec for rec, _ in annual], quarterly):
        again = later_quarter.with_figure(facts, later)
        years, their_sheets = _year_records(again, non_usd)
        quarters = sec_edgar.extract_quarterly(again, non_usd)
        if later_quarter.holds(later, ([rec for rec, _ in annual], quarterly), ([rec for rec, _ in years], quarters)):
            facts, annual, sheets, quarterly = again, years, their_sheets, quarters
    index = _Index(facts)
    rows: list[dict] = []
    for rec, read_from in annual:
        rows += _rows_of(read_from, rec, ANNUAL, index, counts, ifrs)
    for rec in quarterly:
        rows += _rows_of(facts, rec, QUARTERLY, index, counts, ifrs)
    held = {(r["field"], r["period_end"]): r for r in rows if r["period_type"] == QUARTERLY and not r.get("withheld")}
    for r in (r for rec in sheets for r in _rows_of(facts, rec, QUARTERLY, index, counts, ifrs)):
        own = held.get((r["field"], r["period_end"]))
        if own is None:
            rows.append(r)
        elif r["field"] == "total_debt" and own["fallback"] and not (r["fallback"] or r["withheld"]) and r["value"] > own["value"]:
            own.update(r)               # as ``_year_end_debt`` does with a yearly sheet of the same day (KalVista 2025)
    _widen_year_da(rows, index)
    rows = _drop_narrow_quarters(rows, index)
    in_usd = not ifrs and reporting_currency(as_filed) is None
    rows = _year_end_debt(rows, index.owed, facts if in_usd else None)
    rows += _ytd_rows(quarterly, index, counts)
    rows += _eps_rows(facts, index)
    rows = _drop_property_income(rows, index)
    _share_units(rows, counts, _cover_counts(facts))
    if not ifrs:
        rows = partial_cost.drop_partial_cost(rows, index)
    computed = facts.get("computed_quarters") or ()
    for r in rows:
        r["cik"] = cik
        if facts.get("bank_top_line_summed") and r["field"] == "revenue_net_of_interest_expense":
            r["derived"] = True                         # #2210: net interest + net fee, a sum no filing reported
            for k in ("first_value", "first_accn", "first_filed"):
                r.pop(k, None)
        elif computed and any((tag, r["accn"], str(r["period_start"] or ""), str(r["period_end"]), r["value"]) in computed
                              for tag in FIELD_TAGS.get(r["field"]) or EPS_CONCEPTS.get(r["field"], ((),))[0]):
            r.update(derived=True, first_value=None, first_accn=None, first_filed=None)      # #3120: no filing gave it
    company = {"cik": cik, "entity_name": facts.get("entityName"), "is_us": is_us,
               "non_usd_units": ",".join(sorted(non_usd)) or None, "us_gaap": us_gaap}
    return rows + _old_standard(as_filed, cik, fx, ifrs, rows, sic), company, counts
