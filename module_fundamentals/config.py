"""Fundamental Analysis configuration — thresholds, universe, ranking.

Quality-growth scan (3 methods: Rule of 40 / Quality / Momentum). Reuses the
Asymmetric Growth Hunter's broad US universe; market-cap filtering is applied
client-side via the universal filters.
"""
from __future__ import annotations

from revenuechaser.core.config import OUTPUT_DIR

FUNDAMENTALS_DIR = OUTPUT_DIR
FUNDAMENTALS_LATEST = FUNDAMENTALS_DIR / "fundamentals_latest.html"
FUNDAMENTALS_JSON = OUTPUT_DIR / "fundamentals" / "fundamentals_latest.json"

# ── Phase-1 pre-filter (7-A: price and dollar volume on D04's quotes, before EDGAR) ──
# Every name that passes is scored and every candidate reaches the page (no cap, no top-N; #383 R3 C12, card C).
# Settings since PR 2 (``core/board_settings.py``, ``module_fundamentals/settings.py``): these are the defaults, and
# a user may lower either to 0 (no floor).
MIN_PRICE = 5.0
MIN_DOLLAR_VOLUME = 250_000
MIN_PRICE_LO, MIN_PRICE_HI = 0.0, 100.0                     # $ per share; 0 = no price floor
MIN_DOLLAR_VOLUME_LO, MIN_DOLLAR_VOLUME_HI = 0, 50_000_000  # $/day; 0 = no liquidity floor
# The board's type filter (PR 2, a setting): 1 screens operating companies only (a fund or a SPAC has no balance
# sheet to score), 0 every type the universe holds.
OPERATING_ONLY = 1

# ── Rule of 40 ──
RO40_MIN = 40.0

# ── Quality (x/3) ──
GROWTH_MIN = 0.20                    # TTM YoY revenue growth
ROIC_MIN = 0.15
ROIC_IC_MIN_SHARE = 0.05            # #831: ROIC unknown when invested capital < 5% of total assets
GM_MIN = 0.30                        # gross margin
ND_EBITDA_MAX = 3.0                  # net debt / EBITDA

# ── Momentum (x/3) ──
DIST_52W_MAX = 0.25                  # within 25% of 52-week high
RS_6M_MIN = 0.0                      # 6-month RS vs SPY > 0 (pp)

# ── Data-health guardrail ([DISTORTED] -> manual review) ──
DISTORTED_GROWTH = 2.0               # abs(TTM YoY growth) > 200%
DISTORTED_REV_MIN = 10_000_000       # TTM revenue base < $10M

# ── Data-health gates (#386 F1) ──
# A spine sector that is not comparable on a quality-growth scan (card 4 (b), Common C17): the Financials and
# Real Estate business models (balance-sheet driven) leave the universe before any EDGAR read.
EXCLUDED_SECTORS = ["Financial Services", "Real Estate"]
# A Rule of 40 beyond this either way is a data problem, not a pick (#386 F1; below it too since plan 2026-11-16 F):
# since review N2 the rule is unknown and the card DISTORTED, the name is no longer dropped.
RO40_BARRIER = 150.0

# ── Corporate-event flag (#386 F5) ──
# An 8-K item that breaks the comparability of a filer's fundamentals. Display only: it is deliberately NOT in
# freeze._HASHED, so changing it moves no ledger model_version.
#   2.01 completion of an acquisition or disposition   2.06 material impairment
#   3.01 delisting notice / listing-rule failure       4.01 change of certifying accountant
#   4.02 non-reliance on previously issued financials  5.01 change in control
# 1.02 (termination of an agreement) and 5.03 (bylaws / fiscal year) left on avo's G1, 17 Nov 2026: routine enough
# that the flag sat on a third of the board (451 of 1,245 cards, 16 Nov).
CORPORATE_EVENT_ITEMS = ["2.01", "2.06", "3.01", "4.01", "4.02", "5.01"]
CORPORATE_EVENT_WINDOW_DAYS = 365
# Review F2: a filer whose 8-K list the daily sync last checked longer ago than this (or never) is a blind spot,
# counted on the board, not a clean "no event". Display only, like the flag (not in freeze._HASHED).
CORPORATE_EVENT_CHECK_MAX_AGE_DAYS = 7
# #1423 / avo 2 Dec 2026 ("Ok uygun", the audit-badge mock): Audit Analytics' events as card badges, display only
# like the corporate-event flag (not in freeze._HASHED): how far back each kind counts, in days.
AUDIT_BADGE_DAYS = {"restatement": 730, "late_filing": 365, "officer_change": 182}
# A late filing is a notice for the company's own periodic report; an NT 11-K (a benefit plan's) is not.
AUDIT_LATE_FORMS = ("NT 10-K", "NT 10-Q", "NT 20-F", "NT 10-K/A", "NT 10-Q/A")
# An officer change counts only for the two who sign the statements.
AUDIT_OFFICERS = ("ceo", "cfo")

