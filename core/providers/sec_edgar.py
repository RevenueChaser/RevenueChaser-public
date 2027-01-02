"""SEC EDGAR data layer — companyfacts (fundamentals) + local cache.

Fills in the small/micro-cap universe yfinance leaves incomplete; the primary source
is SEC EDGAR XBRL companyfacts (10-K annual data, free, no key).

Notes:
- SEC fair use: <=10 requests per second; a User-Agent is required.
- Cache: ``edgar_financials/{ticker}.json`` (the extracted annual data, not the raw XBRL).
"""
from __future__ import annotations

import bisect
import collections
import functools
import itertools
import json
import logging
import threading
import os
import time
from pathlib import Path

import httpx

from .. import sec_throttle
from ..config import to_float
from . import spend
from .result import ProviderHealth

logger = logging.getLogger(__name__)

SEC_USER_AGENT_DEFAULT = "RevenueChaser research (contact: local@example.com)"


_ua_warned = False


def _headers() -> dict:
    """SEC requires a descriptive ``Name email`` User-Agent on every request.

    The placeholder default is logged once per process: SEC may block it.
    """
    global _ua_warned
    ua = (os.getenv("RC_SEC_USER_AGENT") or "").strip()
    if not ua:
        if not _ua_warned:
            _ua_warned = True
            logger.warning("RC_SEC_USER_AGENT is not set: SEC requests use the placeholder "
                           "User-Agent and may be blocked. Set it to 'Your Name your@email'.")
        ua = SEC_USER_AGENT_DEFAULT
    return {"User-Agent": ua}

# Base URLs as constants so the end-to-end harness can point them at a local
# mock server. Previously inlined at each call site, which left no seam at all.
SEC_WWW_BASE = os.getenv("RC_SEC_WWW_BASE") or "https://www.sec.gov"
SEC_DATA_BASE = os.getenv("RC_SEC_DATA_BASE") or "https://data.sec.gov"

# SEC fair-use throttle. Both hosts share the limit (www.sec.gov and data.sec.gov).
# Every caller goes through ``_throttle`` (``get_json`` / ``get_text`` / ``get_bytes``,
# and the bulk download, which calls ``_throttle`` itself). That spends one token from
# the cross-process bucket (``sec_throttle``, 8/s, burst 2). When the shared file cannot
# be used, the in-process bucket below is the fallback — it never fails the request.
# The in-process interval is this process's share of the fair-access ceiling (``sec_throttle.FALLBACK_RATE``): when
# the bucket cannot be used every SEC process falls back, and together they stay at 10/s. It only runs then (never on top of the bucket).
_throttle_lock = threading.Lock()
_throttle_last = [0.0]
_THROTTLE_INTERVAL = 1.0 / sec_throttle.FALLBACK_RATE   # this process's share of the SEC's 10/s
_MAX_RETRIES = 4
_RETRY_BASE = 2.0
_RETRY_AFTER_CAP = 60.0  # a server-sent Retry-After never holds a worker longer than this

# Process-wide circuit breaker (#168). Opens after ``_BREAKER_THRESHOLD`` consecutive calls that
# failed for good (retries exhausted), or at once on a 403 (SEC's rate-limit / block page). While
# open, ``_request`` raises ``SECUnavailable`` without any request, so a sync stops early instead
# of grinding through thousands of filers. It closes by itself after ``_BREAKER_COOLDOWN`` seconds,
# and a job closes it at the start of its run with ``reset_breaker`` (every run tries again).
_BREAKER_THRESHOLD = 5
_BREAKER_COOLDOWN = 900.0
_clock = time.monotonic
_breaker_lock = threading.Lock()
_breaker = {"fails": 0, "open_until": 0.0}


# EDGAR's call accounting (#166 item 2). Until this, EDGAR was the one provider that counted nothing: it throttles
# itself and breaks its circuit, but no board banner and no total could say how many requests a Fetch had sent --
# and the SEC's fair-access limit is the easiest of them all to trip. One ``call`` a ``_request`` (the logical
# request, retries folded in), failed when it ended in a provider failure; the HTTP requests themselves, retries
# counted one by one, go on the spend ledger (``providers/spend.py``) under the builder's own ``sec`` name.
_HEALTH = ProviderHealth("sec")


def health() -> dict:
    """The EDGAR requests since the last ``reset_health()``, in the shape every board banner reads."""
    return _HEALTH.health()


def reset_health() -> None:
    _HEALTH.reset()


def _failed(url: str, error: str) -> None:
    """One EDGAR request that failed for good: the banner's counter and the day's spend."""
    _HEALTH.call(error=error, endpoint=url)
    spend.count("sec", failures=1)


class SECUnavailable(RuntimeError):
    """SEC is treated as down for this process; no request was made."""


def breaker_open() -> bool:
    with _breaker_lock:
        return _clock() < _breaker["open_until"]


def reset_breaker() -> None:
    with _breaker_lock:
        _breaker["fails"] = 0
        _breaker["open_until"] = 0.0


def _breaker_ok() -> None:
    with _breaker_lock:
        _breaker["fails"] = 0


def _breaker_fail(immediate: bool = False) -> None:
    with _breaker_lock:
        _breaker["fails"] += 1
        if immediate or _breaker["fails"] >= _BREAKER_THRESHOLD:
            _breaker["open_until"] = _clock() + _BREAKER_COOLDOWN


def _throttle_local() -> None:
    """The in-process fallback: one bucket, this process only."""
    with _throttle_lock:
        wait = _THROTTLE_INTERVAL - (time.monotonic() - _throttle_last[0])
        if wait > 0:
            time.sleep(wait)
        _throttle_last[0] = time.monotonic()


def _throttle() -> None:
    """Pace one SEC request. Shared bucket when it can be taken, else the in-process fallback."""
    if sec_throttle.pace():
        _throttle_last[0] = time.monotonic()
        return
    _throttle_local()


def _retry_delay(resp, attempt: int) -> float:
    """Honor ``Retry-After`` when present, else exponential backoff."""
    raw = (resp.headers.get("Retry-After") or "").strip() if resp is not None else ""
    if raw:
        try:
            return min(max(0.0, float(raw)), _RETRY_AFTER_CAP)
        except ValueError:
            pass
    return _RETRY_BASE ** attempt


def _request(url: str, client=None, attempts: int | None = None, headers_out: dict | None = None) -> bytes:
    """GET one EDGAR URL through the shared throttle, 429/5xx/transport backoff and the breaker.

    The single retry point for every EDGAR caller. A 404 is raised (callers that
    treat it as "absent" catch ``httpx.HTTPStatusError``). With no ``client`` it
    uses ``httpx.get`` so the test suite's ``mock_httpx`` boundary still applies.
    ``attempts`` (default ``_MAX_RETRIES``) caps the requests this call may make: a caller
    with a per-night request budget passes 1 (#301), and a 429/5xx then fails at once.
    ``headers_out`` receives the answering response's headers (the SEC file step reports the file's
    ``Last-Modified``, #301 D21).
    """
    if breaker_open():
        raise SECUnavailable(f"SEC unavailable (circuit breaker open): {url}")
    attempts = _MAX_RETRIES if attempts is None else max(1, int(attempts))
    for attempt in range(attempts):
        _throttle()
        spend.count("sec", calls=1)         # sent, not answered: a request the SEC counted is spend (#166)
        try:
            if client is None:
                r = httpx.get(url, headers=_headers(), timeout=60, follow_redirects=True)
            else:
                r = client.get(url)
        except httpx.TransportError as e:
            if attempt < attempts - 1:
                time.sleep(_RETRY_BASE ** attempt)
                continue
            _breaker_fail()
            _failed(url, type(e).__name__)
            raise
        if r.status_code == 429:
            spend.count("sec", http_429=1)
        if r.status_code == 429 or 500 <= r.status_code < 600:
            if attempt < attempts - 1:
                time.sleep(_retry_delay(r, attempt))
                continue
            _breaker_fail()
            _failed(url, f"HTTP {r.status_code}")
            r.raise_for_status()
        if r.status_code == 403:
            _breaker_fail(immediate=True)
            _failed(url, "HTTP 403")
        else:
            # Counted as answered, 404 included: the object is absent, which is an answer and not a failure of
            # the provider. ``raise_for_status`` below is what the caller catches to read it as "absent".
            _breaker_ok()
            _HEALTH.call(endpoint=url)
        r.raise_for_status()
        if headers_out is not None:
            headers_out.update(dict(r.headers))
        return r.content
    raise RuntimeError(f"EDGAR request failed: {url}")  # pragma: no cover


def get_bytes(url: str, client=None) -> bytes:
    """Raw bytes for an EDGAR URL (throttled, backoff on 429/5xx)."""
    return _request(url, client)


def get_json(url: str, client=None, *, attempts: int | None = None, headers_out: dict | None = None) -> dict:
    """JSON for an EDGAR URL (throttled, backoff on 429/5xx; ``attempts`` and ``headers_out`` as in ``_request``)."""
    return json.loads(_request(url, client, attempts, headers_out).decode("utf-8"))


def get_text(url: str, client=None) -> str:
    """Decoded text for an EDGAR URL (throttled, backoff on 429/5xx)."""
    return _request(url, client).decode("utf-8", errors="replace")

# Short-term investments (#187): balance-sheet instants resolved PER PERIOD by
# ``_short_term_investments``. A TOTAL tag wins (the first present, never summed with another
# total); with no total, the AFS part (debt first, never both AFS tags) and the HTM part (the
# pre-CECL tag first, never both) are summed. Each counted fact must end on the date of that
# record's ``cash`` fact, so the figure can only understate liquidity.
_STI_TOTAL_TAGS = ["ShortTermInvestments", "MarketableSecuritiesCurrent"]
_STI_AFS_TAGS = ["AvailableForSaleSecuritiesDebtSecuritiesCurrent", "AvailableForSaleSecuritiesCurrent"]
_STI_HTM_TAGS = ["HeldToMaturitySecuritiesCurrent",
                 "DebtSecuritiesHeldToMaturityAmortizedCostAfterAllowanceForCreditLossCurrent"]

# us-gaap konsept adayları -> normalize alan (ilk eşleşen en güncel yıl serisi seçilir)
#
# A multi-tag field on the annual path keeps today's pick (the newest, then the longest series) and
# only EXTENDS it (#246): years a filer reported under an older tag are added when they are a hole
# inside that series or a contiguous run below it, each ending one fiscal year from its neighbour
# (``_backfill_history``). That function never bridges a gap, and a year the pick holds is never
# replaced. The add-only revenue concept below (#435) is the one exception to adjacency: its merge
# adds every year it reports that the pick lacks, so a revenue series can hold a non-adjacent pair.
# It never lands in the newest pair (measured: 5 of 152 filers gain a non-adjacent pair, 0 at the
# newest), so year-on-year growth — the last two non-null years — still reads the pick's own years.
# Quarterly series follow the same adjacency rule on quarters (``_backfill_quarters``, unknown-rules F).
#
# ``revenue`` reads the ASC 606 including-assessed-tax sibling
# (``RevenueFromContractWithCustomerIncludingAssessedTax``) LAST (#435): 341 US filers have a fresh
# record and no revenue, and 25 of 39 measured tag only that one in the newest annual period. It
# NEVER competes for the pick, though: the pick is exactly the one over the three older tags
# (``Revenues``, ``...ExcludingAssessedTax``, ``SalesRevenueNet``), and this tag then only ADDS the
# years that pick lacks (``_ADD_ONLY_CONCEPTS`` below). When those three hold no series at all, the
# including-tax series IS the primary, so the filers it is here for keep gaining revenue.
#
# Letting it win the pick was measured to regress filers that already had revenue: it ends later
# than the other tags often enough to be the newest series, and the merge then replaced years the
# older tags already reported (Regal Rexnord FY2022 3.81bn became 5.22bn, AST SpaceMobile FY2024
# moved by -68%, one filer lost eleven years). The premise that the two tax tags differ only by the
# assessed tax is false, so neither is "the narrower one" and neither may take a year from the
# other. A bank's own total net of interest expense is no tag of ``revenue`` here either: which companies are banks,
# and that their revenue is net interest plus noninterest income, is ``rcdata``'s ``bank_revenue.py`` (#3222). Since #450
# ``RevenuesNetOfInterestExpense`` and ``InterestAndDividendIncomeOperating`` are read into two fields
# of their own, one tag each, which no reader of ``revenue`` looks at, so no filer's revenue value
# moves. They are two fields and not one for the same reason the two tax tags may not merge: net of
# interest expense and gross interest and dividend income differ by the whole interest expense line,
# so one field fed by both would step wherever a filer switched tags, and the #246 backfill would
# read that step as history. No other tag that merely contains the word "Revenue" is a top line either
# (``ContractWithCustomerLiabilityRevenueRecognized``, ``IncreaseDecreaseInDeferredRevenue``,
# ``CostOfRevenue`` and pro-forma acquisition revenue).
#
# ``cost_of_revenue`` is the one exception: it is resolved PER PERIOD in strict
# priority order (``_PRIORITY_FIELDS`` below), never by the longest series, and it
# feeds ``gross_profit`` when a filer tags no ``GrossProfit`` (#234). Its list is
# deliberately only total-cost concepts: ``CostsAndExpenses``,
# ``OperatingCostsAndExpenses`` and ``CostOfGoodsAndServicesSoldAndOperatingExpenses``
# include operating expenses and must never be added, or the margin is understated.
#
# The investment fields (#187) are resolved per period too. ``short_term_investments`` is the
# only one that is ever counted (``core/liquidity.py``); ``marketable_securities_noncurrent``
# and ``long_term_investments`` (equity-method and strategic stakes, not cash-like) are stored
# for visibility and never enter a gate. None of the fields in ``_NEVER_A_RECORD`` adds a record.
#
# A concept listed here may be the primary only when no other tag of its field reports anything,
# and otherwise only adds the years the primary lacks (any missing year, not just a contiguous run).
# ``RegulatedAndUnregulatedOperatingRevenue`` (#105): a utility's total, measured on 14 filers' newest year (6 Nov
# 2026), 4 of which tag no other revenue line; a total, not a part, so it follows the same add-only rule.
# Unknown-rules E4 (avo G1, 11 Dec 2026): capex COMPONENT tags (GPOR tags only the oil-and-gas one), the wide IFRS
# purchase line, the IFRS continuing-operations cash flow and partnership equity (HESM, WLKP) follow the same rule, so
# none can replace a total a filer also tags. Components are never summed: of several capex components for one
# missing year, the largest positive value is taken (``_ADD_ONLY_LARGEST``); a lone 0 stays 0.
_CAPEX_ADD_ONLY = ("PaymentsForCapitalImprovements", "PaymentsToAcquireMachineryAndEquipment",
                   "PaymentsToAcquireOilAndGasProperty", "PaymentsToAcquireOtherPropertyPlantAndEquipment",
                   "PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets")
_OCF_ADD_ONLY = ("CashFlowsFromUsedInOperatingActivitiesContinuingOperations",)
_EQUITY_ADD_ONLY = ("PartnersCapital", "PartnersCapitalIncludingPortionAttributableToNoncontrollingInterest")
_ADD_ONLY_LARGEST = frozenset(_CAPEX_ADD_ONLY)
_E4_ADD_ONLY = frozenset({*_CAPEX_ADD_ONLY, *_OCF_ADD_ONLY, *_EQUITY_ADD_ONLY})


def _component_rank(val: float) -> tuple:
    """Of several capex components for one year: the largest positive; a 0 beats a negative (Gemini review 8)."""
    return (val > 0, val >= 0, val if val > 0 else 0.0)
_ADD_ONLY_CONCEPTS = frozenset({"RevenueFromContractWithCustomerIncludingAssessedTax",
                                "RegulatedAndUnregulatedOperatingRevenue",
                                *_CAPEX_ADD_ONLY, *_OCF_ADD_ONLY, *_EQUITY_ADD_ONLY})
# On quarters the utility total is read only when the field's other tags hold no quarter at all; it can never take
# a filer's quarterly pick nor fill one (the including-tax tag keeps its older rule). The E4 OCF and equity tags follow
# the same rule; capex components are not read on quarters at all (``_quarterly_facts``).
_QUARTERLY_LAST_RESORT = frozenset({"RegulatedAndUnregulatedOperatingRevenue",
                                    *_CAPEX_ADD_ONLY, *_OCF_ADD_ONLY, *_EQUITY_ADD_ONLY})

# #2063 T13: 242 filers at year end 2025 (CRNC, GUER, CDNL, DSP's 10-Ks; SEC frames, 22 Dec 2026) tag their cash only
# under these two. ``_fill_cash`` reads them for a period the mapped tags leave empty. The first is the restricted-cash
# total ``cash`` already reads, plus disposal groups (equal for 399 of 447 filers); ``Cash`` leaves out cash
# equivalents, so it can only understate and comes last.
_CASH_ADD_ONLY = ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsIncludingDisposalGroupAndDiscontinuedOperations",
                  "Cash")

# #3133: ONE Gas tags its whole revenue under the first of these only, since 2023. For a utility with other businesses it
# is one part, and the second tag is the other. Read by ``_fill_revenue`` only.
_REGULATED_REVENUE, _UNREGULATED_REVENUE = "RegulatedOperatingRevenue", "UnregulatedOperatingRevenue"


