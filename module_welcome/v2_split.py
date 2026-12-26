"""What v2's Welcome reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0855_claude-a_v2-shell-welcome-settings-plan.md``): the header and the five cards of v1's page as data, in the
words ``report.py`` writes. Store reads only: no provider call, no write.
"""
from __future__ import annotations

import time

from revenuechaser.module_news import report as news
from revenuechaser.module_news.calendar import local_day
from revenuechaser.module_welcome import report


def _event(e: dict) -> dict:
    dots, words = news.dots_words(e.get("importance"))
    return {"t": news.hm(e["event_ts"]), "event": e["event"], "dots": dots, "dots_label": words}


def _calendar(now: float) -> dict:
    got = report.calendar_rows(now)
    if got is None:
        return {"empty": report.NO_NEWS_BOARD, "head": "", "highlight": None, "next": [], "ipo": "", "open": ""}
    hl, n = got["highlight"], len(got["events"])
    if not n:
        return {"empty": report.NO_EVENTS, "head": "", "highlight": None, "next": [], "ipo": got["ipo"], "open": report.OPEN_WEEK}
    forecast, prev = news.event_values(hl) if hl else ("", "")
    return {"empty": "", "head": f"{n} releases today", "ipo": got["ipo"], "next": [_event(e) for e in got["next"]], "open": report.OPEN_NEWS,
            "highlight": {**_event(hl), "forecast": forecast, "prev": prev} if hl else None}


def _earnings(now: float, watchlist: set[str]) -> dict:
    days, note = report.earnings_rows(now, watchlist)
    return {"empty": "" if any(got for _, got in days) else report.NO_EARNINGS, "note": note,
            "days": [{"title": title, "more": report.more_words(got),
                      "rows": [{"ticker": r["ticker"], "mine": r["ticker"] in watchlist, **report.earnings_words(r)}
                               for r in got[:report.EARNINGS_PER_DAY]]} for title, got in days]}


def _market() -> dict:
    tiles, empty = report.tile_rows()
    return {"tiles": [{**t, "spark_label": report.spark_label(t["spark"]) if len(t["spark"]) > 1 else ""} for t in tiles],
            "empty": empty, "note": report.NOT_LIVE}


def answer(watchlist: set[str], now: float | None = None) -> dict:
    now = time.time() if now is None else now
    files, head = report.fresh_rows(now)
    heads = [news._api_headline(r) for r in report.headline_rows(now)]
    return {
        "ok": True, "now": now, "title": report.long_date(local_day(now)), "sub": report.header_words(now), "sessions": report.sessions(now),
        "calendar": _calendar(now), "headlines": {"rows": heads, "empty": "" if heads else report.NO_HEADLINES},
        "earnings": _earnings(now, watchlist), "market": _market(),
        "files": {"head": head if files else "", "rows": files, "empty": "" if files else report.NO_RUNS},
        "foot": report.FOOT, "help": report.HELP_DAY,
    }
