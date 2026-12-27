"""This week's earnings days of the names on avo's watch lists (#886; this week since avo's choice B, 7 Dec 2026).

The board's third calendar tab. avo's answers of 20 Nov 2026 ("Olur", yes to all four): the names come from the
**News watch lists** (``module_news/headlines.LISTS``: avo's own lists, the stock picks, the News list), the days
come from the **Alpha Vantage earnings calendar** the builder already serves (``fundamentals.earnings_event``).
The pass first ran every Sunday at 09:00 Amsterdam; since 7 Dec 2026 every hourly News Fetch runs it too, and the
tab shows the running week Monday to Friday, the coming one at the weekend (:func:`week`).

Store-only: no provider call. One ``news_earnings`` row a name, kept for one week at a time — each pass writes the
tab's week and drops every other week, so the table is the week the board shows and nothing else.
The refresh time itself travels in ``news_meta`` under ``earnings_refresh``, which is the "last refresh" line on
the page: without it a stale tab cannot be told from a quiet week.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta

from revenuechaser.core import earnings_dates, rawstore
from revenuechaser.module_news import store_reads
from revenuechaser.module_news.calendar import META, local_day
from revenuechaser.rcdata import read

# The table name is the board's reader's (``module_news/store_reads.py``, #217); the write below stays here,
# with the code that produces the rows.
TABLE = store_reads.EARNINGS
#: ``news_meta`` key holding the epoch second of the last pass (the page's "last refresh" line).
MARK_KEY = "earnings_refresh"
#: The days the tab shows: Monday to Friday. US companies do not report at the weekend, and avo's mock has five
#: headings; a Saturday row would still be stored, it simply has no day to stand under.
TRADING_DAYS = 5


def week(now: float | None = None) -> tuple[date, date]:
    """The Monday and Friday of the week the tab shows, Amsterdam: this week from Monday to Friday, and the coming
    week on Saturday and Sunday (avo 7 Dec 2026, choice B: "this week"; before it, a weekday showed the week after,
    and the hourly News Fetch moved the tab to next week every Monday morning). So the Sunday 09:00 pass still
    writes the week starting tomorrow, and a weekday Fetch keeps the week that is running."""
    today = local_day(time.time() if now is None else now)
    monday = today - timedelta(days=today.weekday())
    if today.weekday() >= TRADING_DAYS:
        monday += timedelta(days=7)
    return monday, monday + timedelta(days=TRADING_DAYS - 1)


def is_this_week(now: float | None = None) -> bool:
    """True from Monday to Friday, when the tab shows the running week; False at the weekend (the coming one)."""
    return local_day(time.time() if now is None else now).weekday() < TRADING_DAYS


def _names() -> set[str] | None:
    """The watch-list names, the same lists the per-ticker headlines read. A list that cannot be read is logged
    and left out, so one bad list never empties the tab; None when **no** list could be read, so the pass keeps
    the stored week instead of replacing it with nothing (BC-NEWS-F3)."""
    from revenuechaser.module_news import headlines
    out: set[str] = set()
    failed = 0
    for feeds in headlines.LISTS:
        try:
            out.update(read.job_list(feeds))
        except read.JobListUnreadable as e:
            failed += 1
            logging.getLogger(__name__).warning("watch lists %r not read: %s", feeds or "own", e)
    return None if headlines.LISTS and failed == len(headlines.LISTS) else out


def _better(new: dict, old: dict) -> bool:
    """Which of two rows for one name stands: a confirmed report beats a calendar guess, then the one the source
    saw most recently, then the earlier day."""
    return (bool(new.get("confirmed")), str(new.get("source_as_of") or ""), str(old.get("report_date") or "")) > (
        bool(old.get("confirmed")), str(old.get("source_as_of") or ""), str(new.get("report_date") or ""))


def rows(now: float | None = None) -> list[dict] | None:
    """The watch-list names reporting in the tab's week, one row a name, by day then name. Reads the market store
    only. None when the names or their companies could not be read: not an empty week (BC-NEWS-F3)."""
    monday, friday = week(now)
    names = _names()
    if not names:
        return [] if names is not None else None
    company = {c["cik"]: c for c in read.fundamental_companies(names) if c.get("cik")}
    if not company:
        return None                                 # names held, no company read: the store, not the week, is empty
    best: dict[str, dict] = {}
    events = read.earnings_events(start=monday, end=friday + timedelta(days=28))      # only the rows show a calendar's newest snapshot
    gone = {id(r) for r, _ in earnings_dates.superseded_rows(events, local_day(time.time() if now is None else now))}
    for e in events:
        c = company.get(e.get("cik"))
        if c is None or id(e) in gone or day_of(e) > friday:
            continue
        ticker = str(c.get("ticker") or e.get("ticker") or "").upper()
        if not ticker or (ticker in best and not _better(e, best[ticker])):
            continue
        best[ticker] = {**e, "ticker": ticker, "company": c.get("name")}
    return sorted(best.values(), key=lambda r: (str(r["report_date"]), r["ticker"]))


def build(now: float | None = None, run_id: str | None = None) -> dict:
    """One pass (hourly with News Fetch, and Sunday 09:00): the shown week's rows replace the table, and the mark moves. Returns ``week_start`` and the
    number of names written."""
    now = time.time() if now is None else now
    run_id = run_id or f"news-earnings-{int(now)}"
    monday, _friday = week(now)
    found = rows(now)
    if found is None:                               # unreadable lists or store: keep the stored week and its mark
        return {"week_start": monday.isoformat(), "names": 0, "kept": True}
    # The board file is made on its first write, so a DELETE on a store nobody has written to yet would
    # fail on a table that is not there. Ensure it, then empty it: one week at a time, never a second
    # week's leftovers.
    rawstore.ensure_table(TABLE)
    rawstore.execute(f"DELETE FROM {TABLE}", db="news")
    rawstore.write_rows(TABLE, [{
        "week_start": monday.isoformat(), "ticker": r["ticker"], "company": r.get("company"),
        "report_date": str(r["report_date"])[:10], "report_time": r.get("report_time"),
        "confirmed": bool(r.get("confirmed")), "source": r.get("source"), "run_id": run_id, "run_at": now,
    } for r in found])
    rawstore.write_rows(META, [{"key": MARK_KEY, "value": repr(float(now)), "run_at": now}])
    return {"week_start": monday.isoformat(), "names": len(found)}


def stored(now: float | None = None) -> tuple[list[dict], float | None]:
    """What the board shows: the stored rows of the shown week, and when the pass last ran. A table holding another
    week (the pass has not run since the week turned) answers no rows, so the tab says the week is not built
    rather than showing last week's days."""
    monday, _friday = week(now)
    got = store_reads.earnings_week(monday.isoformat())
    mark = store_reads.meta_value(MARK_KEY)
    try:
        at = None if mark is None else float(mark)
    except (TypeError, ValueError):
        at = None
    return got, at


def day_of(row: dict) -> date:
    """The row's report day as a date, whatever the store hands back (a ``date`` or its ISO text)."""
    value = row["report_date"]
    return value if isinstance(value, date) and not isinstance(value, datetime) else date.fromisoformat(
        str(value)[:10])
