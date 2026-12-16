"""The move over the report, per frozen Earnings Radar card (#1250, plan 2026-12-04_0914 step 3).

A rule about an earnings report is judged on the move over the report itself, not on the 30/90-day windows of
``forecast_outcomes``. For every ``earnings_radar`` card in ``forecast_ledger`` this writes one
``earnings_report_move`` row from the D01 nominal bars:

- ``anchor_session`` is the last session that closed before the report: the session before the report day for a
  report before the open, the report day itself for one after the close (``calendar.trade_by_date``).
- ``move_1`` is the first close after the report against the anchor close; ``move_5`` the fifth close after it.
  Only those sessions' own bars count: a missing bar is never stood in for by a neighbour.
- The report day and time are the card's own, from ``earnings_rule_record`` (every card frozen since 5 Dec 2026).
  A card frozen before the record existed takes the UW calendar row the store kept for its freeze session
  (``option_screener_daily``, the source the Fetch read); ``date_source`` says which.
- ``status``: ``closed`` once both closes are in; ``open`` while the fifth session has not completed;
  ``no_bars`` when it has and a close is missing; ``split_check`` when the nominal series jumps like an unrecorded
  split inside the window (``outcomes``' rule); ``no_report_time`` / ``no_report_date`` when the card does not say
  when the report is, so there is no anchor (measured 5 Dec 2026: 0 of the 43 cards then frozen); ``error`` when the
  trading calendar cannot place the report day. The report day is the one the card froze with: a report the company
  moved later is measured on the frozen day.
- ``resolved_on`` (#1933) is the session of the last close a move used: the fifth close's once ``closed``, the
  first close's while only ``move_1`` is in, NULL with no move. A replay of day D reads only rows with
  ``resolved_on <= D`` (and, of an open row, only ``move_1``), so no outcome reaches a day before it was known.

Derived and recomputed, so a keyed upsert like ``forecast_outcomes``; a ``closed`` row of the current
``MODEL_VERSION`` is final and skipped. Runs inside the RC-Forecast-Outcomes nightly, under its lock. Reads the
ledger, the record, the stored calendar and the bars; writes ``earnings_report_move`` only; no network call.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime

from revenuechaser.core import calendar, outcomes, rawstore
from revenuechaser.module_earnings_radar.freeze import report_day
from revenuechaser.rcdata import read as market_read

logger = logging.getLogger(__name__)

TABLE = "earnings_report_move"
SOURCE = "earnings_radar"
# Bump when a rule above changes: a closed row of an older version is recomputed by the next nightly run.
# ``m2`` (#1933): ``resolved_on``, so the rows closed under ``m1`` are recomputed once to carry it.
MODEL_VERSION = "m2:trade-by-close:1-and-5-closes:resolved-on"
AFTER = (1, 5)                              # the closes after the report that are measured
NO_TIME, NO_DATE, ERROR = "no_report_time", "no_report_date", "error"
# The card's report-time words (``pipeline``'s AM/PM label reads these sets).
BEFORE_OPEN = ("premarket", "pre-market", "BMO", "before")
# ``post-market`` is what the Finnhub and Nasdaq calendar builders store for an after-close report.
AFTER_CLOSE = ("afterhours", "after-hours", "AMC", "after", "postmarket", "post-market", "pm")
# Every move column, NULL until measured, so each row has the same shape whatever its status.
_EMPTY = {"anchor_session": None, "anchor_close": None, "resolved_on": None,
          **{f"{k}_{n}": None for n in AFTER for k in ("session", "close", "move")}}


def is_before_open(earnings_time) -> bool | None:
    """True before the open, False after the close, None when the card does not say."""
    if earnings_time in BEFORE_OPEN:
        return True
    if earnings_time in AFTER_CLOSE:
        return False
    return None


def sessions_after(anchor: date, n: int) -> date:
    """The ``n``-th session after ``anchor``."""
    d = anchor
    for _ in range(n):
        d = calendar.next_trading_day(d)
    return d


def move(earnings_date: date | None, earnings_time, bars: list[dict], latest_session: date) -> dict:
    """The move columns of one card. ``bars``: the ticker's nominal bars sorted by ``session_date``."""
    if earnings_date is None:
        return {**_EMPTY, "status": NO_DATE}
    anchor = calendar.trade_by_date(earnings_date, is_before_open(earnings_time))
    if anchor is None:
        return {**_EMPTY, "status": NO_TIME}
    by_day = {b["session_date"]: b for b in bars}
    days = {n: sessions_after(anchor, n) for n in AFTER}
    ref = outcomes._num((by_day.get(anchor) or {}).get("close"))
    row = {"anchor_session": anchor, "anchor_close": ref}
    for n, day in days.items():
        close = outcomes._num((by_day.get(day) or {}).get("close"))
        row[f"session_{n}"], row[f"close_{n}"] = day, close
        row[f"move_{n}"] = close / ref - 1 if close is not None and ref and ref > 0 else None
    known = [row[f"session_{n}"] for n in AFTER if row[f"move_{n}"] is not None]
    row["resolved_on"] = max(known) if known else None
    last = days[max(AFTER)]
    if outcomes._split_jump([b for b in bars if anchor <= b["session_date"] <= last]):
        row["status"] = outcomes.SPLIT_CHECK
    elif all(row[f"move_{n}"] is not None for n in AFTER):
        row["status"] = outcomes.CLOSED
    else:
        row["status"] = outcomes.NO_BARS if latest_session >= last else outcomes.OPEN
    return row