# ── Turnaround mode (#67, design coord board_fundamentals/plans/archived/2026-12-06_2327_67-turnaround-mode-design.md) ──
# A second list on the board: names whose fiscal year FY0 turned against FY-1. Read on the same scored rows (same
# prefilter, sector exclusions and stale cut); Momentum is not read. Hashed apart from the board (``freeze``'s
# ``_TURN_HASHED``), frozen as its own ledger source, so a change here never moves the board's model version.
TURN_CAP_MIN, TURN_CAP_MAX = 300_000_000, 5_000_000_000   # market cap band, the spine row's cap
TURN_MIN_SIGNALS = 2                 # avo via Brain, 6 Dec 2026: at least 2 of the 3 signals
TURN_EBIT_FLOOR = -0.30              # FY0 EBIT margin floor (77 of 102, 6 Dec); re-measured ~2 Jan 2027 (#1840)
TURN_MARGIN_UP = 0.03                # ebit / revenue rises at least this much FY-1 -> FY0
TURN_RO40_UP = 10.0                  # Rule of 40 (FY basis) rises at least this many points FY-1 -> FY0
# One-off flags: a flagged name stays in the pool and is never selected.
TURN_BASE_GROWTH_MAX = 0.5           # base: |FY0 revenue growth| above this ...
TURN_BASE_REV_MIN = 25_000_000       # ... or FY-1 revenue under this
TURN_FY_DAYS = (350, 380)            # fyshift: FY0 length outside this (or a 10-KT in the window)
TURN_EVENT_ITEMS = ["2.01"]          # event: an 8-K with this item in FY-1..FY0 (completed acquisition or disposal)
TURN_ONEOFF_NI_MULT = 2.0            # oneoff: FY0 net income above this times a positive ebit ...
TURN_ONEOFF_REV_DROP = -0.2          # ... or the margin signal fires while revenue fell more than 20 %
# Label only (not hashed): a commodity name's turn may be the cycle's.
TURN_COMMODITY_SECTORS = ["Energy", "Basic Materials"]
# 1: the 6 Dec 2026 design (2 signals, EBIT floor -30 %).
# 2: a key that skips a year (52/53-week filers) reads the three years by period end (``fiscal_year.prior``;
#    unknown-rules plan v2, E1); consecutive keys keep the key rule and the fyshift flag.
# 3: capex components and IFRS lines fill the years the totals lack (unknown-rules E4).
TURN_SELECTION_VERSION = "3"

# Long-term list (#61, ``long_term.py``): its own numbers, not in the board's ``freeze._HASHED``.
LT_F_MIN_INPUTS = 3                  # of Rule of 40, ROIC, gross margin and leverage; fewer: not ranked
LT_NEUTRAL = 50.0                    # what a part with no reading counts as
LT_SESSIONS = 20                     # the LEAPS part's window, in matched evening sessions
LT_MIN_SESSIONS = 5                  # sessions of it a name needs for a LEAPS reading
LT_MIN_NOTIONAL = MIN_DOLLAR_VOLUME * LT_MIN_SESSIONS  # $ of shares behind the opened contracts, below it no LEAPS reading
LT_MAX_ONE_CONTRACT = 0.5            # one contract holding more than this share of the opened ones: no reading
LT_LEAPS_MAX_LAG = 3                 # sessions the newest LEAPS evening may lie before the frozen one (1 is normal); older: no freeze
LT_GAP_MAX_SHARE = 0.02              # more names than this share without the session's bar: a prices outage, no freeze
# Bump by hand when the list's scoring changes in a way the numbers above do not show (as ``SELECTION_VERSION``).
LT_SELECTION_VERSION = "1"
LT_SHOWN = 200                       # rows the page gets; the stored payload keeps every ranked name

# ── ROIC ──
TAX_RATE = 0.21

