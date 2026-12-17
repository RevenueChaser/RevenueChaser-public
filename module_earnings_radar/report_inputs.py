"""Pure Earnings Radar input readers kept after the Radar stopped storing its own rows (RC-ER0, #1250, #1964).

The board still renders from its live pipeline: ``is_before_open`` labels the report time AM/PM and ``inputs_of``
hands R2 its newest reported quarters from ``earnings_reported``. No store write and no network call lives here.
"""
from __future__ import annotations

from datetime import date

# The card's report-time words (``pipeline``'s AM/PM label reads these sets).
BEFORE_OPEN = ("premarket", "pre-market", "BMO", "before")
# ``post-market`` is what the Finnhub and Nasdaq calendar builders store for an after-close report.
AFTER_CLOSE = ("afterhours", "after-hours", "AMC", "after", "postmarket", "post-market", "pm")


def is_before_open(earnings_time) -> bool | None:
    """True before the open, False after the close, None when the card does not say."""
    if earnings_time in BEFORE_OPEN:
        return True
    if earnings_time in AFTER_CLOSE:
        return False
    return None


#: Rows handed to ``score()`` per company: the newest by period end. ``score()`` keeps the newest 8 usable ones;
#: shortcut: 12 leaves room for 4 unusable rows (no estimate); raise it if a company ever has more in its last 12.
INPUT_ROWS = 12


def _day(value) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def inputs_of(rows: list[dict], day: date) -> list[dict]:
    """The R2 input of one company on ``day``: its quarters reported on or before ``day``, newest ``INPUT_ROWS`` by
    period end, oldest first, in the print shape ``rule2_guidance`` reads."""
    known = [r for r in rows if _day(r.get("report_date")) is not None and _day(r["report_date"]) <= day]
    known.sort(key=lambda r: str(r.get("period_end")))
    return [{"fiscal_date_ending": str(r.get("period_end"))[:10], "report_date": str(r["report_date"])[:10],
             "eps_reported": r.get("eps_reported"), "eps_estimate": r.get("eps_estimate"),
             "source": r.get("source")} for r in known[-INPUT_ROWS:]]
