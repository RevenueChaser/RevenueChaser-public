"""The Lifecycle rule as pure functions (#65): no store, no clock.

Every input is a value known on the board's session: ``rcdata.read.peak_facts`` reads no bar after it. The names of
the parts are issue #65's: the **chart** state (breakout / turning / desert), the business **stage** (confirmed / young /
not_ignited / no_data) and the **column** the two give (aligned / turning / desert).
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import fiscal_year, trailing_year
from revenuechaser.core.config import to_float
from revenuechaser.module_lifecycle import config

ALIGNED, TURNING, DESERT = "aligned", "turning", "desert"
COLUMNS = (ALIGNED, TURNING, DESERT)
BREAKOUT = "breakout"
CONFIRMED, YOUNG, NOT_IGNITED, NO_DATA = "confirmed", "young", "not_ignited", "no_data"
STAGES = (CONFIRMED, YOUNG, NOT_IGNITED, NO_DATA)

SHARE_KEYS = ("diluted_shares", "basic_shares")
_TTM_FLOWS = ("revenue", "net_income")       # ``trailing_year`` finds its quarter by the revenue


def months_before(day: date, months: int) -> date:
    """The same day ``months`` calendar months earlier (the month's last day where it has no such day)."""
    y, m = divmod(day.year * 12 + day.month - 1 - months, 12)
    m += 1
    last = (date(y + m // 12, m % 12 + 1, 1) - date(y, m, 1)).days
    return date(y, m, min(day.day, last))


def months_between(first: date, last: date) -> int:
    """Whole calendar months from ``first`` to ``last``."""
    n = (last.year - first.year) * 12 + last.month - first.month
    return n if months_before(last, n) >= first else n - 1


def price_drop(facts: dict | None, session: date) -> str | None:
    """Why the price history keeps a name off the board, or None when it is a fallen name with a base."""
    if not facts:
        return "no_bars"
    if facts["session_date"] != session:
        return "stale_bars"
    if facts["bars"] < config.MIN_BARS:
        return "short_bars"
    left = 1 - config.MIN_FALL
    if facts["close"] > left * facts["peak"]:
        return "not_fallen"
    if facts["tr_ratio"] is None or facts["tr_ratio"] > left:
        return "paid_out"
    if facts["trough_session"] is None or facts["trough_session"] > months_before(session, config.BASE_MONTHS):
        return "new_low"
    return None


def chart(facts: dict) -> str:
    """The chart state of a name that ``price_drop`` lets through."""
    close, now, before = facts["close"], facts["sma200"], facts["sma200_before"]
    known = now is not None and before is not None
    if known and now > before and close >= (1 - config.NEAR_HIGH) * facts["high252"]:
        return BREAKOUT
    up = facts["sma150"] is not None and close > facts["sma150"] or known and now >= before
    return TURNING if up and close >= (1 + config.OFF_TROUGH) * facts["trough"] else DESERT


def _filed(rec: dict, key: str) -> date | None:
    raw = (rec.get("filed") or {}).get(key)
    return date.fromisoformat(str(raw)[:10]) if raw else None


def share_change(cur: dict | None, prev: dict | None, splits=()) -> tuple[float | None, str | None]:
    """``(change of the share count over the year, why it is unknown)``.

    Diluted when both years have it, else basic; never one of each. Both counts must stand on one split basis: they do
    when one filing gave both (the filer restates the year before), else only when no split of ``splits`` (ex-dates) lies
    between the two filing days.
    """
    if cur is None or prev is None:
        return None, "no_year_before"
    for key in SHARE_KEYS:
        now, before = to_float(cur.get(key)), to_float(prev.get(key))
        if now is None or before is None or now <= 0 or before <= 0:
            continue
        accn = (cur.get("accn") or {}).get(key), (prev.get("accn") or {}).get(key)
        if accn[0] is None or accn[0] != accn[1]:
            days = _filed(cur, key), _filed(prev, key)
            if None in days:
                return None, "filing_unknown"
            if any(min(days) < d <= max(days) for d in splits):
                return None, "split_between_filings"
        change = now / before - 1
        return (None, "implausible") if change < -config.SHARES_IMPLAUSIBLE else (change, None)
    return None, "no_common_count"


def business(annual: list[dict], quarterly: list[dict], splits, as_of: date) -> dict:
    """The business stage of the newest fiscal year with a net income, and the figures behind it."""
    out = {"stage": NO_DATA, "net_income": None, "fy_end": None, "filed": None, "share_change": None,
           "share_note": None, "ttm_net_income": None, "ttm_end": None, "buybacks": None}
    i = next((k for k in range(len(annual) - 1, -1, -1) if to_float(annual[k].get("net_income")) is not None), None)
    if i is None:
        return out
    cur = annual[i]
    end = (cur.get("period_ends") or {}).get("net_income") or fiscal_year.period_end(cur)
    end = date.fromisoformat(str(end)[:10]) if end else None
    if end is None or (as_of - end).days > fiscal_year.STALE_DAYS:
        return out
    income = to_float(cur["net_income"])
    j = fiscal_year.prior(annual, i)
    change, note = share_change(cur, annual[j] if j is not None else None, splits)
    why: list[str] = []
    ttm = trailing_year.trailing_year(annual, quarterly, i, _TTM_FLOWS, whole_years=("net_income",), why=why) or {}
    if "year_inconsistent:net_income" in why:       # the year and its quarters are two versions (#3221): the year stands
        ttm = {"net_income": income, "period": end.isoformat()}
    if income <= 0:
        stage = NOT_IGNITED
    else:
        stage = CONFIRMED if change is not None and round(change, 9) < config.SHARES_SHRINK else YOUNG
    filed = _filed(cur, "net_income")
    return {"stage": stage, "net_income": income, "fy_end": end.isoformat(),
            "filed": filed.isoformat() if filed else None, "share_change": change, "share_note": note,
            "ttm_net_income": to_float(ttm.get("net_income")), "ttm_end": ttm.get("period"),
            "buybacks": to_float(cur.get("share_repurchases"))}


def column(chart_state: str, stage: str) -> str:
    """Aligned needs both: a breakout and a year in profit."""
    if chart_state == BREAKOUT:
        return ALIGNED if stage in (CONFIRMED, YOUNG) else TURNING
    return TURNING if chart_state == TURNING else DESERT


def order(row: dict) -> tuple:
    return COLUMNS.index(row["column"]), -row["x_trough"], row["ticker"]
