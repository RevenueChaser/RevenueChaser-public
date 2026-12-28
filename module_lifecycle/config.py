"""The Lifecycle rule's numbers (#65; plan section 2). Editing one changes who is listed."""
from __future__ import annotations

SELECTION_VERSION = 2                # 2 (27 Dec 2026, #3077): the most traded class first, then the price rule

# ── Who is looked at ──
EXCLUDED_SECTORS = ("Financial Services", "Real Estate")    # a bank's or a REIT's profit and share count read differently
MIN_MARKET_CAP = 150_000_000
MAX_MARKET_CAP = 50_000_000_000
MIN_BARS = 252                       # a year of closes, the longest window below

# ── The fall and the base ──
MIN_FALL = 0.60                      # the close is at least this far below the peak today, also with dividends counted
BASE_MONTHS = 12                     # no new low for this many calendar months

# ── The chart ──
NEAR_HIGH = 0.15                     # breakout: within this of the highest close of 252 bars
OFF_TROUGH = 0.20                    # turning: at least this far above the trough

# ── The business ──
SHARES_SHRINK = -0.02                # confirmed: the share count fell by more than this over the fiscal year
SHARES_IMPLAUSIBLE = 0.60            # a fall of the count beyond this is a unit or split fault, not a buyback
ANNUAL_YEARS = 4
QUARTERS = 9

CHUNK = 500                          # names per price read, so a stopped job ends between two reads
OUTAGE_SHARE = 0.05                  # more names than this without the session's bar: a prices fault, not halts