def _safe_move(card: dict, bars: list[dict], latest: date) -> dict:
    """``move`` for one card; a day the trading calendar cannot place (it raises ValueError outside its years) is
    that card's ``error`` row, never a failed nightly for every other card and for ``forecast_outcomes``."""
    try:
        return move(card["earnings_date"], card["earnings_time"], bars, latest)
    except ValueError as exc:
        logger.warning("report moves: %s %s: %s", card["forecast_date"], card["subject"], exc)
        return {**_EMPTY, "status": ERROR}


def _has(table: str) -> bool:
    return bool(rawstore.query("SELECT 1 AS x FROM information_schema.tables WHERE table_name = ?", [table],
                               db="forecast"))


def _todo(full: bool) -> list[dict]:
    """The frozen cards whose move is not final, with the report day and time from the rule record.

    A missing table reads as empty, not as an error that would drop every card: the record and this table are
    created by their first write."""
    record = ("(SELECT DISTINCT forecast_date, subject, earnings_date, earnings_time FROM earnings_rule_record)"
              if _has("earnings_rule_record") else
              "(SELECT NULL::DATE AS forecast_date, NULL AS subject, NULL::DATE AS earnings_date, "
              "NULL AS earnings_time WHERE false)")
    skip, params = "", [SOURCE, outcomes.PICK]
    if not full and _has(TABLE):
        skip = (f"AND NOT EXISTS (SELECT 1 FROM {TABLE} m WHERE m.forecast_date = l.forecast_date "
                "AND m.subject = l.subject AND m.status = ? AND m.model_version = ?)")
        params += [outcomes.CLOSED, MODEL_VERSION]
    return rawstore.query(
        f"SELECT l.forecast_date, l.subject, r.earnings_date, r.earnings_time FROM forecast_ledger l "
        f"LEFT JOIN {record} r ON r.forecast_date = l.forecast_date AND r.subject = l.subject "
        f"WHERE l.source = ? AND l.target_type = ? {skip} ORDER BY l.subject, l.forecast_date", params, db="forecast")


def _from_screener(cards: list[dict]) -> None:
    """Fill the report day and time of a card with no rule record from the calendar row of its freeze session."""
    for day in sorted({c["forecast_date"] for c in cards if c["earnings_date"] is None}):
        rows = {}
        try:
            served = market_read.option_screener(day)
        except Exception as exc:  # noqa: BLE001 - the card stays no_report_date and is retried next night
            logger.warning("report moves: no stored calendar for %s: %s", day, exc)
            served = []
        for r in served:
            rd = report_day(r.get("report_date"))
            if rd is not None and rd > day:           # the report the card froze for is still ahead
                rows.setdefault(str(r.get("ticker") or "").upper(), r)
        for c in cards:
            r = rows.get(c["subject"]) if c["forecast_date"] == day and c["earnings_date"] is None else None
            if r is not None:
                c["earnings_date"] = report_day(r.get("report_date"))
                c["earnings_time"] = r.get("report_session") or r.get("report_time")   # the session is always set
                c["date_source"] = "screener"


def run(*, now: datetime | None = None, run_id: str | None = None, full: bool = False, write: bool = True) -> dict:
    """Compute and upsert the move of every frozen card not closed yet; returns a summary (the outcomes' shape)."""
    latest = calendar.latest_complete_session(now)
    stamp = (now or calendar.now_ny()).timestamp()
    cards = [{**c, "date_source": "rule_record" if c["earnings_date"] is not None else None} for c in _todo(full)]
    _from_screener(cards)
    if any(c["forecast_date"] < latest for c in cards) and outcomes.newest_bar() is None:
        raise RuntimeError("no daily bars in the price store: refusing to compute report moves")
    status: Counter = Counter()
    rows = []
    tickers = sorted({c["subject"] for c in cards})
    for i in range(0, len(tickers), outcomes.CHUNK):
        chunk = set(tickers[i:i + outcomes.CHUNK])
        mine = [c for c in cards if c["subject"] in chunk]
        bars = outcomes._bars(sorted(chunk), min(c["forecast_date"] for c in mine))
        for c in mine:
            row = {"forecast_date": c["forecast_date"], "subject": c["subject"], "earnings_date": c["earnings_date"],
                   "earnings_time": c["earnings_time"], "date_source": c["date_source"],
                   **_safe_move(c, bars.get(c["subject"], []), latest),
                   "computed_at": stamp, "model_version": MODEL_VERSION, "run_id": run_id}
            status[row["status"]] += 1
            rows.append(row)
    written = rawstore.write_rows(TABLE, rows) if write and rows else 0
    res = {"cards": len(cards), "written": written, "status": dict(status), "dry_run": not write}
    logger.info("earnings report moves: %s", res)
    return res
