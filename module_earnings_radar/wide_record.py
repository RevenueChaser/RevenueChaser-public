"""The wide forward record of rule scores, for every company with a reported EPS series (#1964, R2 first).

``earnings_rule_record`` keeps the rule scores only of the cards the Radar freezes (9-21 a day): too few reports to
judge a rule. This record keeps, for **every company** ``earnings_reported`` serves, the rule's input rows and the
live ``score()`` result, as they stood on the night they were recorded, so that a later reader can take for each
report the newest row recorded **before** the report day.

A row is written only when its input changes. The key is ``(cik, component, model_version, input_sha256)`` and
the table is a ``history`` table, so a second run with the same input adds nothing (first write wins) and a new
quarter, a restated estimate or a rule change adds one row dated the night it was first seen. Why not one row per
report expected the next session (the plan's first wording): measured 8 Dec 2026, the Alpha Vantage calendar named
only 809 of 2,610 reports 1-7 days ahead (claude-coordinator
``repos/revenuechaser/board_earnings_radar/forward_testing/r2_wide_record/step0/s0.out.txt``). Recording on change
does not depend on the calendar; ``expected_report_date`` is only a label, taken from it where it has one.

R2's input is ``earnings_reported`` (Alpha Vantage, then Yahoo, then the frozen UW rows; ``source`` per row), in the
print shape ``rule2_guidance`` reads. The live card scores the same rows (#1977); it asked UW's ``/stock/{t}/earnings`` until 7 Dec 2026.
The record writes no return and no move; nothing here makes a network call. Runs inside the RC-Forecast-Outcomes
nightly, under its lock.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from revenuechaser.core import calendar, config, rawstore
from revenuechaser.module_earnings_radar.rules import rule2_guidance
from revenuechaser.rcdata import read as market_read

logger = logging.getLogger(__name__)

TABLE = "earnings_wide_record"
COMPONENT = "rule2_guidance"
#: Rows handed to ``score()`` per company: the newest by period end. ``score()`` keeps the newest 8 usable ones;
#: shortcut: 12 leaves room for 4 unusable rows (no estimate); raise it if a company ever has more in its last 12.
INPUT_ROWS = 12
#: How far ahead a calendar date is taken as the company's next report.
AHEAD_DAYS = 120
_R2_CONFIG = {k: getattr(config, k) for k in ("R2_MAX_WINDOW", "R2_RECENT_QUARTERS", "R2_SURPRISE_CLIP",
                                               "R2_EST_FLOOR", "R2_BEAT_MIN", "R2_BEAT_RATE_MIN", "R2_TREND_DELTA",
                                               "R2_CONSECUTIVE_MIN")}


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


#: A change of the rule's settings is a new version: the next run records every company again under it.
MODEL_VERSION = "w1:" + _sha(_R2_CONFIG)[:12]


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


def _next_reports(day: date) -> dict[str, date]:
    """``{cik: the first coming report date after day}`` from the calendar rows of ``earnings_event``."""
    out: dict[str, date] = {}
    for r in market_read.earnings_events(start=day + timedelta(days=1), end=day + timedelta(days=AHEAD_DAYS)):
        when = _day(r.get("report_date"))
        if r.get("confirmed") or when is None:
            continue
        cik = str(r.get("cik"))
        if cik not in out or when < out[cik]:
            out[cik] = when
    return out


def record_rows(day: date, *, run_id: str | None = None, frozen_at: float | None = None) -> list[dict]:
    """One row per company: its R2 input on ``day`` and the live ``score()`` of it."""
    by_cik: dict[str, list[dict]] = defaultdict(list)
    for r in market_read.earnings_reported():
        by_cik[str(r.get("cik"))].append(r)
    nexts = _next_reports(day)
    out = []
    for cik, rows in sorted(by_cik.items()):
        ticker = next((r["ticker"] for r in reversed(sorted(rows, key=lambda r: str(r.get("period_end"))))
                       if r.get("ticker")), None)
        if not ticker:
            continue
        inputs = inputs_of(rows, day)
        if not inputs:
            continue
        res = rule2_guidance.score(ticker, inputs)
        out.append({"ticker": ticker, "cik": cik, "component": COMPONENT, "model_version": MODEL_VERSION,
                    "input_sha256": _sha(inputs), "record_date": day, "expected_report_date": nexts.get(cik),
                    "score": res.score if res.available else None, "available": bool(res.available),
                    "metrics": res.raw_metrics or {}, "inputs": inputs,
                    "source": ",".join(sorted({str(i["source"]) for i in inputs if i.get("source")})) or None,
                    "run_id": run_id, "frozen_at": frozen_at})
    return out


def run(*, now: datetime | None = None, run_id: str | None = None, full: bool = False, write: bool = True) -> dict:
    """Record every company whose R2 input changed since its last row; returns a summary. ``full`` is accepted for
    the nightly CLI's shape and changes nothing: a row that exists is never rewritten."""
    now = (now or calendar.now_ny()).astimezone(calendar.NY)
    rows = record_rows(now.date(), run_id=run_id, frozen_at=now.timestamp())
    seen = {(r["cik"], r["input_sha256"]) for r in rawstore.query(
        f"SELECT cik, input_sha256 FROM {TABLE} WHERE component = ? AND model_version = ?",
        [COMPONENT, MODEL_VERSION], db="forecast")} if rows else set()
    new = [r for r in rows if (r["cik"], r["input_sha256"]) not in seen]
    written = rawstore.write_rows(TABLE, new) if write and new else 0
    res = {"companies": len(rows), "new": len(new), "written": written,
           "available": dict(Counter(bool(r["available"]) for r in new)), "dry_run": not write}
    logger.info("earnings wide record: %s", res)
    return res