CONCEPTS = {
    "revenue": (["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                 "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue"],
                "USD"),
    # #450: a bank's income-statement top line, as tagged (see the comment above). One field per
    # tag, because the two tags are two different quantities: a single field would let the #246
    # backfill take a year from the other tag and store a series that steps on a tag change.
    "revenue_net_of_interest_expense": (["RevenuesNetOfInterestExpense"], "USD"),
    "interest_and_dividend_income": (["InterestAndDividendIncomeOperating"], "USD"),
    "gross_profit": (["GrossProfit"], "USD"),
    "cost_of_revenue": (["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold",
                         "CostOfServices"], "USD"),
    "ebit": (["OperatingIncomeLoss"], "USD"),
    # What belongs to the company's own shareholders (#2894): settled period by period in ``_net_income``, never by the
    # pick of the longest series, because ``ProfitLoss`` also holds the minority owners' part.
    "net_income": (["NetIncomeLoss", "ProfitLoss"], "USD"),
    # The whole group's profit, for a reader that sets it against the group's cash flow and assets (Earnings Radar R7).
    "net_income_incl_minority": (["ProfitLoss"], "USD"),
    "operating_cash_flow": (["NetCashProvidedByUsedInOperatingActivities",
                             "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations", *_OCF_ADD_ONLY], "USD"),
    "capex": (["PaymentsToAcquirePropertyPlantAndEquipment",
               "PaymentsToAcquireProductiveAssets", *_CAPEX_ADD_ONLY], "USD"),
    "depreciation": (["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet"], "USD"),
    # #271: the lines the fundamentals layer's D&A rungs 3 and 4 read (``rcdata/build/fundamentals/facts.py``);
    # ``depreciation`` itself stays the two rungs above, so the old store's records do not move.
    # Unknown-rules C1 (avo, 11 Dec 2026): cost of revenue tagged EXCLUDING D&A (DASH, GDDY, HWM, APPF, ANIP, AXSM,
    # USAC). A field of its own, layer-only, so ``cost_of_revenue`` and every gross profit it derives stay full-cost;
    # only the Fundamentals board reads it, as a margin before D&A with a note on the card.
    "cost_of_revenue_ex_da": (["CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"], "USD"),
    "depreciation_and_amortization": (["DepreciationAndAmortization"], "USD"),
    "depreciation_tangible": (["Depreciation"], "USD"),
    "amortization_intangibles": (["AmortizationOfIntangibleAssets"], "USD"),
    "current_assets": (["AssetsCurrent"], "USD"),
    "current_liabilities": (["LiabilitiesCurrent"], "USD"),
    "total_assets": (["Assets"], "USD"),
    "total_equity": (["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
                      *_EQUITY_ADD_ONLY], "USD"),
    "cash": (["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
              *_CASH_ADD_ONLY], "USD"),
    "short_term_investments": (_STI_TOTAL_TAGS + _STI_AFS_TAGS + _STI_HTM_TAGS, "USD"),
    "marketable_securities_noncurrent": (["MarketableSecuritiesNoncurrent",
                                          "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"], "USD"),
    "long_term_investments": (["LongTermInvestments"], "USD"),
    "lt_debt": (["LongTermDebtNoncurrent"], "USD"),
    "lt_debt_current": (["LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"], "USD"),
    # Debt components (#239). Stored next to the two fields above, read by nobody yet.
    "debt_and_lease_total": (["DebtAndCapitalLeaseObligations"], "USD"),
    "lt_debt_total": (["LongTermDebt"], "USD"),
    "debt_current": (["DebtCurrent"], "USD"),
    "short_term_borrowings": (["ShortTermBorrowings"], "USD"),
    "lt_debt_and_lease_noncurrent": (["LongTermDebtAndCapitalLeaseObligations"], "USD"),
    "convertible_debt_noncurrent": (["ConvertibleDebtNoncurrent", "ConvertibleLongTermNotesPayable"], "USD"),
    "convertible_debt_current": (["ConvertibleNotesPayableCurrent", "ConvertibleDebtCurrent"], "USD"),
    "notes_payable_noncurrent": (["LongTermNotesPayable"], "USD"),
    "notes_payable_current": (["NotesPayableCurrent"], "USD"),
    "line_of_credit": (["LineOfCredit"], "USD"),
    "line_of_credit_noncurrent": (["LongTermLineOfCredit"], "USD"),
    # #737: debt balances a filer may tag instead of the lines above. Read ONLY as a fallback, when those give no
    # total at all (``rcdata/build/fundamentals/facts.py`` ``_debt_lines``): measured 12 Nov 2026 on the stored
    # companyfacts, 104 of the 654 scored years without a total carry one of these. Mapped-but-not-a-balance tags
    # (``FinanceLeaseLiabilityUndiscountedExcessAmount``, ``DebtInstrumentCarryingAmount``,
    # ``LongTermDebtMaturities...``, the unamortized-discount and issuance-cost contras) are deliberately absent:
    # they are a schedule or a contra item, not what the company owes. Whole lines (current portion included):
    "convertible_debt": (["ConvertibleDebt"], "USD"),
    "convertible_notes_payable": (["ConvertibleNotesPayable"], "USD"),
    "senior_notes": (["SeniorNotes"], "USD"),
    "secured_debt": (["SecuredDebt"], "USD"),
    "notes_payable": (["NotesPayable"], "USD"),
    "other_lt_debt": (["OtherLongTermDebt"], "USD"),
    # Noncurrent lines:
    "senior_notes_noncurrent": (["SeniorLongTermNotes"], "USD"),
    "loans_payable_noncurrent": (["LongTermLoansPayable"], "USD"),
    "secured_debt_noncurrent": (["SecuredLongTermDebt"], "USD"),
    "bank_loans_noncurrent": (["LongTermLoansFromBank"], "USD"),
    "other_lt_debt_noncurrent": (["OtherLongTermDebtNoncurrent"], "USD"),
    # ORCL's 10-Q names its long-term debt here, its 10-K in ``LongTermNotesPayable``.
    "notes_and_loans_noncurrent": (["LongTermNotesAndLoans"], "USD"),
    # Current lines, and a short-term borrowing line:
    "line_of_credit_current": (["LinesOfCreditCurrent"], "USD"),
    "loans_payable_current": (["LoansPayableCurrent"], "USD"),
    "senior_notes_current": (["SeniorNotesCurrent"], "USD"),
    "short_term_bank_loans": (["ShortTermBankLoansAndNotesPayable"], "USD"),
    # #737, debt-PRESENCE signals. These four are read so the board can tell "this filer tagged no debt at all"
    # from "this filer tagged debt we do not sum". They are measured, 13 Nov 2026 on the stored companyfacts
    # (claude-coordinator notes/revenuechaser/notes/2026-11-13_1515_737-debt-free-inference-measurement.md): six
    # of the 307 names the inference would have called debt-free do tag a borrowing, under one of these concepts
    # -- TRN and CENX (5,442 m and 548 m combined debt, 272.8 m and 36.6 m interest paid) were read as net cash,
    # though neither passes a gate, so neither was ever rendered. They are NOT in ``facts.DEBT_LINES`` or ``facts.FALLBACK_DEBT_LINES``, so none is
    # summed: ``module_fundamentals/debt.py`` takes a name OUT of the inference on them, and ``facts._not_a_part``
    # refuses a total the first three contradict (#2658; the combined amount then is the total).
    # ``DebtInstrumentCarryingAmount`` is one instrument's carrying amount, not a balance (see the comment above
    # and ``rcdata/.../facts.py``), so it stays out of every total -- but a filer that tags it has debt.
    "notes_and_loans_payable": (["NotesAndLoansPayable"], "USD"),
    "debt_combined_total": (["DebtLongtermAndShorttermCombinedAmount"], "USD"),
    "unsecured_debt": (["UnsecuredDebt"], "USD"),
    "debt_instrument_carrying_amount": (["DebtInstrumentCarryingAmount"], "USD"),
    # #2994: Textron has neither a debt line nor an interest line for the whole company, only the years its debt falls
    # due (651 m in the fifth). One year's part of a debt, so the same kind of signal. Of the 2,062 filers with such a
    # table in 2025, 9 name no other debt and no interest expense; each of them owes something (frames of 29 Dec 2026).
    "debt_maturities": ([f"LongTermDebtMaturitiesRepaymentsOfPrincipal{when}" for when in (
        "InNextTwelveMonths", "InYearTwo", "InYearThree", "InYearFour", "InYearFive", "AfterYearFive")], "USD"),
    # Three current-debt spellings, in ``facts.FALLBACK_CURRENT_DEBT`` since #737 item 3. Measured 13 Nov 2026
    # (claude-coordinator notes/revenuechaser/notes/2026-11-13_1752_737-interest-floor-measurement.md): TR
    # (``LoansPayableToBankCurrent`` 1.0 m), CUE (``OtherLoansPayableCurrent`` 0.7 m) and DUOT
    # (``OtherNotesPayableCurrent``) tag a borrowing under these and nothing else, so the inference could not see
    # them. Alone, like a current line anywhere else (#239), they say "this filer has debt, and its size is not
    # readable", which takes the name out of the inference; beside a long-term line they are its current part.
    "loans_payable_to_bank_current": (["LoansPayableToBankCurrent"], "USD"),
    "other_loans_payable_current": (["OtherLoansPayableCurrent"], "USD"),
    "other_notes_payable_current": (["OtherNotesPayableCurrent"], "USD"),
    "finance_lease_noncurrent": (["FinanceLeaseLiabilityNoncurrent"], "USD"),
    "finance_lease_current": (["FinanceLeaseLiabilityCurrent"], "USD"),
    "operating_lease_noncurrent": (["OperatingLeaseLiabilityNoncurrent"], "USD"),
    "operating_lease_current": (["OperatingLeaseLiabilityCurrent"], "USD"),
    # #1348 (3 Dec 2026): the undivided totals. Of 538 us-gaap filers whose 2019+ debt sits >2 % under Compustat's
    # with no lease line read, a 60-company sample of their stored companyfacts found 47 tagging only
    # ``OperatingLeaseLiability`` (no current/noncurrent split). Stored for visibility like the split fields, never
    # summed into debt (decision 5 keeps leases out of ``total_debt``).
    "finance_lease_total": (["FinanceLeaseLiability"], "USD"),
    "operating_lease_total": (["OperatingLeaseLiability"], "USD"),
    "receivables": (["AccountsReceivableNetCurrent"], "USD"),
    "inventory": (["InventoryNet"], "USD"),
    "payables": (["AccountsPayableCurrent"], "USD"),
    "rd_expense": (["ResearchAndDevelopmentExpense"], "USD"),
    # #158 (125c): buyback and SBC are NEW fields, never alternates of an existing one. Both are
    # cash-flow items reported as 3 / 6 / 9 month YTD in a 10-Q, so their quarters are derived.
    # SBC is the cash-flow add-back (``ShareBasedCompensation``, the figure next to
    # ``operating_cash_flow``), not the income-statement expense (``AllocatedShareBasedCompensationExpense``):
    # the add-back is the line that sits in the same statement as the buyback it is compared with
    # (#13, #76) and the two tags are never mixed in one field.
    "share_repurchases": (["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"], "USD"),
    "share_based_compensation": (["ShareBasedCompensation"], "USD"),
    # #645 G1 (fundamentals freeze, avo 10 Nov 2026): the Financials engines' tax rate (provision / pre-tax) and
    # interest cover, which only Yahoo supplied. Flows, layer-only (no old record moves) and possibly negative (a tax
    # benefit, a pre-tax loss), so not in ``_NON_NEGATIVE_FLOWS``. The two multi-tag fields are strict priority: their
    # tags are different quantities, never merged.
    "income_tax_expense": (["IncomeTaxExpenseBenefit"], "USD"),
    "pretax_income": (["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                       "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquity"
                       "MethodInvestments"], "USD"),
    "interest_expense": (["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt",
                          "InterestAndDebtExpense"], "USD"),
    # #737, interest-PRESENCE signals. Four names the debt-free inference read write their interest
    # under a label the ladder above does not carry (measured 13 Nov 2026 on the stored companyfacts: GENI
    # ``InterestExpenseBorrowings`` 5.4 m, KYMR / ROG / GLUE ``InterestExpenseOther`` 4.2 / 0.4 / 0.14 m). They are
    # NOT added to ``interest_expense``: that field feeds the interest-cover and tax-rate engines (#645), and
    # widening its ladder would move figures those boards already serve. Read here, consulted by
    # ``module_fundamentals/debt.py`` alone, they only take a name out of the inference.
    "interest_expense_borrowings": (["InterestExpenseBorrowings"], "USD"),
    "interest_expense_other": (["InterestExpenseOther"], "USD"),
    # #2994: the same kind of signal for a filer that names its interest only in the cash flow statement (Paccar). Paid,
    # not expensed, and gross or net of what was capitalised: no reader may take it for ``interest_expense``.
    "interest_paid": (["InterestPaidNet", "InterestPaid"], "USD"),
    "diluted_shares": (["WeightedAverageNumberOfDilutedSharesOutstanding"], "shares"),
    "basic_shares": (["WeightedAverageNumberOfSharesOutstandingBasic"], "shares"),
}

# The debt component fields (#239). Collected wide, defined late: ``total_debt`` below is still
# ``lt_debt + lt_debt_current`` and no reader looks at these. Several of them overlap (a total
# next to its parts, a line of credit next to its noncurrent part), so they must never be
# summed here: the definition of "debt" is a later, measured decision. Operating leases are
# stored for visibility only: EBITDA is already after rent, so they are not borrowings.
_DEBT_COMPONENT_FIELDS = frozenset({
    "debt_and_lease_total", "lt_debt_total", "debt_current", "short_term_borrowings",
    "lt_debt_and_lease_noncurrent", "convertible_debt_noncurrent", "convertible_debt_current",
    "notes_payable_noncurrent", "notes_payable_current", "line_of_credit", "line_of_credit_noncurrent",
    "finance_lease_noncurrent", "finance_lease_current",
    # #737, the fallback balances. Like the fields above they are collected wide and never summed here.
    "convertible_debt", "convertible_notes_payable", "senior_notes", "secured_debt", "notes_payable",
    "other_lt_debt", "senior_notes_noncurrent", "loans_payable_noncurrent", "secured_debt_noncurrent",
    "bank_loans_noncurrent", "other_lt_debt_noncurrent", "notes_and_loans_noncurrent", "line_of_credit_current",
    "loans_payable_current", "senior_notes_current", "short_term_bank_loans",
    # #737's presence signals. Collected like the rest, summed nowhere (the comment at their concepts).
    "notes_and_loans_payable", "debt_combined_total", "unsecured_debt", "debt_instrument_carrying_amount",
    "debt_maturities",
    "loans_payable_to_bank_current", "other_loans_payable_current", "other_notes_payable_current",
    "operating_lease_noncurrent", "operating_lease_current", "finance_lease_total", "operating_lease_total"})

# Fields whose concept list is a strict priority order, resolved period by period.
_PRIORITY_FIELDS = frozenset({"cost_of_revenue", "marketable_securities_noncurrent",
                              "long_term_investments", "share_repurchases",
                              "share_based_compensation", "pretax_income", "interest_expense",
                              "interest_expense_borrowings", "interest_expense_other",
                              "interest_paid"}) | _DEBT_COMPONENT_FIELDS

# #271: the fields only the fundamentals layer reads (its D&A rungs, the current lines), so no old record moves.
_LAYER_ONLY_FIELDS = frozenset({"cost_of_revenue_ex_da", "net_income_incl_minority",
                                "depreciation_and_amortization", "depreciation_tangible", "amortization_intangibles",
                                "current_assets", "current_liabilities",
                                "income_tax_expense", "pretax_income", "interest_expense",
                                "interest_expense_borrowings", "interest_expense_other", "interest_paid"})

# The two bank top lines of #450, grouped so the sets below name them once.
_BANK_TOP_LINE_FIELDS = frozenset({"revenue_net_of_interest_expense", "interest_and_dividend_income"})

# Fields that never add a record: the readers take the last record as the latest period, so a
# period holding only these fields is no period. ``short_term_investments`` has its own
# resolution (``_short_term_investments``) and so is not in ``_PRIORITY_FIELDS``.
_NEVER_A_RECORD = frozenset({"cost_of_revenue", "short_term_investments",
                             "marketable_securities_noncurrent", "long_term_investments",
                             "share_repurchases", "share_based_compensation",
                             }) | _DEBT_COMPONENT_FIELDS | _BANK_TOP_LINE_FIELDS | _LAYER_ONLY_FIELDS

# Flows that cannot be negative. A YTD difference that comes out negative for one of them (a Q4 whose
# FY was restated for discontinued operations while the 9M was not) is dropped and flagged
# ``<field>_suspect``, never ``abs()``. Operating cash flow, net income and EBIT may be negative.
# The two bank top lines (#450) are deliberately out: ``RevenuesNetOfInterestExpense`` can be
# genuinely negative (net interest expense plus large securities losses), unlike ``revenue``, so a
# negative derived quarter of theirs is kept and carries no ``_suspect`` flag.
_NON_NEGATIVE_FLOWS = frozenset({"revenue", "cost_of_revenue", "cost_of_revenue_ex_da", "capex", "depreciation", "rd_expense",
                                 "depreciation_and_amortization", "depreciation_tangible", "amortization_intangibles",
                                 "share_repurchases", "share_based_compensation"})

# Fields written only when they hold a value: a record has no such key when the filer reports none.
# Every older field is present on every record with ``None``; only a new field can take this shape, and
# it is the right one for the bank top lines (#450), which no reader consumes yet: "this filer reports
# no bank top line" must not look like a stored zero.
#
# An absent key therefore means one of TWO things: the filer reports neither tag, OR the row was
# extracted before #450. ``edgar_financials`` has no TTL, ``get_fundamentals`` returns a stored row
# unconditionally and no re-extraction script exists, so the first reader of these fields has to land
# an ``EXTRACT_VERSION`` bump TOGETHER with a re-extraction: the bump alone does not fill them, and on
# its own it marks the whole scored universe behind (``module_fundamentals/history.py``). That is why
# this change leaves the version at 2.
_OMIT_WHEN_ABSENT = _BANK_TOP_LINE_FIELDS | _LAYER_ONLY_FIELDS
# The omitted fields that still carry a period end: the cost before D&A is a flow a trailing year sums (unknown-rules
# C1, Gemini review 1), and it ends with the revenue it is read beside, so it never moves a record's end.
_OMIT_END = _OMIT_WHEN_ABSENT - {"cost_of_revenue_ex_da"}

# Version of the extraction rules, stored in ``meta`` of every row this module writes and in
# ``parquet/sec/companyfacts/cik=<cik>/extract_version``. A bump now retypes every company from its
# held raw at the next fetch, with no SEC request. A row without it was extracted before #158 (no
# YTD-derived quarters, no per-field filed/accn). Bump it whenever a change here alters what a
# re-extraction would store.
# 3: the unknown-rules extraction (#2064, #2070, #2079), landed with the re-extraction build of 11 Dec 2026.
# 4: the filer's own year-to-date rows (``facts.YTD``) where a quarter of the year is missing (avo 11 Dec 2026, CRMD).
# 5: a year's D&A narrower than its four quarters takes the wider line its annual report tags (``facts._widen_year_da``,
#    #2172 K1, avo 14 Dec 2026), so Net Debt / EBITDA before and after the build rest on two bases.
# 6: a fact filed before its period starts (a future schedule) is not read (facts._drop_projections, #2158), and the IFRS bank top line and lease liabilities (#2210).
# 7: a converted fact's USD copy (``_in_usd``, same filing as its own unit) gives the span its USD value (#2434).
# 8: an IFRS filer's ``LongtermBorrowings`` is its noncurrent line when its ``Borrowings`` holds it plus the current
#    borrowings, which are then added to total_debt (facts._ifrs_long_term_is_noncurrent, #2273 item 2).
# 9: two more cash tags where the mapped ones report nothing (``_fill_cash``, #2063 T13).
# 10: a total_debt that a larger debt line of its own sheet contradicts is the filer's combined amount or unknown
#    (facts._not_a_part, #2658), and both units of an IFRS concept in one currency are converted (facts._in_usd, #2432).
# 11: a filer that reports in USD now is served the USD figures of its USD reports before our conversions
#    (facts._usd_reports, #2840); a total_debt below zero, or of a converted line and one
#    restated in USD since, is unknown (facts._not_a_part, #2758).
# 12: net_income is the shareholders' own part in every period (``_net_income``), and the group's profit is a field of
#    its own, net_income_incl_minority; no quarter is derived from a proxy statement's fact (#2897).
#    Released with it, all in ``facts.py``: a year the 10-K dates as its last quarter is the year (#2731), a debt balance
#    a later report dates a year too early is left out (#2902), IFRS ``Borrowings`` and its short-term part are not added
#    (#2853), a quarter's debt gives way to its yearly balance sheet (#2857), and property income is no ebit (#2749).
# 13: a quarter that files only the group's profit keeps it where the nearest quarters that show both have no minority part
#    (``_net_income``, #2981).
# 14 is used up: the SEC round of 28 December was taken back (PR #3172). 15 and 16 are not used.
# 17: a cost of revenue that is one part of the cost of sales is not served, nor the gross profit derived from it
#    (rcdata/build/fundamentals/partial_cost.py, #2989).
# 18: rules of ``facts.py``. A debt line left out or counted twice is put right where the filer's own figures prove it
#    (#3119, #3154: TSM 2025; CSIQ 2021, by ``LongTermNotesAndLoans``); a quarter tagged with another period's flow or
#    the wrong sign is computed from the filer's cumulative figures or left out (#3120); a revenue that is only a side
#    line gives way to the whole (#2992); two reports' tags on another line are not read (#3185).
# 19: a share count filed in thousands or millions is put right (``facts._share_units``, #3000), and a filed net income
#    that the filer's own EPS, EPS line and group profit contradict together gives way (``_put_right``, #3001).
#    Of the tags of 14, one that repeats the whole profit is no part (Calumet: the round of 28 Dec 2026 was rolled back
#    for it), and the periods they open stay empty where the EPS line contradicts the group's profit.
#    A plain part of 0 gives way to one of them that the EPS line proves (Estee Lauder 2024: 390 m).
#    What 14 held is back: the minority owners' part is also read from the other tags filers put it under
#    (``_net_income``, #3035): Hamilton Insurance's quarter to September 2026 is 81.5 m, not the group's 228.2 m.
#    ``LongTermNotesAndLoans`` is a long-term debt line where the mapped ones give no total (ORCL's 10-Q, #3098).
# 20: a quarter that a later filing corrects (a 10-K's quarterly note) is served corrected where the year bears it out
#    (``_corrections``, #3140), and a fourth quarter nobody files is then the year less the three corrected quarters.
#    A gross profit nobody files is not a corrected revenue less the cost of the old report.
#    New: ``interest_paid`` (#2994), a layer-only field no board reads.
# 21: a quarter nobody files is the difference of two cumulative figures on one basis: where a later year's report
#    restated only one of them, both are taken from before that (``_difference``, #2973, #3213; Digital Realty's
#    operating profit of October to December 2025: 112.6 m, not minus 840.1 m), and a quarter's revenue, cost
#    and gross profit are brought onto one basis (``_add_up``). New: ``debt_maturities``, read with ``interest_paid``
#    by ``module_fundamentals/debt.py`` (#2994).
# 22: a 10-Q's figure under another quarter's dates gives way to that quarter's own (``_under_other_dates``, #3151; Gilead's
#    profit of July to September 2011), a merger partner's year in an 8-K to the annual report's (``_own_years``, #3121;
#    Essential Utilities' last quarter of 2025: 132.7 m, not 627.3 m), and a revenue that the statement's own lines
#    contradict to the one they prove, also where it is the larger one (``facts._whole_revenue``, #3213; Hasbro).
#    A figure a report gives a thousand or a million times too small or too large gives way to the right one
#    (``wrong_unit.py``, #3092; Allakos' loss of 2022: 320.0 m, not 320 thousand), and a year before the first that shows both
#    the group's and the shareholders' profit is judged by that one (``_net_income``, #2981).
#    A bank's revenue is its net interest income plus its noninterest income (``bank_revenue.py``, #3222; Wells Fargo 2025:
#    83,699 m, none before).
#    With them the rules of ``facts.py`` for costs, balances and a year's own day (#3186, #2978, #3141), for money under
#    hyperinflation accounting (#2974), and the years under an accounting standard the company left (#3141).
# 23: depreciation on one line. The quarters stay on the tag of the year where that covers the newest one too
#    (``_the_years_tag``, #3337; Entergy's 60 quarters to 2023 are back), a quarter whose only line leaves the
#    amortization out is unknown beside wider ones (``facts._drop_narrow_quarters``, #3339; IDACORP, June 2026), and a
#    year takes its quarters' wider line also where a later report restated that (``facts._widen_year_da``, #3344).
#    Income taxes filed under the interest tag are not read (``facts.TAXES_AS_INTEREST``, #3361; AvePoint, Zedge).
#    A gross profit nobody files is not taken from a revenue and a cost of two bases (``_on_one_basis``, #2973; IHS).
# 24: a loss per share that a report files as a profit gets its minus back where the report's own net income and shares
#    prove it (``turned_eps.py``, #3369; TMC 2025: -0.83, not 0.83).
# 25: a tax, a cash flow or a profit whose sign the statement itself proves wrong is served with the right one
#    (``turned_lines.py``, #3354; Crown Castle's tax, GoodRx 2021), and a year older than a corrected quarter goes with
#    the quarters of before (Onto Innovation, June and December 2018).
# 26: old years whose ``Revenues`` are only a side line get the revenue (#3392; Hasbro 2015: 4,447.5 m, not 1,971.9 m),
#    and a report whose table of quarters stands a year off loses the whole table (#3248; Chesapeake Utilities 2020).
#    A 10-K's quarter that begins up to three days off the 10-Q's is the same one where only it makes the year, and a
#    gross profit of the larger group leaves the smaller one's revenue (#3300; Twin Disc December 2025, Honeywell
#    September 2025).
# 27: a quarter that a later report gives anew under another tag, where that figure makes the four quarters the year
#    (#3300; Kinetik March 2024: 11.55 m, not 233.559 m).
# 28: a balance is a year's only where its report's own year ends (#3398; BXP's June 2026 was a year, and its quarter
#    had no balance), and a balance sheet with a wrong day gets the right one (HeartSciences, 30 April 2026).
# 29: every copied line of a year goes, not only its revenue and profit, and the proof of a paydown reads the corrected
#    figures (#3358; Fidus 2021, operating cash flow: 167.9 m, not -105.5 m).
# 30: a yearly report the SEC's answer holds only notes of, a 40-F whose XBRL came with its amendment and a company the SEC
#    has no answer of are read from the report's own file (``own_xbrl.py``, #3473; DAVI 2025). The proofs of a wrong unit
#    and of a rounded copy are stricter (#3362), and so are two of ``facts.py`` no company needs today (#3363).
#    Total debt: the large line where a small one answered for the whole, a bank's borrowings that close its balance
#    sheet (#3371; Friedman, Medallion), debts of several kinds that the balance sheet proves apart (#3471; Lumentum 2019:
#    845.8 m, not 483.1 m), a quarter's paydown that the cash flow statement shows (#3479; XPEL, June 2023), no credit line
#    that is only its size (#3491; Taylor Devices) and no zero beside debt in a court's hands (#3324; Wolfspeed).
#    A small tax gets its sign from the report's own lines (#3400; IMAX 2017), a share count is no figure per share
#    (#3324), and a bank's year restated within 2 % is the newest one (#3376).
EXTRACT_VERSION = 30


_CIK_MAP_CACHE: list[dict] = []          # one slot; get_fundamentals asks per ticker, on a thread pool
_CIK_MAP_LOCK = threading.Lock()


def _cik_map() -> dict:
    """ticker -> ``{cik, name}`` from the SEC's ``company_tickers.json``, once per process (see ``reset_cik_map``).

    The two stored sources it read first (``sec_exchange_file``, ``sec_company_tickers``) lived in the old
    ``raw.duckdb`` and went with it (#860).
    """
    with _CIK_MAP_LOCK:
        if _CIK_MAP_CACHE:
            return _CIK_MAP_CACHE[0]
        payload = get_json(f"{SEC_WWW_BASE}/files/company_tickers.json")
        out = {row["ticker"]: {"cik": _as_cik(row["cik_str"]), "name": row["title"]} for row in payload.values()}
        out = {t: v for t, v in out.items() if v["cik"] is not None}
        _CIK_MAP_CACHE.append(out)
        return out


def reset_cik_map() -> None:
    """Forget the cached map.

    Called by the tests' autouse fixture. **Accepted limit:** nothing calls it in the dashboard, so a long-lived
    process keeps the map it built until it restarts. The nightly pull runs in another process, so a reset there
    could not reach this one anyway, and the map only grows a handful of tickers a night (#301 review SHOULD-b).
    A restart is the refresh; add a MAX(run_at) freshness check here if that ever stops being enough."""
    with _CIK_MAP_LOCK:
        _CIK_MAP_CACHE.clear()


def _as_cik(value) -> int | None:
    """The CIK as an int; the store keeps it as TEXT."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _gaap(facts: dict) -> dict:
    return facts.get("facts", {}).get("us-gaap", {})


# One fiscal year in days, 52/53-week filers included (364 and 371 day years, a few days of drift).
_YEAR_DAYS = (350, 380)


def _one_year_apart(older_end: str, newer_end: str) -> bool:
    from datetime import date as _date
    try:
        days = (_date.fromisoformat(newer_end) - _date.fromisoformat(older_end)).days
    except ValueError:
        return False
    return _YEAR_DAYS[0] <= days <= _YEAR_DAYS[1]


def _backfill_history(primary: dict[str, tuple[float, str]],
                      all_series: list[dict[str, tuple[float, str]]]) -> dict[str, tuple[float, str]]:
    """Extend today's pick (``primary``) with years a filer reported under an older tag (#246).

    The primary keeps every year it holds, value and end date. A year it lacks is added only when
    it is (a) a hole inside the primary's span that a whole run of other-tag years closes, or
    (b) one of a contiguous run directly below the primary's earliest year, and in both cases only
    if its period end is one fiscal year (``_YEAR_DAYS``) from the year next to it. A calendar-year
    key one apart is not always an adjacent fiscal year (a fiscal-year end change, or a key from before
    ``_year_key``). The chain stops at the first year that is missing or fails, and nothing is added
    above the newest year. So THIS function never bridges a gap: the readers take the last two
    NON-NULL revenues as year-on-year growth, and 2026 against 2024 must stay "unknown". Of several
    tags reporting one added year, the first in concept-list order whose end fits wins.

    That adjacency is what this function adds. The add-only revenue merge that runs after it
    (``_annual_facts``, #435) adds any year the pick lacks, adjacent or not, so the result of the
    whole extraction can hold a non-adjacent pair of years; it is never at the newest pair, which
    stays adjacent-or-primary (the ``_ADD_ONLY_CONCEPTS`` note above has the measurement).
    """
    candidates: dict[str, list[tuple[float, str]]] = {}
    for series in all_series:
        for year, val_end in series.items():
            if year not in primary:
                candidates.setdefault(year, []).append(val_end)
    merged = dict(primary)

    def pick(year: int, fits) -> tuple[float, str] | None:
        return next((c for c in candidates.get(str(year), []) if fits(c[1])), None)

    years = sorted(int(y) for y in primary if y.isdigit())
    for lower, upper in zip(years, years[1:]):  # holes inside the primary's span: all or nothing
        run: dict[str, tuple[float, str]] = {}
        previous_end = primary[str(lower)][1]
        for year in range(lower + 1, upper):
            hit = pick(year, lambda end, prev=previous_end: _one_year_apart(prev, end))
            if hit is None:
                break
            run[str(year)] = hit
            previous_end = hit[1]
        else:
            if _one_year_apart(previous_end, primary[str(upper)][1]):
                merged.update(run)
    if years:  # a contiguous run below the earliest year
        year, newer_end = years[0] - 1, primary[str(years[0])][1]
        while True:
            hit = pick(year, lambda end, newer=newer_end: _one_year_apart(end, newer))
            if hit is None:
                break
            merged[str(year)] = hit
            year, newer_end = year - 1, hit[1]
    return merged


# The forms whose facts are a company's annual statements (#105). An annual fact is normally stamped
# ``fp: "FY"``, and that is the pick below; but ``fp`` is the fiscal period of the FILING, not of the fact, and
# some filers' annual facts carry a quarter there instead, which left a tagged year unread (the nine
# period-matching filers of the 2026-10-23 gap measurement). Such a fact may only ADD a year no ``fp: "FY"``
# fact of any tag reports -- never replace one -- and only from one of these forms, so a 10-Q's cumulative
# figure can never enter an annual series.
_ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A"})


# Unknown-rules E4, case B (BJRI, CAKE, NDLS, TTMI): a 52/53-week year that ends in the first days of January is the
# fiscal year before, so its key is that year. Keyed by ``end[:4]`` alone, a filer's FY2022 (ended 2023-01-03) and
# FY2023 (ended 2023-12-30) shared the key 2023 and one shadowed the other; KTB's FY2025 (ended 2026-01-03) was keyed
# 2026 and left 2025 empty. A year anchored on 31 December ends at most 3 days into January (measured on the raw store,
# 11 Dec 2026: every moved end is 1-3 January); a wider window would make a year anchored near 7 January collide
# (Gemini review 6). An INSTANT on those days (an opening balance, a subsequent event) never beats one dated inside the
# keyed year (Gemini review 2): it is the year's balance only when the filer has none dated in the year.
_JANUARY_SPILL_DAYS = 3
_SAME_YEAR_DAYS = 14          # two ends this close are one fiscal year (a restated comparative's date)


def _year_key(end: str) -> str:
    """The fiscal-year key of an annual period end (``YYYY-MM-DD``)."""
    if end[5:7] == "01" and end[8:10].isdigit() and int(end[8:10]) <= _JANUARY_SPILL_DAYS and end[:4].isdigit():
        return str(int(end[:4]) - 1)
    return end[:4]


class _Fact(tuple):
    """``(value, period_end)`` that also carries ``.info``, the provenance of the chosen fact.

    It unpacks as the plain pair every existing reader expects. ``info`` holds ``filed`` and ``accn``
    of the fact (a derived value: the later fact's accn, the later filed date), ``start`` (flows),
    ``derived`` (True for a YTD difference) and ``ytd`` (the cumulative fact ending on the same date).
    """
    def __new__(cls, val, end, info=None):
        obj = super().__new__(cls, (val, end))
        obj.info = info or {}
        return obj


def _annual_facts(facts: dict, concepts: list[str], unit: str,
                  non_usd: set[str] | None = None) -> dict[str, tuple[float, str]]:
    """{fiscal_year: (value, period_end)} of the best concept series.

    ``non_usd``, when given, collects the currencies other than ``unit`` a money concept was tagged in when it has
    no ``unit`` fact at all (#46). Those values are never read: the unit is recorded, not converted.
    """
    from datetime import date as _date
    best: dict[str, tuple[float, str]] = {}

    def _one(concept: str, annual_fp: bool = True) -> dict[str, tuple[float, str]]:
        """The concept's annual series. ``annual_fp`` False reads the facts the ``fp: "FY"`` pass skips:
        an annual-form fact stamped with a quarter (#105), which only fills a year the pass left empty."""
        tagged = _gaap(facts).get(concept, {}).get("units") or {}
        units = tagged.get(unit, [])
        if non_usd is not None and unit == "USD" and not units and annual_fp:
            # #46: a money concept with no USD fact. A share count cannot reach here: its fields are read at "shares".
            non_usd.update(set(tagged) - {unit})
        # Grok review: a spill-day end is the year before's only when that calendar year holds no OTHER fiscal year
        # of this concept (an end more than ``_SAME_YEAR_DAYS`` away, e.g. a June year before a fiscal-year change).
        own_ends = sorted({f["end"] for f in units if f.get("start") and f.get("end") and f.get("form") in _ANNUAL_FORMS
                           and (_span_days(f["start"], f["end"]) or 0) > 330})      # the concept's fiscal years

        def key_of(end: str) -> str:
            year = _year_key(end)
            if year != end[:4] and any(e[:4] == year and e != end and (_span_days(e, end) or 0) > _SAME_YEAR_DAYS
                                       and _year_key(e) == year for e in own_ends):
                return end[:4]
            return year
        by_year: dict[str, tuple[str, float, str, str, str]] = {}
        for f in units:
            if annual_fp:
                if f.get("fp") != "FY":
                    continue
            elif f.get("fp") == "FY" or f.get("form") not in _ANNUAL_FORMS:
                continue
            end = f.get("end") or ""
            start = f.get("start") or ""
            val = to_float(f.get("val"))
            if not end or val is None:
                continue
            # Yıllık gerçek = ~1 yıllık dönem (fp restated filing'lerde güvenilir değil)
            if start:
                try:
                    if (_date.fromisoformat(end) - _date.fromisoformat(start)).days <= 330:
                        continue
                except ValueError:
                    pass
            year = key_of(end)
            filed = f.get("filed") or ""
            cur = by_year.get(year)
            # A flow, or an instant dated inside the keyed year, outranks a spill-day instant; then the later filing,
            # then (a same-filing tie) the later end.
            inside, cur_inside = bool(start) or end[:4] == year, cur is not None and (bool(cur[4]) or cur[2][:4] == year)
            if cur is None or (inside, filed, end) > (cur_inside, cur[0], cur[2]):
                by_year[year] = (filed, val, end, f.get("accn") or "", start)
        return {y: _Fact(v, e, {"filed": fl, "accn": ac, "start": st or None})
                for y, (fl, v, e, ac, st) in by_year.items()}

    # En güncel (maks yıl) ve en kapsamlı konsept serisini seç; diğer konseptler yalnızca onun
    # eksik bıraktığı bitişik yılları ekler (#246). An add-only concept (#435) does not compete:
    # it is left out of ``best`` here and adds its years after the merge, so it can never take a
    # year an older tag already holds.
    found: dict[str, dict[str, tuple[float, str]]] = {}
    for concept in concepts:
        if concept in _ADD_ONLY_CONCEPTS:
            continue
        series = _one(concept)
        if not series:
            continue
        found[concept] = series
        if not best or max(series) > max(best) or (max(series) == max(best) and len(series) > len(best)):
            best = series
    merged = _backfill_history(best, list(found.values())) if best else {}
    added: dict[str, str] = {}

    def add(concept: str, series: dict) -> None:
        for year, val_end in series.items():
            if year not in merged:
                merged[year], added[year] = val_end, concept
            elif (concept in _ADD_ONLY_LARGEST and added.get(year) in _ADD_ONLY_LARGEST
                  and _component_rank(val_end[0]) > _component_rank(merged[year][0])):
                merged[year], added[year] = val_end, concept    # capex components: the largest, never a sum

    for concept in concepts:  # the years the pick lacks, older, newer or inside a hole — adjacent or not (#435)
        if concept in _ADD_ONLY_CONCEPTS and concept not in _E4_ADD_ONLY:
            add(concept, _one(concept))
    # #105 period matching: a year no tag reports under ``fp: "FY"``, taken from an annual-form fact stamped with a
    # quarter, in the field's tag order. It runs after every merge above, so it can only add. The E4 tags come after
    # it (Gemini review 7): a total stamped with a quarter is still the total, ahead of any component.
    for concept in concepts:
        if concept not in _E4_ADD_ONLY:
            for year, val_end in _one(concept, annual_fp=False).items():
                merged.setdefault(year, val_end)
    for annual_fp in (True, False):
        for concept in concepts:
            if concept in _E4_ADD_ONLY:
                add(concept, _one(concept, annual_fp=annual_fp))
    return merged


# Day spans of the periods a 10-Q / 10-K reports. A discrete quarter is 60-150 days (as before); the
# cumulative (YTD) facts of one fiscal year all start on the fiscal year's first day: 6 months
# (~182 days), 9 months (~273) and the full year (364-371 days for 52/53-week filers).
_QUARTER_DAYS = (60, 150)
_SAME_QUARTER_TOL = 0.01    # a filling tag agrees with the pick on every shared quarter (rounding)
_FOUR_QUARTERS_TOL = 0.002  # four filed quarters add up to the filed year (rounding)
_SAME_MARGIN_TOL = 0.05     # a gross profit this share of the revenue off leaves the margin as it is
_TWIN_DAYS = 45      # two period ends this close can be one period
_NO_MINORITY_TOL = 0.02     # the group's profit and the shareholders' part this close: no minority part worth a gap
_RESTATED_TOL = 0.005       # a later filing's figure further off than this is a restatement, not other rounding
_ADDS_UP_TOL = 0.02     # revenue, less its cost, less the gross profit: within this share of the revenue it adds up
_OFF_PACE = 2.5         # a quarter this many times the average of its year's earlier ones, or this small a part of it
_DENIED_TOL = 0.1       # the line the EPS stands on this far from the group's profit speaks against it
_YTD_DAYS = {6: (160, 200), 9: (250, 290), 12: (350, 380)}


def _span_days(start: str, end: str) -> int | None:
    from datetime import date as _date
    try:
        return (_date.fromisoformat(end) - _date.fromisoformat(start)).days
    except ValueError:
        return None


def _months_of(days: int) -> int | None:
    """3 / 6 / 9 / 12 for a discrete quarter or a YTD span, else None (stub periods are skipped)."""
    if _QUARTER_DAYS[0] <= days <= _QUARTER_DAYS[1]:
        return 3
    for months, (lo, hi) in _YTD_DAYS.items():
        if lo <= days <= hi:
            return months
    return None


def _rounding(value: float) -> float:
    """The unit ``value`` is rounded to: 1e7 for 80,000,000."""
    unit = 1.0
    while value and value % (unit * 10) == 0:
        unit *= 10
    return unit


def _worse_copy(old: float, later: float, unit: float) -> bool:
    """Whether ``later`` is ``old`` written less well: as nothing, rounded, in thousands or millions, or with the other
    sign. A rounded figure is up to half its own unit off (and at most 5 %: 100 m is no rounded 110 m), or a whole
    ``unit`` of its filing's quarters: a note's are made to add up."""
    if not old or not later:
        return not later
    if _equal(-old, later) or any(_equal(old, later * scale) for scale in (1e3, 1e6)):
        return True
    own = _rounding(later)
    return any(u >= 1e3 and old % u != 0 and abs(old - later) <= off
               for u, off in ((own, min(own / 2, 0.05 * abs(old))), (unit, unit)))


def _as_filed(fact: _Fact) -> list[float]:
    """The value of ``fact``, and the one its 10-Q reported where a later filing corrected it (#3140). A 10-K may correct
    one tag only, so two tags are the same quantity when either value agrees."""
    return [v for v in (fact[0], getattr(fact, "info", {}).get("was")) if v is not None]


def _newest(fact: _Fact) -> float:
    """The value of ``fact`` by the newest two cumulative figures, also where it stepped back (``_difference``)."""
    value = getattr(fact, "info", {}).get("newest")
    return fact[0] if value is None else value


def _known(fact: _Fact) -> list[float]:
    """Every value two tags can agree on: one may have stepped back to before a restatement and the other not
    (Electromed's June 2018)."""
    return [*_as_filed(fact), _newest(fact)]


def _adjoining(span: tuple[str, str], count: int, spans) -> list[list[tuple[str, str]]]:
    """Every row of ``count`` adjoining quarters among ``spans`` that fills ``span``: more than one where a quarter is
    filed twice, a day apart. Keurig Dr Pepper's quarters of 2017 leave eight days between them."""
    inside = sorted(k for k in spans if span[0] <= k[0] and k[1] <= span[1])
    rows = [[k] for k in inside if k[0] == span[0]]
    for _ in range(count - 1):
        rows = [[*row, k] for row in rows for k in inside if 0 < (_span_days(row[-1][1], k[0]) or 0) <= 10]
    return [row for row in rows if row[-1][1] == span[1]]


_FAR_OFF = 0.1          # a later figure this far from the 10-Q's needs more than its own word (#3140)
_TIMES_OFF = 5          # and one this many times larger or smaller may not break the last quarter
_MOVED_WITH = 0.1       # a longer period restated by this part of the quarter's change moved with it


def _corrections(reported: dict[tuple[str, str], tuple], notes: dict[tuple[str, str], list[tuple]],
                 cumulative: dict[tuple[str, str], set[float]], latest: dict[tuple[str, str], tuple],
                 repeated: dict[tuple[str, str], bool], amended: set[str],
                 longer: dict[tuple[str, str], dict[float, set[str]]]) -> dict[tuple[str, str], tuple]:
    """The later filing's fact per span whose value takes the place of the one a 10-Q reported (#3140).

    The four quarters of a fiscal year decide where all are filed: the later figures (the newest of ``notes``, which are
    in the order of filing) are taken where only they add up to the year, and no later figure where they do not. A year
    filed anew counts as it stands now, and as it was only where neither set adds up to that (General Electric, 2021) and
    the later figures are no further from it than the reported ones.
    Where both add up the later figures are taken together, unless one of them is doubtful or replaces a figure that two
    10-Qs gave (``repeated``; NewHydrogen's 10-K of 2023 mistypes two quarters and still adds up). Where a quarter is
    missing each is taken unless it is far off and nothing speaks for it (``believed``), or doubtful: the reported one
    written less well, a longer period's figure under a quarter's dates (LiveWire, September 2022; LabCorp, March 2014),
    or one of an 8-K/A (``amended``), which can hold the statements of a company it bought (Neuronetics, September 2023).

    Where neither set is the year as it stands, the notes of one filing can be, the newest such filing first: a 10-Q has
    replaced one of its quarters since (Gilead, 2011), or a later filing has mistagged one (Itron, 2014). They are taken
    whole, with a quarter no 10-Q gives: Stanley Black & Decker's 10-Ks date last quarters a year off."""
    units: dict[str, float] = {}        # what each filing rounds its quarters to
    filings: dict[tuple[str, str], dict[tuple[str, str], tuple]] = {}
    for span, said in notes.items():
        for note in said:
            filings.setdefault(note[0][1:3], {})[span] = note
            if note[1]:
                units[note[0][2]] = min(_rounding(note[1]), units.get(note[0][2], 1e6))

    def corrects(span: tuple[str, str], note: tuple) -> bool:
        rank, value, _ = reported[span]
        return bool(rank[0]) and note[0][1] > rank[1] and note[1] != value

    def adds_up(source: dict, row: list, values: set[float]) -> bool:
        total = sum(source.get(k, reported[k])[1] for k in row)
        return any(abs(total - v) <= _FOUR_QUARTERS_TOL * abs(v) for v in values)

    def off(source: dict, row: list, year: tuple[str, str]) -> float:
        return abs(sum(source.get(k, reported[k])[1] for k in row) - latest[year][1])

    def doubtful(span: tuple[str, str], note: tuple) -> bool:
        return (_worse_copy(reported[span][1], note[1], units.get(note[0][2], 1.0))
                or note[1] and any(note[1] in values for (start, end), values in cumulative.items()
                                   if end == span[1] or start <= span[0] and span[1] <= end)
                # TIC Solutions' 10-K puts the five months to December 2024 under the two to September as well.
                or note[1] and any(note[0][2] in values.get(note[1], ()) for (start, end), values in longer.items()
                                   if end > span[1] and abs(_span_days(start, span[0]) or 0) <= 3))

    def changes(source: dict, row: list) -> dict:
        return {k: source[k] for k in row if k in source and corrects(k, source[k])}

    def weak(changed: dict) -> bool:
        return any(repeated[k] or doubtful(k, note) for k, note in changed.items())

    newest = {k: said[-1] for k, said in notes.items() if corrects(k, said[-1])}
    tested, settled, taken, unsettled = set(), set(), {}, []
    for year, values in cumulative.items():
        now = {latest[year][1]}
        for row in _adjoining(year, 4, reported) if _months_of(_span_days(*year)) == 12 else ():
            tested |= newest.keys() & set(row)
            for figures in (now, values):
                old_fits, later_fits = adds_up(reported, row, figures), adds_up(newest, row, figures)
                if old_fits or later_fits:
                    break
            # The year as it was: only where that brings the quarters no further from the year as it stands (GM, 2016).
            if figures is values and off(newest, row, year) > off(reported, row, year):
                later_fits = False
            # Where both add up the later figures are taken together or not at all: half of them would break the year.
            if later_fits and not (old_fits and weak(changes(newest, row))):
                taken.update(changes(newest, row))
            if adds_up(reported, row, now) or adds_up(newest, row, now):
                settled |= set(row)
            else:
                unsettled.append((row, now))
    for row, now in unsettled:
        one = next((filings[key] for key in sorted(filings, reverse=True) if adds_up(filings[key], row, now)), None)
        if one:
            changed = changes(one, row)
            rest = {k: one[k] for k in row if k in one and k not in changed}
            if adds_up({**reported, **rest}, row, now) and weak(changed):
                changed = {}
            unfiled = {k: note for k, note in rest.items() if not reported[k][0][0]}
            # Elvictor's 10-K of 2025 is a quarter off: its last quarter does not fit the three of the 10-Qs.
            # What is taken replaces the row, or two versions of the year would mix (Conagra, May 2011).
            whole = {**changed, **unfiled} if adds_up({**changed, **unfiled}, row, now) else changed
            # Of a quarter filed twice, a day apart, the other row can be the year already: its quarters stay.
            kept = {k: note for k, note in taken.items() if k not in row or k in settled}
            fresh = {k: note for k, note in whole.items() if k not in settled}
            if fresh and (not settled & set(row) or adds_up({**kept, **fresh}, row, now)):
                taken = {**kept, **fresh}
                settled |= set(row)

    def restated(span: tuple[str, str], by: float) -> bool:
        return any(abs(a - b) >= _MOVED_WITH * abs(by) for (start, end), values in longer.items()
                   if start <= span[0] and span[1] <= end for a, b in itertools.combinations(values, 2))

    def twice(span: tuple[str, str]) -> bool:
        """Two 10-Qs gave the figure; the second can date the quarter's first day a day off (Independent Bank, 2013)."""
        return repeated.get(span, False) or any(
            k != span and k[1] == span[1] and abs(_span_days(k[0], span[0]) or 0) <= 10
            and v[0][0] == 2 and _equal(v[1], reported[span][1]) for k, v in reported.items())

    def breaks_the_last_quarter(span: tuple[str, str]) -> bool:
        """The later figures leave a last quarter, the year less the three filed ones, further from the others."""
        for year in cumulative:
            if _months_of(_span_days(*year)) == 12 and year[0] <= span[0] and span[1] <= year[1]:
                row = {k[1]: k for k in reported if year[0] <= k[0] and k[1] <= year[1]}.values()
                if len(row) == 3 and year[1] not in {k[1] for k in row}:
                    old, new = [reported[k][1] for k in row], [newest.get(k, reported[k])[1] for k in row]
                    old, new = ([*q, latest[year][1] - sum(q)] for q in (old, new))
                    return max(new) - min(new) > max(old) - min(old)
        return False

    def believed(span: tuple[str, str], note: tuple) -> bool:
        """A sentence of a later 10-K can hold another figure under the quarter's dates (LabCorp, March 2014: 904 m for
        203 m), and without a fourth quarter no year speaks against it. So one more than a tenth off is taken where a
        longer period was restated with it; else only where no two 10-Qs gave the old one. One several times off may not
        break the last quarter either (Albany 2017: 15.8 m for 152.4 m), and a 10-Q filed since it first came has the
        last word (Darling's 10-Ks for 2014 and 2015 both say 14.9 m, the 10-Q between them 775.2 m)."""
        rank, old, _ = reported[span]
        new = note[1]
        if abs(new - old) <= _FAR_OFF * abs(old):
            return True
        far = max(abs(old), abs(new)) > _TIMES_OFF * min(abs(old), abs(new))
        if far and any(n[1] == new and n[0][1] < rank[1] for n in notes[span]) or abs(new + old) <= _FAR_OFF * abs(old):
            return False        # the second: a lost minus sign (Cyclacel, September 2021: 0.934 m for -0.998 m)
        return restated(span, new - old) or not twice(span) and not (far and breaks_the_last_quarter(span))

    untested = {k: note for k, note in newest.items()
                if k not in tested and note[0][2] not in amended and not doubtful(k, note)}
    stand = {k for k, note in untested.items() if believed(k, note)}
    # A report's table of quarters is taken whole: Post Holdings' 10-K of 2026 moves two by 6 m and one by 19 m.
    tables = collections.Counter(untested[k][0][2] for k in stand)
    untested = {k: note for k, note in untested.items() if k in stand or tables[note[0][2]] >= 2}
    return {**untested, **taken}


def _under_other_dates(latest: dict[tuple[str, str], tuple], states: dict[tuple[str, str], list[tuple]],
                       closes: dict[str, str]) -> dict[tuple[str, str], tuple]:
    """The 10-Q's fact per quarter that stands again, because a later 10-Q put another quarter's under its dates (#3151).

    A 10-Q tells its own quarter and the one a year before; ``closes`` is the last day each reports on. Where the newest
    figure of a quarter comes from a 10-Q of any other quarter, the newest figure of a 10-Q that does tell this one takes
    its place on either proof: it is the figure of a quarter that report tells (Gilead's 10-Q of March 2013 has the 442.0 m
    of March 2012 under September 2011 too), or a longer span adds up with the older figure. A figure with which a longer
    span adds up stays: a bank's table of five quarters is right."""
    quarters = {k: v for k, v in latest.items() if _months_of(v[2]) == 3}
    told = {k: said for k, known in states.items() if k in quarters and (said := [f for f in known if f[0][0] == 2])}

    def tells(rank: tuple, end: str) -> bool:
        """The day of filing says it too: Aimco's 10-Q of March 2026 dates its own quarter to January."""
        days, filed = _span_days(end, closes[rank[2]]) or 0, _span_days(end, rank[1]) or 0
        return 0 <= days <= 20 or 340 <= days <= 390 or 365 <= filed <= 455

    def fits(span: tuple[str, str], value: float) -> bool:
        return any(abs(sum(value if k == span else quarters[k][1] for k in row) - total) <= _FOUR_QUARTERS_TOL * abs(total)
                   for year, (_, total, days) in latest.items()
                   if (_months_of(days) or 0) > 3 and year[0] <= span[0] and span[1] <= year[1]
                   for row in _adjoining(year, _months_of(days) // 3, quarters) if span in row)

    def of_a_told_one(value: float, rank: tuple, span: tuple[str, str], old: float) -> bool:
        """Also as a note rounds it (Commercial Metals: 8.1 m for 8,059,000), at most 5 % off as in ``_worse_copy`` (10 m
        is no rounded 13 m, #3362), or as two cumulative figures leave it, but never where the old figure is as near."""
        def left(year: tuple[str, str]) -> list[float]:
            return [latest[year][1] - (old if k == span else fact[1]) for k, fact in latest.items() if k[0] == year[0]
                    and _QUARTER_DAYS[0] <= (_span_days(k[1], year[1]) or 0) <= _QUARTER_DAYS[1]]

        digits = str(int(abs(value)))
        rounded = 10 ** (len(digits) - len(digits.rstrip("0"))) / 2 if value and value % 1000 == 0 else 0
        near = max(min(rounded, 0.05 * abs(value)), 1e-9 * abs(value))      # 1.11 - 0.6 is not quite 0.51
        said = [f[1] for k, facts in told.items() if k[1] != span[1] and tells(rank, k[1]) for f in facts]
        said += [val for k in latest if k[1] != span[1] and tells(rank, k[1]) for val in left(k)]
        return bool(value) and any(abs(val - value) <= near and abs(val - value) < abs(old - value) for val in said)

    out = {}
    for span, said in sorted(told.items()):
        rank, value, _ = max(said)
        old = max((f for f in said if tells(f[0], span[1])), default=None)
        if tells(rank, span[1]) or old is None or old[1] == value or fits(span, value):
            continue
        if fits(span, old[1]) or of_a_told_one(value, rank, span, old[1]):
            out[span] = quarters[span] = (*old[:2], quarters[span][2])
    return out


def _own_years(states: dict[tuple[str, str], list[tuple]]) -> dict[tuple[str, str], tuple]:
    """The annual report's fact per fiscal year that stands for the fourth quarter instead of a later 8-K's (#3121): a
    merger's 8-K can hold the other company's year (Essential Utilities' of March 2026 has American Water's 1,111.0 m,
    its own 10-K 616.4 m). The 8-K's year stands where that 8-K restates an earlier part of it, or where
    another report restates its nine months and the 8-K's year goes with them (Microbot's 10-Qs of 2015 do, and
    its 8-K of 2017 has the year of the company it merged with)."""
    out = {}
    for (start, end), known in states.items():
        (_, _, accn, _), value, form = max(known)
        annual = max((f for f in known if f[2].startswith(("10-K", "20-F", "40-F"))), default=None)
        if (_months_of(_span_days(start, end)) != 12 or not form.startswith("8-K") or annual is None
                or abs(annual[1] - value) <= _RESTATED_TOL * abs(value)):
            continue
        parts = {k: sorted(said) for k, said in states.items()
                 if start <= k[0] and k[1] < end and (_span_days(k[1], end) or 0) >= _QUARTER_DAYS[0]}
        nine = next((said for k, said in parts.items() if k[0] == start and _months_of(_span_days(*k)) == 9), [])
        before = [f[1] for f in nine if f[0][1] <= annual[0][1]]
        restated = before and abs(nine[-1][1] - before[-1]) > _RESTATED_TOL * abs(before[-1])
        if any(f[0][2] == accn for said in parts.values() for f in said) or restated and (
                abs(value - nine[-1][1] * 4 / 3) <= abs(annual[1] - nine[-1][1] * 4 / 3) + _FAR_OFF * abs(annual[1])):
            continue
        out[start, end] = annual
    return out


def _restatement(states: list[tuple[str, float, str]]) -> tuple[str, float, str] | None:
    """``(the day the served value was first filed, the value before it, the form that changed it)`` of one span's
    ``(filed, value, form)`` states, oldest first. None when no later report changed it (UWM filed its own year 2020 and
    that of the shell it merged with on one day), or the change took back an error (DBV Technologies' 10-K/A gave its
    loss of 2024 as a profit, once)."""
    since, now, by = states[-1]

    def other(value: float) -> bool:
        return abs(value - now) > _RESTATED_TOL * max(abs(value), abs(now))

    for i, (filed, value, form) in reversed(list(enumerate(states))):
        if other(value):
            back = filed == since or any(not other(v) for _, v, _ in states[:i])
            return None if back else (since, value, by)
        since, by = filed, form
    return None


def _off_pace(longer: float, shorter: float, before: int) -> float:
    """How many times the quarter between two cumulative figures is off the average of the ``before`` quarters in the
    shorter one, up or down; endless for one that is not above zero, 1 where there is no average."""
    pace = (longer - shorter) * before / shorter if shorter > 0 else shorter == 0 <= longer
    return max(pace, 1 / pace) if pace > 0 else float("inf")


def _since_both(*figures: list[tuple[str, float, str]]) -> list[list[tuple[str, float, str]]]:
    """The states of each figure from the day on which both had been filed. Array Technologies' first report of its year
    2021 corrected the gross profit of nine months: that is no restatement beside it, the one two years later is."""
    day = max(states[0][0] for states in figures)
    return [states[max((i for i, s in enumerate(states) if s[0] <= day)):] for states in figures]


def _in_force(longer: list[tuple[str, float, str]], shorter: list[tuple[str, float, str]]) -> tuple[float, float]:
    """The two figures as they stood on the last day both were reported; the first one of a figure that came later."""
    day = min(longer[-1][0], shorter[-1][0])
    return tuple(next((v for filed, v, _ in reversed(states) if filed <= day), states[0][1])
                 for states in (longer, shorter))


def _changed_on(states: list[tuple[str, float, str]], value: float) -> str | None:
    """The day of the first report that gives something else after ``value`` was given for the last time."""
    last = max(i for i, state in enumerate(states) if state[1] == value)
    return next((filed for filed, val, _ in states[last + 1:] if abs(val - value) > _RESTATED_TOL * abs(value)), None)


def _difference(longer: list[tuple[str, float, str]],
                shorter: list[tuple[str, float, str]]) -> tuple[float, float] | None:
    """The two cumulative figures (their ``(filed, value, form)`` states) a quarter lies between, both as they stood
    before a later year's report restated one of them and never the other. None otherwise: the newest two belong
    together.

    Kontoor's 2025: nine months filed as 2,134.4 m and restated in 2026 to 1,582.1 m, the year (3,152.5 m) not yet.
    Measured 26 Dec 2026 on 18,673 such quarters that the filer also reports by themselves: within 1 % of the first
    report in 76 % of them, against 10 % for the newest two (#2973). An amended report corrects its own period, and
    there the newest two are the better pair (111 on 230 companies), also where it corrected the other figure: BKV's
    year 2025 was put on its new basis by a 10-K/A, its nine months by the next 10-Q. So they are where the later
    report only turned a sign that did not fit the other figure's (Americas Gold's capital spending of 2024), or only
    took back a filing in the wrong unit: NextDecade's interest paid in nine months of 2025 was 46,339 m first and
    46.339 m a year later. And they are where the shorter figure was first filed after the longer one, as next year's
    comparative: RadNet's nine months of 2019, first under this tag in November 2020, are on the basis of the year as
    its next 10-K gives it (56 filed quarters agree with that, 27 do not; 29 Dec 2026), unless a report between them
    still gives the year as before (Australian Oilseeds, June 2024). Zura Bio slipped the other way
    (96,000 dollars repeated as 96), and there the first report is the one that fits. Nothing is on another basis than
    a shorter figure of zero: a later report then corrected the quarter itself (The Awareness Group, September 2024).

    A year restated twice goes back to before both (CommScope's 2022: 9,228 m, 7,525 m, 5,789 m, beside nine months of
    6,910 m). With ``_since_both`` that decides 42 half years and nine months of 768 companies, each with a quarter the
    filer also reports by itself: 36 now agree with it, 12 did before (30 Dec 2026)."""
    new_long, new_short = _restatement(longer), _restatement(shorter)
    if any(new and new[2].endswith("/A") for new in (new_long, new_short)):
        return None
    if new_long and shorter[0][0] > longer[0][0] and not any(shorter[0][0] < day < new_long[0] for day, _, _ in longer):
        return None

    def worse(before: float, now: float, other: float) -> bool:
        if before * other <= 0 and abs(before + now) <= _RESTATED_TOL * abs(now):
            return True
        slip = any(_equal(before, now * scale) or _equal(before * scale, now) for scale in (1e3, 1e6))
        return slip and (not other or max(abs(before / other), abs(other / before))
                         >= max(abs(now / other), abs(other / now)))

    before = _in_force(longer, shorter)
    if new_long and not new_short and new_long[0] > shorter[-1][0]:
        return None if not before[1] or worse(before[0], longer[-1][1], before[1]) else before
    if new_short and not new_long and new_short[0] > longer[-1][0]:
        return None if worse(before[1], shorter[-1][1], before[0]) else before
    return None


def _moved_reports(facts: dict) -> set[tuple[str, str]]:
    """``(report, period end)`` of the revenues that stood on another basis than the shorter figure beside them before a
    restatement (``misplaced`` in ``_flow_quarters``): so do that report's profit and cash flow of the same months,
    whose size tells nothing."""
    found: set[tuple[str, str]] = set()
    for tag in CONCEPTS["revenue"][0]:
        flow = [f for f in (_gaap(facts).get(tag, {}).get("units") or {}).get("USD", []) if f.get("start")]
        _flow_quarters(flow, found=found)
    return found


def _flow_quarters(units: list[dict], moved=(), found: set[tuple[str, str]] | None = None,
                   never_negative: bool = False) -> dict[str, _Fact]:
    """Discrete quarters of one additive USD flow concept, from its 3 / 6 / 9 / 12 month facts (#158).

    Facts are keyed by ``(start, end)``, never by ``end`` alone (a 6M fact ends on the same day as the
    3M Q2 fact), the latest ``filed`` wins (a restated 10-Q; a later 10-K's quarter by the rule of
    ``_corrections``), and ``fp`` is not used: a 10-Q lists the prior year's comparatives under the same
    ``fp``. A reported 3M fact is the quarter. Where there is none, the quarter is the difference of two
    cumulative facts that SHARE a ``start`` (the fiscal year's first day, so 52/53-week and non-December
    years match without a calendar): Q2 = 6M − 3M,
    Q3 = 9M − 6M, Q4 = FY − 9M. Both facts come from this one concept. A missing link is a gap. A nine-month
    fact older than a correction of its quarters is not used for Q4 where all three are filed: the year less those is.
    A 10-Q's figure under another quarter's dates gives way to that quarter's own (``_under_other_dates``).
    A merger partner's year in an 8-K gives way to the annual report's (``_own_years``).
    Where only one of the two cumulative facts was restated, both are taken from before that (``_difference``), unless
    the year stood on the new basis from the start (``moved_already``), or the quarter is then out of all proportion and
    the newest two give one that is not (``misplaced``; the reports that show it go into ``found``, and ``moved`` are
    those the filer's revenue found).
    Each quarter's ``info["ytd"]`` is the cumulative fact ending on the same day, when there is one.
    """
    from datetime import date as _date, timedelta
    latest: dict[tuple[str, str], tuple] = {}
    noted: dict[tuple[str, str], list[tuple]] = {}      # the 3M facts of the other reports: a 10-K's quarterly note
    cumulative: dict[tuple[str, str], set[float]] = {}      # every value of a 6 / 9 / 12 month span
    said: dict[tuple[str, str], dict[float, set[str]]] = {}     # the 10-Qs behind each value of a quarter
    closes: dict[str, str] = {}     # the last day each 10-Q reports on
    amended: set[str] = set()       # the 8-K/As with a quarter
    longer: dict[tuple[str, str], dict[float, set[str]]] = {}   # the reports behind each value of any longer span
    states: dict[tuple[str, str], list[tuple]] = {}     # every ``(rank, value, form)`` of a span
    repeated: dict[tuple[str, str], list[tuple]] = {}   # the same of a year in a 10-Q
    for f in units:
        start, end = f.get("start") or "", f.get("end") or ""
        val = to_float(f.get("val"))
        if not start or not end or val is None:
            continue
        days = _span_days(start, end)
        if days is None:
            continue
        if days > _QUARTER_DAYS[1] and "14A" not in (f.get("form") or "") and "14C" not in (f.get("form") or ""):
            longer.setdefault((start, end), {}).setdefault(val, set()).add(f.get("accn") or "")
        if _months_of(days) is None:
            continue
        months = _months_of(days)
        filed = (f.get("filed") or "", f.get("accn") or "", val)
        if months == 12 and (f.get("form") or "").startswith("10-Q"):
            repeated.setdefault((start, end), []).append(((0, *filed), val, f["form"]))
            continue  # a 10-Q's trailing-twelve-month column is no fiscal year and no YTD fact
        if "14A" in (f.get("form") or "") or "14C" in (f.get("form") or ""):
            continue  # a proxy statement's pay table repeats the year's profit rounded, often in the wrong unit (#2897)
        # A 3M fact filed under fp Q1-Q4 is what the pre-#158 extraction counted, a 10-Q's before any other report's; a
        # 3M fact of another report (a 10-K's quarterly note) takes its place only as a correction (#3140).
        form = f.get("form") or ""
        is_q = months == 3 and f.get("fp") in ("Q1", "Q2", "Q3", "Q4")
        own = is_q and form.startswith("10-Q")
        # The other company's figures can stand in a merger's S-4 or a listing's S-1, so neither corrects anything.
        corrects = form.startswith(("10-K", "10-Q", "8-K")) or is_q and form.startswith("6-K")
        rank = (2 if own else 1 if is_q else 0, *filed)
        states.setdefault((start, end), []).append((rank, val, form))
        cur = latest.get((start, end))
        if cur is None or rank > cur[0]:
            latest[(start, end)] = (rank, val, days)
        if form.startswith("10-Q"):
            closes[rank[2]] = max(end, closes.get(rank[2], ""))
        if months > 3:
            cumulative.setdefault((start, end), set()).add(val)
        elif own:
            said.setdefault((start, end), {}).setdefault(val, set()).add(rank[2])
        elif corrects:
            noted.setdefault((start, end), []).append((rank, val, days))
            if form == "8-K/A":
                amended.add(rank[2])
    # The 8-K's year can be the filer's own all the same, less a business it sold (Kratos' of 2017): the quarter by it is
    # the second choice, taken where only that fits the other lines (``_add_up``).
    set_aside: dict[tuple[str, str], tuple[float, str]] = {}
    for span, year in _own_years(states).items():
        # The day of the first report after the annual one: a second 8-K can repeat the recast year.
        set_aside[span] = latest[span][1], min(state[0][1] for state in states[span] if state[0] > year[0])
        latest[span] = (*year[:2], latest[span][2])
        states[span] = [state for state in states[span] if state[0] <= year[0]]
    for span, own in _under_other_dates(latest, states, closes).items():
        latest[span] = own
        states[span] = [state for state in states[span] if state[0] <= own[0]]
    # A 10-Q says when a year was restated where another report gives that value too (Marriott Vacations' 2012, in July
    # 2013), be it in thousands: DISH put the revenue of one quarter there.
    for span, known in repeated.items():
        given = [val for _, val, _ in states.get(span, ())]
        states.setdefault(span, []).extend(
            state for state in known if any(_equal(state[1], val * scale) for val in given for scale in (1, 1e3)))
    quarters = {k: v for k, v in latest.items() if _months_of(v[2]) == 3}
    # A 10-K may date a quarter's first day up to three days off the 10-Q's. It is the same quarter where only its
    # figure makes the four quarters the year (Twin Disc, December 2025: 14.909 m from 28 September, not 22.371 m).
    fits = lambda row, year: abs(sum(row) - year) <= _FOUR_QUARTERS_TOL * abs(year)
    for span in noted.keys() - said.keys():
        note = max(noted[span], key=lambda note: note[0][1:])
        for twin in [k for k in said if k[1] == span[1] and abs(_span_days(k[0], span[0]) or 0) <= 3]:
            if any(_months_of(_span_days(*year)) == 12 and twin in row
                   and fits([note[1] if k == twin else quarters[k][1] for k in row], latest[year][1])
                   and not fits([quarters[k][1] for k in row], latest[year][1])
                   for year in cumulative for row in _adjoining(year, 4, quarters)):
                noted.setdefault(twin, []).append(note)
    corrected = _corrections(quarters, {k: sorted(v, key=lambda note: note[0][1:]) for k, v in noted.items()}, cumulative,
                             latest, {k: len(said.get(k, {}).get(quarters[k][1], ())) > 1 for k in noted},
                             amended, longer)
    facts = [{"start": s, "end": e, "val": v, "q": r[0] > 0, "filed": r[1], "accn": r[2], "months": _months_of(d)}
             for (s, e), (r, v, d) in latest.items()]

    def repeated_in(f: dict) -> set[str]:
        """The reports that repeat the figure: a correction of revenue in one of them stands beside this cost."""
        return {rank[2] for rank, val, _ in noted.get((f["start"], f["end"]), ()) if val == f["val"]}

    for f in facts:
        f["repeated_in"] = repeated_in(f)
        if note := corrected.get((f["start"], f["end"])):
            rank, val, _ = note
            f.update(was=dict(f), val=val, filed=rank[1], accn=rank[2], uncorrected=f["val"], by={rank[2]})
            f["repeated_in"] = repeated_in(f)

    def filed_as(f: dict) -> list[tuple[str, float, str]]:
        """The states of ``f``'s span up to the one it was taken from, oldest first: a quarter's from the same kind of
        report."""
        last = latest[f["start"], f["end"]][0]
        return [(rank[1], val, form) for rank, val, form in sorted(states[f["start"], f["end"]])
                if rank[0] == last[0] and rank <= last]

    def year_before_restated_to(f: dict, value: float) -> float | None:
        """What share of the same months of the year before was left by the report that gave ``f``'s span this value;
        None where it did not restate them."""
        report = next(rank for rank, val, _ in sorted(states[f["start"], f["end"]]) if val == value)
        for (start, end), known in states.items():
            if (_months_of(_span_days(start, end)) == f["months"]
                    and _YEAR_DAYS[0] <= (_span_days(start, f["start"]) or 0) <= _YEAR_DAYS[1]):
                here = [val for rank, val, _ in sorted(known) if rank[2] == report[2]]
                before = [val for rank, val, _ in sorted(known) if rank[1] < report[1]]
                if here and before and abs(here[-1] - before[-1]) > _RESTATED_TOL * max(abs(here[-1]), abs(before[-1])):
                    return here[-1] / before[-1] if before[-1] else None
        return None

    def moved_already(before: tuple[float, float], year: dict, nine: dict) -> bool:
        """Whether the year stands on the basis that its nine months are restated to later: its report restated the year
        before too (Harmonic's 2025, without its video business), the nine months' had not yet (Aimco's had, for the
        first of its two sales of 2025), and the nine months come nearer to the same share by the later restatement
        (Honeywell's do not: the year is without Solstice, the later nine months are without the aerospace part too)."""
        share = year_before_restated_to(year, before[0])
        if share is None or year_before_restated_to(nine, before[1]) is not None:
            return False
        if not 0 < share < 1 or before[1] <= 0:
            return True         # no part was taken out of a profit: a share says nothing (Aimco's 2024)
        return abs(nine["val"] - share * before[1]) < abs(before[1] - share * before[1])

    one_sided = all(val >= 0 for known in states.values() for _, val, _ in known)

    def misplaced(before: tuple[float, float], longer: dict, shorter: dict) -> bool:
        """Whether the figures ``before`` a restatement are of two bases themselves: a merger's year holds the other
        company from its first report on (Republic Airways' 1,346.4 m beside nine months of Mesa, 278.2 m, restated to
        968.6 m), or the shorter figure is new under this tag. Only for a line no report gives below zero; a profit
        has no pace. A flow that cannot be negative (``never_negative``) may be filed so by mistake all the same: PROG
        gave its share-based pay of 2022 as 1.7 m beside 13.9 m for nine months, and as 17.5 m a year later. Of 3,843
        such quarters at 576 companies 158 stay with the newest two by this and by ``turned``: the filer's own first
        report agrees with those in 11, with the figures before in 5 (28 Dec 2026)."""
        quarters = shorter["months"] // 3
        off, newest = _off_pace(*before, quarters), _off_pace(longer["val"], shorter["val"], quarters)
        below_zero = before[0] < before[1] and longer["val"] >= shorter["val"] >= 0  # the newest can be 0: SkyAI's 2025
        return below_zero and (one_sided or never_negative) or one_sided and off > max(_OFF_PACE, 2 * newest)

    # A start is a fiscal year's first day when a 6M / 9M / 12M fact begins there, or when a 3M fact
    # begins right after a 12M fact ended (a Q1 whose year has no longer fact yet).
    year_ends = [f["end"] for f in facts if f["months"] == 12]
    fiscal_starts = {f["start"] for f in facts if f["months"] > 3}
    for f in facts:
        if f["months"] == 3 and any(0 < (_date.fromisoformat(f["start"]) - _date.fromisoformat(e)).days <= 7
                                    for e in year_ends):
            fiscal_starts.add(f["start"])
    chains: dict[str, dict[int, dict]] = {}
    ytd_at: dict[str, dict] = {}
    for f in facts:
        if f["start"] not in fiscal_starts:
            continue
        chains.setdefault(f["start"], {})[f["months"]] = f
        cur = ytd_at.get(f["end"])
        key = lambda x: (x["months"], x["filed"], x["accn"], x["start"])  # the longest span wins a tie
        if cur is None or key(f) > key(cur):
            ytd_at[f["end"]] = f

    out: dict[str, _Fact] = {}
    discrete: dict[str, dict] = {}
    for f in facts:
        if f["months"] == 3:
            cur = discrete.get(f["end"])
            if cur is None or (f["q"], f["filed"], f["accn"], f["start"]) > (cur["q"], cur["filed"], cur["accn"], cur["start"]):
                discrete[f["end"]] = f
    picked: dict[str, dict] = {end: {**f, "derived": False} for end, f in discrete.items()}
    stood: dict[str, list[tuple[str, float]]] = {}      # quarter end -> what the reports up to a day gave
    for (start, end), known in states.items():
        if _months_of(_span_days(start, end)) == 3:
            stood.setdefault(end, []).extend((rank[1], val) for rank, val, _ in known)
    threes = {(f["start"], f["end"]): f for f in facts if f["months"] == 3}
    for chain in chains.values():
        for lo, hi in ((3, 6), (6, 9), (9, 12)):
            a, b = chain.get(lo), chain.get(hi)
            if not a or not b:
                continue
            gap = _span_days(a["end"], b["end"])
            if gap is None or not _QUARTER_DAYS[0] <= gap <= _QUARTER_DAYS[1]:
                continue
            long, short = filed_as(b), filed_as(a)
            for day in {filed for filed, _, _ in long + short}:
                pair = [[val for filed, val, _ in figure if filed <= day][-1:] for figure in (long, short)]
                if all(pair):
                    stood.setdefault(b["end"], []).append((day, pair[0][0] - pair[1][0]))
            one_basis = other = None
            if "was" not in a:      # a corrected quarter is on the later basis itself (Baxter's first quarter of 2018)
                as_long, as_short = _since_both(long, short)
                one_basis = _difference(as_long, as_short)
                new_long, new_short = _restatement(as_long), _restatement(as_short)
                # The choice ``_add_up`` has beside this quarter. DowDuPont's cost of 2017 was corrected once before the
                # restatement that split the company, and its gross profit of the last quarter is of between the two.
                if one_basis:
                    other = new_long[1] if new_long else as_long[-1][1], new_short[1] if new_short else as_short[-1][1]
                elif not (new_long and new_short
                          or any(form.endswith("/A") for _, _, form in as_long[1:] + as_short[1:])):
                    other = _in_force(as_long, as_short)
            if one_basis and misplaced(one_basis, b, a):
                if found is not None:
                    found.add((b["accn"], b["end"]))
                one_basis = None
            elif one_basis and ((b["accn"], b["end"]) in moved
                                or hi == 12 and one_basis[0] == b["val"] and moved_already(one_basis, b, a)):
                one_basis = other = None
            # The cumulative fact holds the quarter as it was before its correction, unless a report before the
            # correcting one restated that too: an 8-K recasts the first quarter after the 10-Q recast the half year
            # (Johnson Controls, March 2013: capex 140 less 64, not less 90).
            if "was" in a and b["filed"] < a["filed"] and not any(
                    abs(b["val"] - v) >= _MOVED_WITH * abs(a["val"] - a["was"]["val"])
                    for v in cumulative[(b["start"], b["end"])]):
                a = a["was"]
            if hi == 12:
                rows = [[threes[k] for k in row] for row in _adjoining((a["start"], a["end"]), 3, threes)]
                # Of two rows the one whose quarters, as first reported, are the nine months; then the most corrected.
                three = max(rows, default=[], key=lambda row: (
                    _equal(sum(f.get("was", f)["val"] for f in row), a["val"]), sum("was" in f for f in row)))
                newest = max(three, key=lambda f: (f["filed"], f["accn"]), default=a)
                before, by = a["val"], set()
                # A year older than the correction belongs with the old nine months, unless another report moved it too
                # since the old quarters: Onto Innovation's 10-K of 2019 gives the quarters of 2018 as the other company
                # of its merger had them. Intellicheck's year 2021 moved with its old ones, not with the later one.
                old = [f["was"]["filed"] for f in three if "was" in f]
                by_correction = before - sum(f["val"] for f in three)
                if old and newest["filed"] > a["filed"] and (b["filed"] >= newest["filed"] or by_correction and any(
                        abs(b["val"] - v) >= _MOVED_WITH * abs(by_correction)
                        for v in cumulative[(b["start"], b["end"])]) and max(old) < min(
                            rank[1] for rank, v, _ in states[(b["start"], b["end"])] if _equal(v, b["val"]))):
                    a, one_basis = {**newest, "end": a["end"], "val": sum(f["val"] for f in three)}, None
                    other = None
                    by = set().union(*(f["by"] for f in three if "was" in f))
            aside = None if one_basis else set_aside.get((b["start"], b["end"]))
            later = a if a["filed"] > b["filed"] else b  # filed and accn both come from the later-filed fact
            cand = {"start": (_date.fromisoformat(a["end"]) + timedelta(days=1)).isoformat(),
                    "end": b["end"], "val": one_basis[0] - one_basis[1] if one_basis else b["val"] - a["val"],
                    "filed": later["filed"], "accn": later["accn"], "derived": True, "q": False,
                    "newest": (b["val"] if aside is None else aside[0]) - a["val"],
                    "other": other[0] - other[1] if other else None,
                    "as_of": min(as_long[-1][0], as_short[-1][0]) if one_basis
                    else None if aside is None else min(a["filed"], b["filed"]),
                    "restated": _changed_on(as_long, one_basis[0]) or _changed_on(as_short, one_basis[1])
                    if one_basis else aside and aside[1]}
            if hi == 12:
                cand["repeated_in"] = set.intersection(*(f["repeated_in"] for f in three)) if three else set()
                if by:
                    cand.update(uncorrected=b["val"] - before, by=by)
            cur = picked.get(b["end"])
            if cur is not None and not cur["derived"]:
                continue  # a reported 3M quarter always wins over a derived one
            if cur is None or (cand["filed"], cand["accn"], cand["start"]) > (cur["filed"], cur["accn"], cur["start"]):
                picked[b["end"]] = cand
    # The quarters between two cumulative facts still hold the reported one: where only that adds up to the year, the
    # correction is dropped (Groupon's 10-K of 2012 has 371.5 m of buybacks in March 2011, and 353.8 m a year), unless
    # another year stands on it (BRT Apartments moved its year end in 2018).
    spans = {(f["start"], f["end"]): f for f in picked.values()}
    years = [([spans[k] for k in row], year["val"]) for year in facts if year["months"] == 12
             for row in _adjoining((year["start"], year["end"]), 4, spans)]
    # One of them that stepped back to before a restatement (``_difference``) counts by the newest two figures too.
    fills = lambda row, year, key: abs(sum(f.get(key, f["val"]) for f in row) - year) <= _FOUR_QUARTERS_TOL * abs(year)
    corrected_fills = lambda row, year: fills(row, year, "val") or fills(row, year, "newest")
    stand = {f["end"] for row, year in years if corrected_fills(row, year) for f in row}
    for row, year in years:
        if fills(row, year, "uncorrected") and not corrected_fills(row, year):
            for f in row:
                if "uncorrected" in f and f["end"] not in stand:
                    f.update(f.pop("was", {"val": f["uncorrected"]}))
                    del f["uncorrected"], f["by"]
    for end, f in picked.items():
        y = ytd_at.get(end)
        ytd = {"months": y["months"], "start": y["start"], "val": y["val"]} if y else None
        out[end] = _Fact(f["val"], end, {"filed": f["filed"], "accn": f["accn"], "start": f["start"],
                                         "derived": f["derived"], "ytd": ytd, "v1": f["q"],
                                         "was": f["was"]["val"] if "was" in f else None,
                                         "newest": f.get("newest"), "other": f.get("other"),
                                         "as_of": f.get("as_of"), "restated": f.get("restated"),
                                         "stood": stood.get(end, []),
                                         "was_from": (f["was"]["filed"], f["was"]["accn"]) if "was" in f else None,
                                         "uncorrected": None if f.get("uncorrected") == f["val"] else f.get("uncorrected"),
                                         "by": f.get("by") or set(),
                                         "repeated_in": f.get("repeated_in") or set()})
    return out


def _quarterly_facts(facts: dict, concepts: list[str], unit: str,
                     non_usd: set[str] | None = None) -> dict[str, tuple[float, str]]:
    """Çeyreklik seri: {dönem_sonu_iso: (değer, dönem_sonu_iso)}.

    Additive USD flows (a fact with a ``start``) go through ``_flow_quarters``: the reported 3M quarter,
    or the quarter derived from YTD facts (#158). Instants (no ``start``) and share counts (weighted
    averages, unit ``shares``) keep the old rule: fp Q1..Q4, a reported ~90 day period only.

    ``non_usd`` is the annual path's (#46): the currencies a money concept was tagged in instead of ``unit``.
    """
    from datetime import date as _date
    best: dict[str, tuple[float, str]] = {}
    best_key: tuple[str, int] = ("", 0)

    def _one(concept: str) -> dict[str, tuple[float, str]]:
        tagged = _gaap(facts).get(concept, {}).get("units") or {}
        units = tagged.get(unit, [])
        if non_usd is not None and unit == "USD" and not units:
            non_usd.update(set(tagged) - {unit})      # #46: the same rule as the annual path
        by_end: dict[str, tuple[str, float, str, str]] = {}
        flow, stamped = [], set()
        for f in units:
            if unit == "USD" and f.get("start"):
                flow.append(f)
                continue
            if f.get("fp") not in ("Q1", "Q2", "Q3", "Q4"):
                continue
            end = f.get("end") or ""
            start = f.get("start") or ""
            val = to_float(f.get("val"))
            if not end or val is None:
                continue
            if start:
                try:
                    d = (_date.fromisoformat(end) - _date.fromisoformat(start)).days
                    if d < 60 or d > 150:
                        continue
                except ValueError:
                    pass
            if not f.get("restamped"):
                stamped.add(end)
            filed = f.get("filed") or ""
            cur = by_end.get(end)
            if cur is None or filed > cur[0]:
                by_end[end] = (filed, val, f.get("accn") or "", start)
        out = {e: _Fact(v, e, {"filed": fl, "accn": ac, "start": st or None, "derived": False, "ytd": None,
                               **({} if e in stamped else {"v1": False})})
               for e, (fl, v, ac, st) in by_end.items()}
        out.update(_flow_quarters(flow, facts.get("moved_reports", ()),
                                  never_negative=any(concept in CONCEPTS[f][0] for f in _NON_NEGATIVE_FLOWS)))
        return out

    # The series is picked on the periods the pre-#158 extraction counted (``v1``: a reported fp Q1-Q4
    # quarter), never on derived ones or on those of a 10-Q stamped as a year (``restamped``, #3398), so a filer with
    # two tags keeps the tag it had and v2 only ADDS
    # quarters. A field with no reported quarter at all (a cash flow filed as YTD only) is ranked on
    # everything it has.
    def _core(series, only_reported):
        return [e for e, fact in series.items() if not only_reported or fact.info.get("v1", True)]

    # Capex components are never read on quarters (Gemini review 3): the annual merge takes the largest component per
    # year, and a quarterly pick of another component would mix two quantities in one TTM. Without a total on the
    # quarters the Rule of 40 reads the fiscal year.
    concepts = [c for c in concepts if c not in _ADD_ONLY_LARGEST]
    tagged = {c: s_ for c in concepts if c not in _QUARTERLY_LAST_RESORT and (s_ := _one(c))} or {
        c: s_ for c in concepts if c in _QUARTERLY_LAST_RESORT and (s_ := _one(c))}
    all_series = list(tagged.values())
    for only_reported in (True, False):
        for series in all_series:
            core = _core(series, only_reported)
            if not core:
                continue
            if not best or max(core) > best_key[0] or (max(core) == best_key[0] and len(core) > best_key[1]):
                best, best_key = series, (max(core), len(core))
        if best:
            break
    if len(tagged) > 1 and set(tagged) <= set(CONCEPTS["depreciation"][0]):
        best = _the_years_tag(facts, best, tagged)
    return _backfill_quarters(best, all_series) if best else best


def _the_years_tag(facts: dict, best: dict[str, tuple[float, str]],
                   tagged: dict[str, dict[str, tuple[float, str]]]) -> dict[str, tuple[float, str]]:
    """The quarterly pick of ``depreciation`` (``best``), or the series of the tag its years are read from
    (``_annual_facts``) where that is the wider line and the longer series, its four quarters are the newest year, the
    pick's four fall short of it, and it holds every quarter the pick has since.

    #3337: Entergy files its depreciation as years and years to date under one tag, and a narrower line, also for the
    single quarter, under another. The newest reported quarter is the narrow one's from June to September, so it took
    the whole series and 60 quarters went; after a first quarter, which both report, the long one had it again. Never
    for another field: a year to date adds up to its year by construction, which proves no revenue (#158)."""
    years = {c: found for c in tagged if (found := _annual_facts(facts, [c], "USD"))}
    tag = max(years, key=lambda c: (max(years[c]), len(years[c])), default=None)
    if tag is None or len(tagged[tag]) <= len(best):
        return best
    total, end = years[tag][max(years[tag])]
    start = years[tag][max(years[tag])].info["start"]

    def four(series) -> float | None:
        held = [fact[0] for day, fact in series.items() if start and start < day <= end]
        return sum(held) if len(held) == 4 else None
    own, picks = four(tagged[tag]), four(best)
    if own is None or picks is None or abs(own - total) > _FOUR_QUARTERS_TOL * abs(total) or (
            picks >= total * (1 - _FOUR_QUARTERS_TOL)):
        return best
    since = [day for day in best if day > end]
    return tagged[tag] if all(day in tagged[tag] and tagged[tag][day][0] >= 0 for day in since) else best


def _backfill_quarters(primary: dict[str, tuple[float, str]],
                       all_series: list[dict[str, tuple[float, str]]]) -> dict[str, tuple[float, str]]:
    """Extend the quarterly pick (``primary``) with quarters the filer reported under another tag of the field.

    Unknown-rules plan F (avo, 11 Dec 2026): CRMD tagged revenue ``Revenues`` to FY2025 and
    ``...ExcludingAssessedTax`` from its 2026 10-Qs (which restate 2025), so the pick held no 2024 quarter and no
    Q4 2025, the TTM point found no YTD two years back (``ytd_incomplete_prior2``) and the card fell back to the
    fiscal year. ``_backfill_history``'s rule (#246), on quarters: the pick keeps every quarter it holds, value and
    provenance; a quarter it lacks is added only (a) inside a hole of the pick's span, when a whole run of
    other-tag quarters, each ``_QUARTER_DAYS`` after the one before, closes it, or (b) in a contiguous run below
    the pick's earliest quarter. Nothing is added above the newest quarter and a gap is never bridged. Of several
    tags, the first in concept-list order whose end fits wins. A filled quarter keeps its own tag's ``ytd``.

    Unlike the annual rule, a tag fills only when it is the same quantity as the pick: it shares at least one quarter
    with it and agrees there within ``_SAME_QUARTER_TOL`` (a 10-Q restates the year-ago quarter under the new tag, so
    a real switch overlaps). Four quarters are summed into a TTM, and a tag that steps 8x at the switch (measured on
    the raw store, 11 Dec 2026: 40 of 505 unguarded fills) would make that sum meaningless.
    """
    def usable(fact) -> bool:
        # A negative YTD difference may be dropped later as suspect (``_field_series``): it does not fill a quarter,
        # so a fill never leans on one that will not be there.
        return not (fact[0] < 0 and getattr(fact, "info", {}).get("derived"))

    def witness(fact) -> bool:
        # Nor does it count as agreement, also where the quarter stepped back from it: XPO's December 2021 is 3,361 m
        # under the old tag, by the newest two -2,243 m, and 1,772 m under the new one.
        return not (_newest(fact) < 0 and getattr(fact, "info", {}).get("derived"))

    def same_quantity(series) -> bool:
        shared = [e for e in series if e in primary and witness(series[e]) and witness(primary[e])]
        return (any(primary[e][0] != 0 for e in shared)          # two zeros prove nothing
                and all(any(abs(a - b) <= _SAME_QUARTER_TOL * abs(b)
                            for a in _known(series[e]) for b in _known(primary[e])) for e in shared))

    others = [{e: f for e, f in s_.items() if usable(f)} for s_ in all_series if s_ is not primary and same_quantity(s_)]

    def fits(older: str, newer: str) -> bool:
        days = _span_days(older, newer)
        return days is not None and _QUARTER_DAYS[0] <= days <= _QUARTER_DAYS[1]

    def step(end: str, later: bool):
        for series in others:
            for e in sorted(series, reverse=not later):
                if e not in primary and (fits(end, e) if later else fits(e, end)):
                    return e, series[e]
        return None

    merged = dict(primary)
    ends = sorted(primary)
    for lower, upper in zip(ends, ends[1:]):          # holes inside the pick's span: all or nothing
        if fits(lower, upper):
            continue
        run, prev = {}, lower
        while (hit := step(prev, True)) is not None and hit[0] < upper:
            run[hit[0]], prev = hit[1], hit[0]
            if fits(prev, upper):
                merged.update(run)
                break
    if ends:                                          # a contiguous run below the earliest quarter
        prev = ends[0]
        while (hit := step(prev, False)) is not None:
            merged[hit[0]], prev = hit[1], hit[0]
    return merged


def _series_by_priority(facts_fn, facts: dict, concepts: list[str], unit: str,
                        non_usd: set[str] | None = None) -> dict[str, tuple[float, str]]:
    """Per period, the (value, period end) of the first concept in ``concepts`` that has one.

    ``facts_fn`` is ``_annual_facts`` or ``_quarterly_facts``. Unlike those, a
    higher-priority concept is never displaced by a lower-priority one that has a
    longer or newer series: each period is settled on its own.
    """
    out: dict[str, tuple[float, str]] = {}
    for concept in concepts:
        for period, val_end in facts_fn(facts, [concept], unit, non_usd).items():
            out.setdefault(period, val_end)
    return out


_MINORITY_PART = "NetIncomeLossAttributableToNoncontrollingInterest"
# Other tags filers put the minority owners' part under (#3035), each tuple summed. They repeat each other, miss a piece
# or carry the wrong sign at times, so the line the EPS stands on, with the preferred dividends added back, says which
# to take. Measured 27 Dec 2026 on 1,463 filers, in periods that also file ``NetIncomeLoss``: the choice meets it in 92
# of 100 periods where that line agrees with one, the first tuple in 68 of 100 elsewhere, the group's profit in 32.
_KINDS = ("Redeemable", "Nonredeemable")
_OWNERS = ("OperatingPartnerships", "JointVenturePartners", "LimitedPartnerships", "PreferredUnitHolders")
_MINORITY_SETS = (
    tuple(f"NetIncomeLossAttributableTo{kind}NoncontrollingInterest" for kind in _KINDS),
    ("IncomeLossAttributableToNoncontrollingInterest",),
    tuple(f"NoncontrollingInterestInNetIncomeLoss{owner}{kind}"
          for owner in (*_OWNERS, "OtherNoncontrollingInterests") for kind in _KINDS),
    tuple(f"MinorityInterestInNetIncomeLoss{owner}" for owner in (*_OWNERS, "OtherMinorityInterests")),
    ("IncomeLossFromContinuingOperationsAttributableToNoncontrollingEntity",))
_EPS_LINES = tuple(f"NetIncomeLossAvailableToCommonStockholders{kind}" for kind in ("Basic", "Diluted"))
_PREFERRED = ("PreferredStockDividendsIncomeStatementImpact", "PreferredStockDividendsAndOtherAdjustments",
              "DividendsPreferredStock")
LESS_MINORITY, GROUP_ALONE = "group less minority", "group"      # ``net_income_from`` of a record
# #3001: when EPS times the share count is evidence. An EPS under five cents is mostly its own rounding.
_PROVING_EPS, _PER_SHARE_TOL, _HALF_CENT, _EQUAL_TOL, _YEAR_TOL = 0.05, 0.03, 0.005, 0.001, 0.005
# #3001: Vivid Seats (SEAT) files its shareholders' line under the minority owners' tag in every report since its 10-K of
# 2022: {CIK: the day after which a period ends that is read so}. One filer in 2,297 does it, so it is named, not inferred.
_SWAPPED_SINCE = {"1856031": "2022-10-01"}
# #3000: the units a filer writes its share count in by mistake (``rcdata/build/fundamentals/facts._share_units``).
SHARE_SCALES = (1e3, 1e6, 1e-3, 1e-6)


def _less(whole: _Fact, part: _Fact) -> _Fact:
    """``whole`` less ``part``, two facts of one span, with the filing of the later one. ``derived`` only when one of
    the two is a year-to-date difference, so the difference of two reported figures is a reported quarter."""
    w, m = whole.info, part.info
    later = m if (m["filed"], m["accn"]) > (w["filed"], w["accn"]) else w
    a, b = w.get("ytd"), m.get("ytd")
    ytd = ({**a, "val": a["val"] - b["val"]}
           if a and b and (a["months"], a["start"]) == (b["months"], b["start"]) else None)
    was = (_as_filed(whole)[-1] - _as_filed(part)[-1]
           if w.get("was") is not None or m.get("was") is not None else None)
    return _Fact(whole[0] - part[0], whole[1], {**w, "filed": later["filed"], "accn": later["accn"], "ytd": ytd, "was": was,
                                                "newest": _newest(whole) - _newest(part), "other": None,
                                                "derived": bool(w.get("derived") or m.get("derived"))})


def _same_span(a: _Fact, b: _Fact) -> bool:
    return (a.info.get("start"), a[1]) == (b.info.get("start"), b[1])


def _apart(a: float, b: float) -> bool:
    return abs(a - b) > _NO_MINORITY_TOL * max(abs(a), abs(b))


def _pick(choices: list[_Fact], lines: list[float]) -> _Fact | None:
    """The one of ``choices`` closest to one of ``lines``, the first of equals; None when none is within the tolerance.
    A corrected choice may meet the line with the value its 10-Q reported beside that line (#3140)."""
    off = {}
    for i, choice in enumerate(choices):
        near = [abs(v - line) for v in _as_filed(choice) for line in lines if not _apart(v, line)]
        if near:
            off[i] = min(near)
    return choices[min(off, key=off.get)] if off else None


def _per_share_profit(facts_fn, facts: dict):
    """A function ``(period, fact) -> (value, rounding) | None``: what the filer's EPS times its share count says the
    profit of that period is. The basic figures where they are filed: a diluted count can hold the minority owners' units
    beside their profit (Equity LifeStyle). None without an EPS of ``_PROVING_EPS`` or more."""
    sides = [(facts_fn(facts, [f"WeightedAverageNumberOf{shares}"], "shares"),
              facts_fn(facts, [f"EarningsPerShare{eps}", "EarningsPerShareBasicAndDiluted"], "USD/shares"))
             for shares, eps in (("SharesOutstandingBasic", "Basic"), ("DilutedSharesOutstanding", "Diluted"))]

    def said(period: str, fact: _Fact) -> tuple[float, float] | None:
        for shares, eps in sides:
            count, per = shares.get(period), eps.get(period)
            if count and per and count[1] == per[1] == fact[1] and count[0] > 0 and abs(per[0]) >= _PROVING_EPS:
                return per[0] * count[0], max(_PER_SHARE_TOL * abs(per[0]), _HALF_CENT) * count[0]
        return None
    return said


def _agrees(said: tuple[float, float], *values: float) -> list[bool]:
    """Which of ``values`` the EPS gives. The count may be filed in thousands or millions (#3000), but only where it gives
    none of them as it stands: Day One's year 2022 is filed as -142,181 m and as -142 m, and its EPS says the second."""
    for scales in ((1,), SHARE_SCALES):
        given = [any(abs(said[0] * scale - value) <= said[1] * scale for scale in scales) for value in values]
        if any(given):
            break
    return given


def _equal(a: float, b: float) -> bool:
    return abs(a - b) <= _EQUAL_TOL * max(abs(a), abs(b))


def _parts_of(series: list[dict], period: str, whole: _Fact) -> list[_Fact]:
    return [f for one in series if (f := one.get(period)) and _same_span(f, whole)]


def _less_all(series: list[dict], period: str, whole: _Fact) -> _Fact | None:
    """``whole`` less every fact ``series`` holds of its span; None when they hold none."""
    return functools.reduce(_less, found, whole) if (found := _parts_of(series, period, whole)) else None


def _swapped(facts_fn, facts: dict, own: dict[str, _Fact], whole: dict[str, _Fact], since: str) -> dict[str, _Fact]:
    """The minority owners' plain tag of the periods after ``since`` in which a filer of ``_SWAPPED_SINCE`` puts its
    shareholders' line there. A period whose own line is ``ProfitLoss`` less that tag is a normal one again."""
    return {p: fact for p, fact in facts_fn(facts, [_MINORITY_PART], "USD").items() if fact[1] > since
            and not (p in own and p in whole and _apart(whole[p][0], fact[0])
                     and _equal(own[p][0], whole[p][0] - fact[0]))}


def _contradicted(facts_fn, facts: dict):
    """``(proven, unsaid, source)`` of the periods whose filed ``NetIncomeLoss`` is not the line the EPS stands on: the
    shareholders' part where EPS times shares gives it and not the filed line, the same where there is no EPS or it
    gives both, and where each comes from."""
    own, whole, *lines = (facts_fn(facts, [tag], "USD") for tag in ("NetIncomeLoss", "ProfitLoss", *_EPS_LINES))
    line_of = {p: next(iter(_parts_of(lines, p, fact)), None) for p, fact in own.items()}
    proven, unsaid, source = {}, {}, {}
    # A fourth quarter nobody files is the year's matter: ``_put_right``.
    candidates = {p for p, line in line_of.items() if line and line[0] and _apart(own[p][0], line[0])
                  and p in whole and _same_span(own[p], whole[p]) and not _is_year_less_nine_months(own[p])}
    if candidates:
        said = _per_share_profit(facts_fn, facts)
        parts = [[facts_fn(facts, [tag], "USD") for tag in tags] for tags in ((_MINORITY_PART,), *_MINORITY_SETS)]
        dividends = [facts_fn(facts, [tag], "USD") for tag in _gaap(facts) if "Dividend" in tag]
        before_tax, tax = (facts_fn(facts, CONCEPTS[f][0], "USD") for f in ("pretax_income", "income_tax_expense"))
    for period in candidates:
        fact, group, line = own[period], whole[period], line_of[period]
        if (was := fact.info.get("was")) is not None and _equal(was, line[0]):
            continue      # corrected since (#3140): the EPS line, the EPS and the group's profit are the old report's
        rests = [r for one in parts if (r := _less_all(one, period, group))]
        found = next((c for c in (*rests, group) if _equal(c[0], line[0])), None)
        if found is None or any(_equal(fact[0], r[0]) for r in rests) or any(
                _equal(abs(fact[0] - line[0]), abs(d[0])) for d in _parts_of(dividends, period, group)):
            continue
        if (facts_fn is _quarterly_facts and fact.info["filed"] > line.info["filed"]
                and (_span_days(fact[1], fact.info["filed"]) or 0) < 365 and any(
                    (f.get("start"), f.get("end")) == (fact.info["start"], fact[1])
                    and _equal(to_float(f.get("val")) or 0, line[0]) for f in _gaap(facts)["NetIncomeLoss"]["units"]["USD"])):
            continue      # restated by a later 10-Q of the year; a later 10-K or 10-K/A repeats an old year wrongly
        taxed = sum(t[0] for t in _parts_of([tax], period, group))      # a filer without tax files none (PTC, 2013)
        profit = [p[0] - taxed for p in _parts_of([before_tax], period, group)]
        if profit and not _equal(group[0], profit[0]) and any(
                _equal(fact[0] + part, profit[0]) for part in (0, *(group[0] - r[0] for r in rests))):
            continue      # ``ProfitLoss`` holds more than the profit
        says = said(period, fact)
        filed, other = _agrees(says, fact[0], found[0]) if says else (False, False)
        if other and not filed:
            proven[period] = found
        elif not says or filed and other:
            unsaid[period] = found
        source[period] = GROUP_ALONE if found is group else LESS_MINORITY
    return proven, unsaid, source


def _is_year_less_nine_months(fact: _Fact) -> bool:
    return bool(fact.info.get("derived")) and (fact.info.get("ytd") or {}).get("months") == 12


def _put_right(facts: dict) -> tuple[dict, dict]:
    """The years and the quarters whose filed ``NetIncomeLoss`` is not the shareholders' part (#3001), each as ``({period:
    that part}, {period: where it comes from}, the periods in which the minority owners' plain tag holds it)``.

    A filed line gives way only when the filer's own figures say so together: the line its EPS stands on is
    ``ProfitLoss``, or that less a minority part, to the rounding, and EPS times the share count gives it too and not the
    filed line (Fusemachines, June 2025: filed -0.20 m, the other three -3.79 m). A period without a usable EPS follows
    once another one, year or quarter, is proven; one whose EPS gives the filed line, or neither, stands (Herc Holdings,
    June 2015). So does a filed line that is ``ProfitLoss`` less a minority part (DMC Global's EPS counts a redemption
    value too), one that a dividend of the period separates from the EPS line (Evolent Health), one that is the profit
    before tax less the tax where ``ProfitLoss`` is not (FF EAI's holds a deemed dividend, 2025), and a quarter that was
    the EPS line's figure until the next 10-Q restated it (Avalanche Treasury, March 2026).
    A fourth quarter nobody files is the year less its three quarters, and a fiscal year that does not fit its quarters
    afterwards, or has more than four, keeps everything it filed (WEX 2016)."""
    passes = (_annual_facts, _quarterly_facts)
    found = [_contradicted(fn, facts) for fn in passes]
    (years, of_year), (quarters, of_quarter) = [
        ({**proven, **(unsaid if any(f[0] for f in found) else {})}, source) for proven, unsaid, source in found]
    since = _SWAPPED_SINCE.get(str(facts.get("cik") or "").lstrip("0"))
    if not (years or quarters or since):
        return ({}, {}, set()), ({}, {}, set())
    (own_years, whole_years), (own, whole) = [[fn(facts, [tag], "USD") for tag in ("NetIncomeLoss", "ProfitLoss")]
                                              for fn in passes]
    swapped = [_swapped(fn, facts, *filed, since) if since else {}
               for fn, filed in zip(passes, ((own_years, whole_years), (own, whole)))]
    years.update(swapped[0])
    quarters.update({p: f for p, f in swapped[1].items() if not _is_year_less_nine_months(f)})
    lines, *parts = [[_quarterly_facts(facts, [tag], "USD") for tag in tags]
                     for tags in (_EPS_LINES, (_MINORITY_PART,), *_MINORITY_SETS)]
    for key, year in {**own_years, **years}.items():
        start, known = year.info.get("start") or year[1], {**own, **quarters}
        inside = sorted(p for p in known.keys() | whole.keys() if start < p <= year[1])
        if not (key in years or quarters.keys() & set(inside)) or len(inside) < 4 or not known.keys() >= set(inside[:3]):
            continue      # a missing quarter: nothing to hold the year against
        *three, last = inside
        rest, fact = year[0] - sum(known[p][0] for p in three), known.get(last) or whole[last]
        if key in swapped[0]:
            adds_up = True
        elif len(three) > 3 or last != year[1]:
            adds_up = False
        elif fact.info.get("derived"):
            group = whole.get(last)
            shown = [f[0] for f in _parts_of(lines, last, fact)] + ([group[0], *(
                r[0] for one in parts if (r := _less_all(one, last, group)))] if group else [])
            adds_up = any(abs(rest - v) <= _YEAR_TOL * max(abs(year[0]), abs(v)) for v in shown)
        else:
            adds_up = abs(rest - fact[0]) <= _YEAR_TOL * max(abs(year[0]), abs(fact[0]))
        if not adds_up:
            years.pop(key, None)
            for p in inside:
                quarters.pop(p, None)
        elif fact.info.get("derived"):
            newest = max((f.info for f in (year, *(known[p] for p in three))), key=lambda i: (i["filed"], i["accn"]))
            quarters[last] = _Fact(rest, last, {**fact.info, "filed": newest["filed"], "accn": newest["accn"],
                                                "ytd": None, "was": None, "newest": None})
    return (years, of_year, set(swapped[0])), (quarters, of_quarter, set(swapped[1]))


def _net_income(facts_fn, facts: dict, non_usd: set[str] | None = None) -> tuple[dict[str, _Fact], dict[str, str]]:
    """``(net income by period, where it comes from when not from its own tag)``: the shareholders' own part (#2894).

    Per period: ``NetIncomeLoss``; else ``ProfitLoss`` less the minority owners' part of the same span, under its plain
    tag or else, or where that says 0, under the one of ``_MINORITY_SETS`` that the line the EPS stands on proves, or
    under the first of them where ``ProfitLoss`` alone would stand and the filer's own figures do not speak against it
    (#3035); else ``ProfitLoss`` alone, but only where it cannot put two quantities in one series: that line shows the
    same figure, the filer never shows the two more than ``_NO_MINORITY_TOL`` apart, or not in the nearest period
    before and the nearest after that show both, or the period is newer than every value of the first two steps. Any
    other period stays empty, so the quarters before a listing do. The second mapping says ``LESS_MINORITY`` for the
    second step and ``GROUP_ALONE`` for the third.
    A tag that repeats the whole profit is no part, and a period that only values of the second step or of that line open
    to the group's profit stays empty where the line is more than ``_DENIED_TOL`` away from it.
    A group's period that ends within ``_TWIN_DAYS`` of an own one is left out, unless revenue or assets stand on it.
    A year before the first that shows both is judged by that first one (Akanda had no minority owners until 2025). A
    quarter is not: the last ones before a listing in mid-year show both equal, and its year does not (Westlake Chemical
    Partners 2014).
    A gap of years ago does not count (#2981): it emptied Parker-Hannifin's quarters of 2025, which tag no minority part
    because there was none. The year to date beside such a quarter is the group's too.
    Measured 25 Dec 2026 on the SEC facts of 1,356 filers: the longest-series pick gave 313 of them the
    group's figure in the newest year or quarter (Interactive Brokers 2025: 4,357 m, its shareholders' part 984 m)."""
    from datetime import date as _date
    own, whole = (facts_fn(facts, [concept], "USD", non_usd) for concept in CONCEPTS["net_income"][0])
    # The group's profit on a second period end beside the shareholders' own is no other period when neither revenue nor
    # assets stand on it: mistyped (Smith-Midland's 23 June 2025, #3091) or a calendar month end (Fossil).
    taken = [_date.fromisoformat(fact[1]) for fact in own.values()]
    held = {fact[1] for field in ("revenue", "total_assets")
            for fact in facts_fn(facts, CONCEPTS[field][0], "USD").values()}
    whole = {p: fact for p, fact in whole.items() if p in own or fact[1] in held
             or all(abs((_date.fromisoformat(fact[1]) - day).days) > _TWIN_DAYS for day in taken)}
    plain, *others = ([facts_fn(facts, [tag], "USD") for tag in tags] for tags in ((_MINORITY_PART,), *_MINORITY_SETS))
    eps_lines, preferred = ([facts_fn(facts, [tag], "USD") for tag in tags] for tags in (_EPS_LINES, _PREFERRED))
    right, source, swapped = _put_right(facts)[facts_fn is _quarterly_facts]
    plain = [{p: f for p, f in one.items() if p not in swapped} for one in plain]
    source = {p: source.get(p, LESS_MINORITY) for p in right}
    # ``derived`` where it is not the line its filing shows: that report still files the other figure as ``NetIncomeLoss``.
    out = {**own, **{p: f if source[p] == GROUP_ALONE else _Fact(*f, {**f.info, "derived": True}) for p, f in right.items()}}

    def of(series: list[dict], period: str) -> list[_Fact]:
        return [f for one in series if (f := one.get(period)) and _same_span(f, whole[period])]

    def no_part(series: list[dict]) -> bool:
        """Whether ``series`` is not what stands between the two profits: where the filer shows both, they are equal
        beside it more often than they are its amount apart (ManpowerGroup, March 2018: both 97.0 m, the tag 1.2 m)."""
        votes = 0
        for period in own.keys() & whole.keys():
            if (parts := of(series, period)) and _same_span(own[period], whole[period]):
                mine, group = own[period][0], whole[period][0]
                less = functools.reduce(_less, parts, whole[period])[0]
                votes += (mine == group != less) - (abs(mine - less) < abs(mine - group))
        return votes > 1      # one alone can be a mistagged quarter (Flutter, March 2024)

    def all_of_it(series: list[dict]) -> bool:
        """Whether ``series`` repeats the profit itself, with either sign, in more than one period: Calumet files its own
        under the last tag, half of the time turned round, and had no minority owners."""
        return sum(_equal(abs(sum(f[0] for f in parts)), abs(fact[0]))
                   for period, fact in whole.items() if fact[0] and (parts := of(series, period))) > 1

    def one_quantity(known: dict[str, _Fact], before_the_first=False):
        """Whether the group's profit of a period cannot bring a second quantity into the series of ``known``."""
        newest = max((p for p in known if source.get(p) != GROUP_ALONE), default="")
        apart = {p: all(_apart(a, b) for a in _known(known[p]) for b in _known(fact))
                 for p, fact in whole.items() if p in known and known[p][1] == fact[1]}
        shown = sorted(apart)

        def says(period: str) -> bool:
            at = bisect.bisect(shown, period)
            between = (at < len(shown) and not apart[shown[at]]
                       and (not apart[shown[at - 1]] if at else before_the_first))
            return between or period > newest or not any(apart.values())
        return says

    none_said = set()      # a plain part of nothing gives way to one the line proves: Estee Lauder's 10-K of 2024 files both
    for period, fact in whole.items():
        if period not in out and fact.info.get("start") and (part := of(plain, period)):
            out[period], source[period] = _less(fact, *part), LESS_MINORITY
            if not part[0][0]:
                none_said.add(period)
    fills = one_quantity(dict(out))
    unproven, proven, denied = {}, set(), set()
    for period, fact in whole.items():
        if (period in out and period not in none_said) or not fact.info.get("start"):
            continue
        lines = [f[0] for f in of(eps_lines, period) if f[0]][:1]
        # The first tag only: Edison declared two quarters' dividends in September 2023, and 155 + 53 m came near its 212 m.
        lines += [lines[0] + abs(f[0]) for f in of(preferred, period)[:1] if lines]
        less = {i: functools.reduce(_less, parts, fact) for i, one in enumerate(others) if (parts := of(one, period))}
        if lines and abs(fact[0] - lines[0]) > _DENIED_TOL * max(abs(fact[0]), abs(lines[0])):
            denied.add(period)
        found = _pick([*less.values(), fact], lines)
        if period in none_said and (found is None or found is fact):
            continue
        if found:
            out[period], source[period] = found, GROUP_ALONE if found is fact else LESS_MINORITY
            proven |= {i for i, f in less.items() if f is found}
        elif less:
            unproven[period] = less
    # A part no line proves opens no period the group's figure may not fill, and is never the whole profit.
    unlike = {i for i, one in enumerate(others) if i not in proven and (no_part(one) or all_of_it(one))}
    likely = {period: found for period, less in unproven.items()
              if (found := next((f for i, f in less.items() if i not in unlike), None))
              and _apart(whole[period][0], whole[period][0] - found[0])}
    for period, found in likely.items():
        if fills(period):
            out[period], source[period] = found, LESS_MINORITY
    # What was found above can let the group's figure into more periods, but not where the line shows another one: Bausch
    # Health's 10-Qs of 2012 file 183.0 m as the profit of September 2011, and the line is 40.9 m.
    opens = one_quantity(dict(out), before_the_first=facts_fn is not _quarterly_facts)
    for period, fact in whole.items():
        if period not in out and opens(period) and (fills(period) or period not in denied):
            out[period], source[period] = (likely[period], LESS_MINORITY) if period in likely else (fact, GROUP_ALONE)
    return out, source


def _short_term_investments(facts_fn, facts: dict, cash_ends: dict[str, str],
                            non_usd: set[str] | None = None):
    """Per period: short-term investments paired with that period's ``cash`` (#187).

    Returns ``(values, basis, suspect)`` keyed by period. Only periods that have a ``cash`` fact
    get a value (no cash, no end date to pair with), and every counted fact must end on the
    cash end: a total on another date is dropped, a part on another date is left out. A
    negative fact is a sign error: the period gets no value and is flagged, never ``abs()``.
    """
    totals = _series_by_priority(facts_fn, facts, _STI_TOTAL_TAGS, "USD", non_usd)
    afs = _series_by_priority(facts_fn, facts, _STI_AFS_TAGS, "USD", non_usd)
    htm = _series_by_priority(facts_fn, facts, _STI_HTM_TAGS, "USD", non_usd)
    values: dict[str, float] = {}
    basis: dict[str, str] = {}
    suspect: set[str] = set()
    for period, cash_end in cash_ends.items():
        if period in totals:
            candidates, how = [totals[period]], "total"
        else:
            candidates, how = [part[period] for part in (afs, htm) if period in part], "parts"
        counted = [val for val, end in candidates if end == cash_end]
        if not counted:
            continue
        if any(val < 0 for val in counted):
            suspect.add(period)
            continue
        values[period] = sum(counted)
        basis[period] = how
    return values, basis, suspect


def _fill_cash(facts_fn, facts: dict, series: dict, ends: dict, infos: dict) -> set[str]:
    """Fill ``cash`` from ``_CASH_ADD_ONLY``, in that order, where the mapped tags hold no value (#2063 T13).

    Period by period, never as a new series: cash is a balance, so no reader sums it over quarters, and a value a
    mapped tag gave stays. A fact counts only when a field that makes a record (not ``_NEVER_A_RECORD``) ends the
    period on the same day: filers tag ``Cash`` on the day of an offering or a loan too, and such a fact must neither
    open a period nor stand for its end. Returns the filled periods.
    """
    filled: set[str] = set()
    statement = [e for f, e in ends.items() if f != "cash" and f not in _NEVER_A_RECORD]
    for concept in _CASH_ADD_ONLY:
        for period, fact in facts_fn(facts, [concept], "USD").items():
            value, end = fact
            if period in series["cash"] or not any(e.get(period) == end for e in statement):
                continue
            series["cash"][period], ends["cash"][period] = value, end
            filled.add(period)
            if info := getattr(fact, "info", None):
                infos["cash"][period] = info
    return filled


def _fill_revenue(facts_fn, facts: dict, series: dict, ends: dict, infos: dict) -> set[str]:
    """Fill ``revenue`` from ``_REGULATED_REVENUE`` for a period in which no revenue tag and no
    ``_UNREGULATED_REVENUE`` stands (#3133). As in ``_fill_cash``, another field must end the period on the same day.
    Returns the filled periods.

    Only for a filer that shows the tag to be its whole revenue: some year or quarter has both it and a revenue tag, and
    they agree in every one. EQT's 2008 to 2012 have the tag alone, and there it is the gas utility, one part of it."""
    if _REGULATED_REVENUE not in _gaap(facts):
        return set()

    pairs = []
    for fn in (_annual_facts, _quarterly_facts):
        other = _series_by_priority(fn, facts, CONCEPTS["revenue"][0], "USD")
        pairs += [(fact[0], other[p][0]) for p, fact in fn(facts, [_REGULATED_REVENUE], "USD").items() if p in other]
    if not pairs or any(abs(a - b) > _SAME_QUARTER_TOL * abs(b) for a, b in pairs):
        return set()
    taken = _series_by_priority(facts_fn, facts, [*CONCEPTS["revenue"][0], _UNREGULATED_REVENUE], "USD")
    statement = [e for f, e in ends.items() if f not in _NEVER_A_RECORD]
    filled: set[str] = set()
    for period, fact in facts_fn(facts, [_REGULATED_REVENUE], "USD").items():
        value, end = fact
        if period in taken or value < 0 or not any(e.get(period) == end for e in statement):
            continue
        series["revenue"][period], ends["revenue"][period], infos["revenue"][period] = value, end, fact.info
        filled.add(period)
    return filled


def _field_series(facts_fn, facts: dict, non_usd: set[str] | None = None):
    """Per field, ``{period: value}`` and ``{period: end date of the fact the value came from}``.

    A third mapping carries the per-period flags of the derived fields
    (``short_term_investments_basis`` / ``_suspect``), a fourth the per-period provenance (``_Fact.info``)
    of the fact each field's value came from. ``short_term_investments`` has none: it joins several facts.
    ``non_usd`` collects the other currencies the money concepts were tagged in (#46).
    """
    series: dict[str, dict[str, float]] = {}
    ends: dict[str, dict[str, str]] = {}
    infos: dict[str, dict[str, dict]] = {}
    negative: dict[str, set[str]] = {}
    for field, (concepts, unit) in CONCEPTS.items():
        if field == "short_term_investments":
            continue  # needs the cash ends: resolved below
        concepts = [c for c in concepts if c not in _CASH_ADD_ONLY]      # ``_fill_cash`` below
        if field == "net_income":
            picked, income_from = _net_income(facts_fn, facts, non_usd)
        elif field in _PRIORITY_FIELDS:
            picked = _series_by_priority(facts_fn, facts, concepts, unit, non_usd)
        else:
            picked = facts_fn(facts, concepts, unit, non_usd)
        if field in _NON_NEGATIVE_FLOWS:
            bad = {p for p, fact in picked.items() if fact[0] < 0 and getattr(fact, "info", {}).get("derived")}
            if bad:
                negative[field] = bad
                picked = {p: fact for p, fact in picked.items() if p not in bad}
        series[field] = {p: v for p, (v, _end) in picked.items()}
        ends[field] = {p: e for p, (_v, e) in picked.items()}
        infos[field] = {p: info for p, fact in picked.items() if (info := getattr(fact, "info", None))}
    cash_filled = _fill_cash(facts_fn, facts, series, ends, infos)
    revenue_filled = _fill_revenue(facts_fn, facts, series, ends, infos)
    sti, basis, suspect = _short_term_investments(facts_fn, facts, ends["cash"], non_usd)
    series["short_term_investments"] = sti
    ends["short_term_investments"] = {p: ends["cash"][p] for p in sti}
    flags = {"short_term_investments_basis": basis, "short_term_investments_suspect": suspect,
             "negative_derived": negative, "cash_add_only": cash_filled, "revenue_regulated": revenue_filled,
             "net_income_from": income_from}
    return series, ends, flags, infos


def _add_up(facts: dict, series: dict, ends: dict, infos: dict, negative: dict[str, set[str]]) -> None:
    """Bring a quarter's revenue, cost and gross profit onto one basis: each line is stepped back on its own evidence
    (``_difference``), and where one did and another not the three no longer add up (97 quarters at 82 of 5,832
    companies, 30 Dec 2026).

    The fewest lines are changed that make them add up. One goes back to the newest two figures where only it had left
    them (Table Trac, December 2019), or a line that stayed follows the two that stepped back (ScanSource, June 2018:
    its nine months' cost is new under that tag; Barnes & Noble Education, April 2021: its cost was restated by 0.4 %).
    Where nothing adds up and a report of the last day on which both of a line's figures were stated, or a later one,
    gives another of the three for the quarter by itself, the line gives way to the figure of another tag that does fit
    (Kratos' cost of December 2017) or is left out: Mondelez' cost of the last quarter of 2011 with the grocery business
    beside its revenue without. Where the filer's three lines add up in none of the quarters that have one figure
    each, nothing is done unless cost and gross profit are more than the revenue: the cost of TransMontaigne leaves out
    its operating costs."""
    three = ("revenue", "cost_of_revenue", "gross_profit")

    def off(values) -> float:
        revenue, cost, gross = values
        return abs(revenue - cost - gross) - _ADDS_UP_TOL * revenue if min(revenue, cost) >= 0 else float("inf")

    apart, plain = {}, []
    for period in set.intersection(*({*series[field]} for field in three)):
        if len({ends[field].get(period) for field in three}) > 1:
            continue
        info = [infos[field].get(period) or {} for field in three]
        choices = [[series[field][period], *(v for v in (i.get("other"), i.get("newest")) if v is not None)]
                   for field, i in zip(three, info)]
        fits = off([options[0] for options in choices]) <= 0
        if all(len({*options}) == 1 for options in choices):
            plain.append(fits)
        elif not fits:
            apart[period] = info, choices
    for period, (info, choices) in apart.items():
        now = [options[0] for options in choices]
        if plain and not any(plain) and now[1] + now[2] < now[0]:
            continue
        fitting = [values for values in itertools.product(*choices) if off(values) <= 0]
        if fitting:
            best = min(fitting, key=lambda values: (sum(a != b for a, b in zip(values, now)), off(values)))
            for field, value in zip(three, best):
                series[field][period] = value
            continue
        for at, (field, i) in enumerate(zip(three, info)):
            if i.get("as_of") and any(o.get("derived") is False and o["filed"] >= i["as_of"] for o in info):
                end = ends[field][period]
                fact = next((fact for concept in CONCEPTS[field][0]
                             if (fact := _quarterly_facts(facts, [concept], "USD").get(period))
                             and fact[1] == end and off((*now[:at], fact[0], *now[at + 1:])) <= 0), None)
                if fact:
                    series[field][period], infos[field][period] = fact[0], fact.info
                    break
                if i["newest"] < 0 and field in _NON_NEGATIVE_FLOWS:
                    negative.setdefault(field, set()).add(period)
                for known in (series, ends, infos):
                    del known[field][period]


def _put_field_values(rec: dict, period: str, series: dict[str, dict[str, float]]) -> None:
    """Set every field's value for one period; a field in ``_OMIT_WHEN_ABSENT`` gets no key at all."""
    for field in CONCEPTS:
        value = series[field].get(period)
        if value is None and field in _OMIT_WHEN_ABSENT:
            continue
        rec[field] = value


def _record_periods(series: dict[str, dict[str, float]]) -> list[str]:
    """The periods that get a record. A field in ``_NEVER_A_RECORD`` alone never adds one: the
    readers take the last record as the latest period, and e.g. a cost with no other figure is
    no period."""
    return sorted({p for field, s in series.items() if field not in _NEVER_A_RECORD for p in s})


def _apply_flags(rec: dict, period: str, flags: dict) -> None:
    """Set the per-period flags of the derived fields (only when they apply)."""
    if period in flags["short_term_investments_basis"]:
        rec["short_term_investments_basis"] = flags["short_term_investments_basis"][period]
    if period in flags["short_term_investments_suspect"]:
        rec["short_term_investments_suspect"] = True
    if period in flags["cash_add_only"]:
        rec["cash_add_only"] = True      # its provenance is looked up under ``_CASH_ADD_ONLY`` (``facts._rows_of``)
    if period in flags["revenue_regulated"]:
        rec["revenue_regulated"] = True      # likewise, under ``_REGULATED_REVENUE``
    if period in flags["net_income_from"]:
        rec["net_income_from"] = flags["net_income_from"][period]      # its first report is looked up by it (``facts._rows_of``)
    for field, periods in flags["negative_derived"].items():
        if period in periods:
            rec[f"{field}_suspect"] = True


def _period_ends(rec: dict, period: str, ends: dict[str, dict[str, str]]) -> dict[str, str]:
    """``{field: end date of the fact that supplied it}`` for the fields of one annual record.

    An annual record is keyed by the calendar year of the period end, so a 52/53-week filer's
    two fiscal years ending in one calendar year share a record. A later adoption slice that
    pairs figures from one record can then check they ended on the same date. Only fields
    that hold a value are listed. A derived ``gross_profit`` ends with the revenue it came from.

    A field in ``_OMIT_WHEN_ABSENT`` is left out entirely: ``core/fiscal_year.py`` reads this map as
    ``ends.get("revenue") or max(ends.values())``, so for a bank — which has no ``revenue`` — any
    extra end date here would move the record's period end, and with it the staleness and adjacency
    gates that decide a card. These fields have no reader, so they must not reach that ``max()``.
    """
    out = {f: ends[f][period] for f in CONCEPTS
           if period in ends[f] and f not in _OMIT_END}
    if rec.get("gross_profit_derived") and "revenue" in out:
        out["gross_profit"] = out["revenue"]
    return out


def _provenance(rec: dict, period: str, infos: dict[str, dict[str, dict]], quarterly: bool) -> None:
    """Add the per-field provenance of one record (#158, D11); a key is only set when it has content.

    ``filed`` / ``accn``: the filing date and accession of the fact each field came from (a value
    derived from two YTD facts takes the later accession and the later date). ``derived``: the fields
    whose value is a YTD difference. Both kinds get ``period_starts`` (the first day of the period each
    flow covers; an annual one is the fiscal year's first day). Quarterly records also get ``ytd`` (the
    cumulative fact ending on the record's date). A derived
    ``gross_profit`` (revenue − cost) has no entry: it joins two facts.
    """
    filed, accn, derived, starts, ytd = {}, {}, [], {}, {}
    for field in CONCEPTS:
        info = infos.get(field, {}).get(period)
        if not info:
            continue
        if info.get("filed"):
            filed[field] = info["filed"]
        if info.get("accn"):
            accn[field] = info["accn"]
        if info.get("derived"):
            derived.append(field)
        if info.get("start"):
            starts[field] = info["start"]
        if quarterly and info.get("ytd"):
            ytd[field] = info["ytd"]
    for key, value in (("filed", filed), ("accn", accn), ("derived", derived),
                       ("period_starts", starts), ("ytd", ytd)):
        if value:
            rec[key] = value


def _on_one_basis(revenue: float, cost: float, revenue_info: dict, cost_info: dict) -> tuple[float, float] | None:
    """The revenue and the cost a gross profit is taken from, where one of the two calculated quarters stepped back to
    before a restatement (``_difference``) and the other did not: the cost as it stood while the revenue had its value
    (IHS Holding's quarter to December 2023: 289 m, not 436 m). None where it has no such figure, and where it is the
    cost that stepped back and the revenue was another then: the gross profit of that basis would stand beside the
    served revenue, with a margin no report has (Crane's of 2022 was -83 m). A revenue within 1 % of the served one is
    no other basis to the eye (C53's share): the gross profit is the one from before (Zoetis' quarter to December 2025)."""
    def then(one: dict, value: float, other: dict, now: float) -> float | None:
        """``other`` while ``one`` had its value; ``now`` where the two need no such step."""
        if (not one.get("restated") or one.get("newest") in (None, value) or not other.get("derived")
                or other.get("newest") not in (None, now)):
            return now
        last = max((day for day, stood in one["stood"] if _equal(stood, value)), default="")
        return next((stood for day, stood in sorted(other["stood"], reverse=True) if day <= last), None)

    was = then(cost_info, cost, revenue_info, revenue)
    if was is None or abs(was - revenue) > 0.01 * abs(revenue):
        return None
    cost = then(revenue_info, revenue, cost_info, cost)
    return None if cost is None else (was, cost)


def _fill_gross_profit(rec: dict, revenue_end: str | None, cost_end: str | None, revenue_info: dict | None = None,
                       cost_info: dict | None = None) -> float | None:
    """Derive ``gross_profit`` = revenue − cost_of_revenue when the filer reports none (#234).

    A reported ``GrossProfit`` is not replaced here. Revenue must be positive and cost
    present, and both facts must END ON THE SAME DATE: an annual record is keyed by
    the calendar year of the period end, so a 52/53-week filer's two fiscal years
    ending in one calendar year share a record, and a cost from the other one must
    not be paired. A negative cost is a sign error, so it yields no value and sets
    ``gross_profit_suspect`` (never abs()). A derived value sets ``gross_profit_derived``.

    A corrected quarter (#3140) of one of the two meets the other as that report has it, or the figure from before the
    correction is taken: XPO's 10-K of 2022 restates the revenue of 2021 without the business it spun off and gives no
    cost, and revenue less the old cost was -476 m. ``gross_profit_from`` then names the field that was not corrected,
    and the difference of the two served figures is returned: ``_settle_gross_profit`` has the last word.

    Where one of the two stepped back to before a restatement (``_difference``) and the other is a quarter which that
    report or a later one gives, there is no gross profit: International Paper's last quarter of 2016 has its revenue
    without the pulp business and its cost with it. It stays where the other stood at the same value before that day:
    General Motors restated the cost of 2017 alone.
    """
    revenue = rec.get("revenue")
    if rec.get("gross_profit") is not None:
        return None
    cost = rec.get("cost_of_revenue")
    if revenue is None or cost is None or revenue <= 0:
        return None
    if revenue_end != cost_end:
        return None
    revenue_info, cost_info = revenue_info or {}, cost_info or {}
    pair = _on_one_basis(revenue, cost, revenue_info, cost_info)
    if pair is None:
        return None
    revenue, cost = pair
    served, uncorrected = revenue - cost, None
    if any(one.get("newest") not in (None, value) and one.get("restated") and other.get("derived") is False
            and other["filed"] >= one["restated"]
            and not any(day < one["restated"] and abs(before - now) <= _RESTATED_TOL * abs(now)
                        for day, before in other.get("stood", ()))
            for one, value, other, now in ((revenue_info, revenue, cost_info, cost),
                                           (cost_info, cost, revenue_info, revenue))):
        return None
    if _corrected_alone(revenue_info, cost_info):
        revenue, uncorrected = revenue_info["uncorrected"], "cost_of_revenue"
    elif _corrected_alone(cost_info, revenue_info):
        cost, uncorrected = cost_info["uncorrected"], "revenue"
    if cost < 0:
        rec["gross_profit_suspect"] = True
        return None
    rec["gross_profit"] = revenue - cost
    rec["gross_profit_derived"] = True
    if uncorrected is None:
        return None
    rec["gross_profit_from"] = uncorrected
    return served


def _settle_gross_profit(quarterly: list[dict], served: dict[str, float]) -> None:
    """Take the difference of the two served figures in a fiscal year whose own difference it is closer to: the cost was
    right all along (Amazon, 2011) or both fields were corrected, each in another report.

    Elsewhere the gross profit from before the correction stays only where it is as good as the served figures' own: XPO's
    of 2021 is that of a larger group, and beside the restated revenue it would show a margin no report has."""
    for last in quarterly:
        revenue, cost = ((last.get("ytd") or {}).get(f) for f in ("revenue", "cost_of_revenue"))
        if not revenue or not cost or (revenue["months"], cost["months"]) != (12, 12) or revenue["start"] != cost["start"]:
            continue
        row = [rec for rec in quarterly if revenue["start"] < rec["period"] <= last["period"]]
        if len(row) != 4 or any(rec.get("gross_profit") is None for rec in row):
            continue
        year = revenue["val"] - cost["val"]
        before = sum(rec["gross_profit"] for rec in row)
        after = sum(served.get(rec["period"], rec["gross_profit"]) for rec in row)
        if abs(after - year) + _FOUR_QUARTERS_TOL * abs(year) < abs(before - year):
            for rec in row:
                if rec["period"] in served:
                    rec["gross_profit"] = served[rec["period"]]
                    rec.pop("gross_profit_from", None)
    for rec in quarterly:
        if "gross_profit_from" in rec and (
                abs(rec["gross_profit"] - served[rec["period"]]) > _SAME_MARGIN_TOL * rec["revenue"]):
            rec["gross_profit"] = None
            del rec["gross_profit_from"], rec["gross_profit_derived"]


def _corrected_alone(info: dict, other: dict) -> bool:
    """Whether a later report corrected this quarter and gives none for the ``other`` field, nor the longer periods the
    other is the difference of (eHealth, December 2017)."""
    return (info.get("uncorrected") is not None and other.get("uncorrected") is None
            and not info["by"] <= {*(other.get("repeated_in") or ()), other.get("accn")})


def _flow_facts(facts: dict, field: str, period: str, months: int) -> list[dict]:
    """The facts of ``field``, under any of its tags, for the span of that many months ending on ``period``, by date."""
    return sorted((f for tag in CONCEPTS[field][0]
                   for f in (_gaap(facts).get(tag, {}).get("units") or {}).get("USD", ())
                   if f.get("end") == period and to_float(f.get("val")) is not None
                   and _months_of(_span_days(f.get("start") or "", period) or 0) == months),
                  key=lambda f: (f.get("filed") or "", f.get("accn") or "", f["val"]))


def _year_less_nine_months(facts: dict, info: dict, end: str, third: str, before: str | None) -> dict | None:
    """The last quarter's gross profit and the report it comes from, where the year and its first nine months are of one
    group: the first year a report gives after the nine months (Weyerhaeuser 2010), less those. ``before`` is the day of
    the correcting report, where the figures from before it are asked for. None where there is no such year, or where
    the served one was restated once more (SEACOR Marine 2018)."""
    nine, years = ([f for f in _flow_facts(facts, "gross_profit", day, months) if not before or f["filed"] < before]
                   for day, months in ((third, 9), (end, 12)))
    year = next((f for f in years if nine and f["filed"] >= nine[-1]["filed"]), None)
    if not year or not before and year["val"] != info["ytd"]["val"]:
        return None
    return {"uncorrected": year["val"] - nine[-1]["val"], "was_from": (year["filed"], year["accn"])}


def _keep_one_group(facts: dict, series: dict[str, dict[str, float]], infos: dict[str, dict[str, dict]]) -> set[str]:
    """Put right the reported gross profits that stand beside the revenue of another group of companies (#3140), in
    ``series`` and ``infos``; the quarters left without one are returned. A twentieth of the revenue is no other group.

    - **Taken back:** a corrected gross profit whose correcting report gives the quarter another revenue than the served
      one. Pentair's of March 2017 without the business it spun off is 224 m of 683 m; the revenue served is the 10-Q's
      1,184 m, because that report files its own under another tag. The other corrections of the year go with it (Bunge,
      2011). A last quarter that a report files itself is no correction and stays: Sonoco's of 2023 is the smaller group's.
    - **Left out:** a gross profit beside a revenue that a later report corrected without it. Jacobs' 10-K of 2024
      restates December 2022 without the business it spun off, 2,549 m for 3,799 m, and the 815 m of the larger group
      would show a margin of 32 % for 21 %. Where that report gives a gross profit it is served (CBIZ, March 2012), and
      one whose own report has the served revenue stays (Nocera, September 2019). So is one whose own
      report has another revenue, where the served one is a later report's or smaller than it (Honeywell's 3,233 m of
      September 2025 beside today's 4,929 m, #3300), unless the cost says that this revenue is itself one line of the
      sales. A report with the served revenue and the served cost then gives the difference. A last quarter that is the
      recast year less such quarters is left out too (Jacobs, September 2023), and the year to date of those after."""
    values, revenues, about, grosses = (series["gross_profit"], series["revenue"], infos["revenue"], infos["gross_profit"])

    def another(period: str, reports: set[str]) -> bool | None:
        """Whether these reports give the quarter only revenues of another group; None where they give none."""
        near = [abs(f["val"] - revenues[period]) <= _SAME_MARGIN_TOL * abs(revenues[period])
                for f in _flow_facts(facts, "revenue", period, 3) if f["accn"] in reports]
        return not any(near) if near else None

    def their_own(period: str, reports: set[str]) -> dict | None:
        """The newest gross profit these reports give the quarter, unless it cannot be one: nothing, more than the
        revenue, the old one with the other sign, or the same report's figure for a longer period."""
        longer = {(f.get("accn"), f.get("start"), f.get("val")) for tag in CONCEPTS["gross_profit"][0]
                  for f in (_gaap(facts).get(tag, {}).get("units") or {}).get("USD", ()) if (f.get("end") or "") > period}
        return next((f for f in reversed(_flow_facts(facts, "gross_profit", period, 3))
                     if f["accn"] in reports and 0 != f["val"] <= revenues[period] and f["val"] != -values[period]
                     and (f["accn"], f["start"], f["val"]) not in longer), None)

    back, out = set(), set()
    for period, info in grosses.items():
        if not revenues.get(period):
            continue
        revenue = about.get(period) or {}
        if (info.get("uncorrected") is not None and not info["by"] & (revenue.get("by") or set())
                and another(period, info["by"])):
            (out if info["derived"] or revenue.get("uncorrected") is not None else back).add(period)
        elif (_corrected_alone(revenue, info) and another(period, {info["accn"]}) is not False
              and abs(revenues[period] - revenue["uncorrected"]) > _SAME_MARGIN_TOL * abs(revenues[period])):
            out.add(period)
        elif ((values[period] > revenues[period] * (1 + _SAME_MARGIN_TOL) or info["filed"] < revenue.get("filed", ""))
              and revenues[period] > 0 and another(period, {info["accn"]}) and not revenue.get("derived")
              and (series["cost_of_revenue"].get(period) or 0) <= revenues[period]):
            out.add(period)
    for end, info in list(grosses.items()):
        year = info["ytd"] or {}
        if year.get("months") != 12:
            continue
        inside = sorted(period for period in grosses if year["start"] < period <= end)
        if back & set(inside):
            back |= {p for p in set(inside) - out if _corrected_alone(grosses[p], about.get(p) or {})}
        taken_back = back & set(inside)
        if info["derived"] and end not in out and (taken_back or out & set(inside)):
            before = min((grosses[p]["filed"] for p in taken_back), default=None)
            last = _year_less_nine_months(facts, info, end, inside[-2], before) if len(inside) > 1 else None
            held = {p: grosses[p].get("uncorrected") if info["uncorrected"] is None else None for p in inside[:-1]}
            rest = year["val"] - values[end] - sum(values[p] if v is None else v for p, v in held.items())
            # The nine months are the quarters as they were reported, but for the rounding: the other group's.
            if last is None or not taken_back and abs(rest) <= _FOUR_QUARTERS_TOL * abs(year["val"] - values[end]):
                back.discard(end)
                out.add(end)
            elif taken_back:
                back.add(end)
                grosses[end] = {**info, **last}
    for period in back:
        info = grosses[period]
        filed, accn = info["was_from"] or (info["filed"], info["accn"])
        values[period], grosses[period] = info["uncorrected"], {**info, "filed": filed, "accn": accn, "uncorrected": None}
    for period in out:
        theirs = their_own(period, (about.get(period) or {}).get("by") or {
            f["accn"] for f in _flow_facts(facts, "revenue", period, 3) if f["val"] == revenues[period]
            }) if revenues.get(period) else None
        if theirs:
            values[period] = to_float(theirs["val"])
            grosses[period] = {**grosses[period], "filed": theirs["filed"], "accn": theirs["accn"], "ytd": None,
                               "derived": False, "uncorrected": None}
        else:
            del values[period], grosses[period]
    for period, info in grosses.items():
        year = info["ytd"] or {}
        if year.get("months", 12) < 12 and any(year["start"] < p <= period for p in out):
            grosses[period] = {**info, "ytd": None}

    def of_one_report(period: str) -> bool:
        """Whether one report gives the served revenue and the served cost: their difference is that group's."""
        return bool(set.intersection(*({f["accn"] for f in _flow_facts(facts, field, period, 3)
                                        if f["val"] == series[field].get(period)}
                                       for field in ("revenue", "cost_of_revenue"))))
    return {period for period in out if period not in values and not of_one_report(period)}


def _is_us_filer(facts: dict) -> bool | None:
    """From the forms of the annual (FY) facts in any taxonomy: a 10-K => US, only 20-F/40-F => foreign (#878).

    None when no annual fact names a form: unknown, never a guessed True (every IFRS filer used to land there).
    """
    # ``fp: "FY"`` or an annual form: a filer whose annual facts carry a quarter in ``fp`` (#105) is typed from
    # the form it filed them on, the same evidence, instead of staying unknown.
    forms = {f.get("form") for concepts in (facts.get("facts") or {}).values() for body in concepts.values()
             for items in (body.get("units") or {}).values() for f in items
             if f.get("fp") == "FY" or f.get("form") in _ANNUAL_FORMS}
    if forms & {"10-K", "10-K/A", "10-KT", "10-KT/A"}:
        return True
    if forms & {"20-F", "20-F/A", "40-F", "40-F/A"}:
        return False
    return None


def extract_annual(facts: dict, non_usd: set[str] | None = None) -> list[dict]:
    """companyfacts'tan normalize yıllık kayıtlar (eskiden yeniye).

    ``non_usd`` collects the currencies other than USD the money concepts were tagged in (#46).
    """
    series, ends, flags, infos = _field_series(_annual_facts, facts, non_usd)

    years = _record_periods(series)
    annual = []
    for y in years:
        rec = {"fiscal_year": y}
        _put_field_values(rec, y, series)
        lt = rec.get("lt_debt")
        ltc = rec.get("lt_debt_current")
        if lt is not None or ltc is not None:
            rec["total_debt"] = (lt or 0.0) + (ltc or 0.0)
        else:
            rec["total_debt"] = None
        _fill_gross_profit(rec, ends["revenue"].get(y), ends["cost_of_revenue"].get(y))
        _apply_flags(rec, y, flags)
        rec["period_ends"] = _period_ends(rec, y, ends)
        _provenance(rec, y, infos, quarterly=False)
        annual.append(rec)
    return annual


def extract_quarterly(facts: dict, non_usd: set[str] | None = None) -> list[dict]:
    """companyfacts'tan normalize çeyreklik kayıtlar (eskiden yeniye).

    The additive USD flows hold DISCRETE quarters, Q2-Q4 derived from YTD facts when the filer reports
    no 3M figure (#158); ``derived`` lists those fields and ``ytd`` keeps the cumulative facts.
    ``non_usd`` is the annual path's (#46).
    """
    facts = {**facts, "moved_reports": _moved_reports(facts)}
    series, ends, flags, infos = _field_series(_quarterly_facts, facts, non_usd)
    _add_up(facts, series, ends, infos, flags["negative_derived"])

    periods = _record_periods(series)
    left_out = _keep_one_group(facts, series, infos)
    quarterly, served = [], {}
    for e in periods:
        rec = {"period": e}
        _put_field_values(rec, e, series)
        lt = rec.get("lt_debt")
        ltc = rec.get("lt_debt_current")
        if lt is not None or ltc is not None:
            rec["total_debt"] = (lt or 0.0) + (ltc or 0.0)
        else:
            rec["total_debt"] = None
        # Where a reported gross profit was left out none is derived: the cost is as often the other group's.
        difference = None if e in left_out else _fill_gross_profit(
            rec, ends["revenue"].get(e), ends["cost_of_revenue"].get(e), *(
                infos.get(f, {}).get(e) for f in ("revenue", "cost_of_revenue")))
        if difference is not None:
            served[e] = difference
        _apply_flags(rec, e, flags)
        _provenance(rec, e, infos, quarterly=True)
        quarterly.append(rec)
    _settle_gross_profit(quarterly, served)
    return quarterly


def stored_fundamentals_many(tickers) -> dict[str, tuple[list[dict], list[dict], dict]]:
    """``{ticker: (annual, quarterly, meta)}`` from the fundamentals layer (``core/fundamentals_layer``, G6) in two
    reads: what ``get_fundamentals`` returns per ticker. A ticker it holds no company for is absent."""
    from .. import fundamentals_layer
    return fundamentals_layer.records_many(tickers)


def stored_annual_many(tickers) -> dict[str, tuple[list[dict], dict]]:
    """``{ticker: (annual, meta)}`` of ``stored_fundamentals_many``: what ``get_annual(no_fetch=True)`` would return."""
    return {t: (annual, meta) for t, (annual, _q, meta) in stored_fundamentals_many(tickers).items()}


def get_fundamentals(ticker: str, no_fetch: bool = False) -> tuple[list[dict], list[dict], dict]:
    """Ticker için EDGAR yıllık + çeyreklik finansallar; (annual, quarterly, meta).

    The fundamentals layer's records (G6, ``core/fundamentals_layer``), re-read by the builder on the filing day;
    nothing is downloaded here whatever ``no_fetch`` says: the builder owns the SEC reads (D1). The old
    ``edgar_financials`` path, its download and its write went with #642 PR 6.
    """
    from .. import fundamentals_layer
    return fundamentals_layer.records(ticker.upper())


def get_annual(ticker: str, no_fetch: bool = False) -> tuple[list[dict], dict]:
    """Ticker için EDGAR yıllık finansallar; (annual, meta) döner. Cache'li."""
    annual, _, meta = get_fundamentals(ticker, no_fetch=no_fetch)
    return annual, meta


def get_quarterly(ticker: str, no_fetch: bool = False) -> tuple[list[dict], dict]:
    """Ticker için EDGAR çeyreklik finansallar; (quarterly, meta) döner. Cache'li."""
    _, quarterly, meta = get_fundamentals(ticker, no_fetch=no_fetch)
    return quarterly, meta