# ── Forecast ledger (#128) ──
# Bump by hand when the scoring logic changes in a way the thresholds above do not show. The
# ledger stamps every frozen row with "<SELECTION_VERSION>+<hash of the thresholds>"; a golden test
# (tests/test_fundamentals_freeze_128.py) fails when a threshold changes without this bump.
# 6: data-health gates (edgar_fetch_failed, stale_annual, sector_excluded, ro40_barrier) and the F2 scoring basis
#    (#386)
# 7: a net-cash firm passes the leverage rule when EBITDA <= 0 (review N1); gross margin follows the C18
#    comparability rule (review N4); a Rule of 40 above the barrier is unknown and DISTORTED, no longer a dropped
#    name (review N2, default chosen)
# 8: Quality (ROIC, gross margin, net debt / EBITDA) reads the trailing year from the quarters when a 10-Q follows
#    the anchor year, else the year (G6, build plan PR 13); the statements come from the fundamentals layer
# 9: ROIC is unknown when invested capital is under ROIC_IC_MIN_SHARE of total assets (#831)
# 10: TTM revenue and P/E count a derived Q4 (fiscal year minus three quarters), so they are the last twelve months (#832)
# 11: the Rule of 40 barrier holds both ways: below -RO40_BARRIER is unknown and DISTORTED too (plan 2026-11-16 F)
# 12: the fiscal-year Rule of 40 refuses a negative revenue or capex like the trailing year does; the model version
#     hashes the debt inference floor, the debt-note window and the stale-annual cut, not the unread ABOVE_200D
#     (Fundamentals review 17 Nov 2026)
# 13: avo's rule decisions of 17 Nov 2026: a card needs the Rule of 40 or Quality (B1); one period per card, TTM
#     else FY (D1); a distorted growth, a micro revenue base or a period older than STALE_DAYS leaves the rules that
#     read it unknown (C1); under 252 bars Momentum is unknown, not dropped (E1); the 8-K flag leaves 1.02 and 5.03 (G1)
# 14: gross margin is unknown under the $10M revenue mark too, completing C1; the Period label names the fiscal years
#     whenever the Rule of 40 reads them (Fundamentals re-review, 18 Nov 2026)
# 15: the year before is found by period end when the key skips a year (52/53-week filers: KTB, WWW, YETI); on a
#     fiscal-year basis the $10M revenue mark reads that year (AGPU) (unknown-rules plan v2, E1 and E2)
# 16: quarters a filer reported under an older tag fill the quarterly pick (sec_edgar._backfill_quarters, unknown-rules
#     F; CRMD); moves cards only after the fundamentals re-extract build.
# 17: capex components, the wide IFRS purchase line, IFRS continuing-operations cash flow and partnership equity fill
#     the years the totals lack (unknown-rules E4, avo G1); a cost tagged only before D&A gives a gross margin with a
#     note (C1); moves cards only after the re-extract build.
# 18: a fiscal year whose stored quarters miss its annual figure by more than 2 % gives no trailing year, for the
#     Rule of 40 (the anchor year and the year before) and for Quality's flows (C15, code review H1, RC-public #2170).
# 19: C16, a short-term-investments line missing at the quarter counts as 0 and no longer refuses the trailing year;
#     an "FY EBITDA" Rule of 40 sorts and freezes as unknown; a UW-only quarter is no newer 10-Q (RC-public #2171,
#     #2175 M6, #2176 L11).
# 20: EBIT derived from pretax income + interest expense when no operating subtotal is tagged (avo D1 of 11 Dec,
#     RC-public #2063 T9); IFRS stays unknown; such a year reads the fiscal year.
# 21: rs_6m compares the same 126 shared sessions with SPY by date, and the model version hashes Swing's SMA_LONG
#     and YEAR_SESSIONS that Fundamentals reads through compute_indicators (#2485).
# 22: a name whose newest 253 price bars span more than BAR_SPAN_MAX_DAYS drops as ``bar_gap`` (avo A, 21 Dec 2026,
#     RC-public #2431 BD-P10-D9).
# 23: cash read from two more SEC tags where the mapped ones report nothing (sec_edgar._fill_cash, RC-public
#     #2063 T13); moves cards only after the re-extract build.
# 24: a trailing year is refused only when its quarters miss the year by more than 2 % of the line and 1 % of revenue
#     (C53, avo 26 Dec 2026, RC-public #2973); restated years are seen after the re-extract build.
#     A year with material interest paid, or a table of debt due, is not debt-free (RC-public #2994).
# 25: a filer without a capex or cash flow line reads growth, its EBITDA margin and Quality on the trailing year when
#     the quarters give them; its Rule of 40 stays unknown (RC-public #3365).
SELECTION_VERSION = "25"

# The newest YEAR_SESSIONS + 1 bars (Swing's, the 12-1 window compute_indicators reads) must fit in this many calendar
# days, else the name drops as ``bar_gap``.
BAR_SPAN_MAX_DAYS = 400

