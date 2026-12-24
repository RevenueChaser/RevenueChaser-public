"""An invented Tuesday of the Welcome page, 10 Nov 2026 09:00 Amsterdam. ``v2/web/src/today/today.sample.json`` is what
:func:`answer` gives for it, and the web's and the phone's tests are drawn from that file. No name, price or headline is real."""
from __future__ import annotations

import json
from datetime import date, datetime

from revenuechaser.core import rawstore
from revenuechaser.module_news import calendar as cal

NOW = datetime(2026, 11, 10, 9, 0, tzinfo=cal.AMS).timestamp()
MINE = {"ZQAF", "ZQBB"}
_RUN = {"run_id": "t", "run_at": NOW}


def _at(hour: int, minute: int = 0) -> float:
    return datetime(2026, 11, 10, hour, minute, tzinfo=cal.AMS).timestamp()


def news() -> None:
    releases = [(_at(14, 30), "CPI, Y/Y%", 3, "3.6%", "3.7%"), (_at(16), "Fed Governor Invented speaks at the Example Forum", 2, None, None),
                (_at(19), "Wholesale inventories", 1, None, None), (_at(20), "Treasury budget", 1, None, None), (_at(8), "Early release", 1, None, None)]
    rawstore.write_rows("news_events", [
        {"event_ts": t, "event": e, "type": "report", "importance": i, "forecast": f, "prev": p, "reported_period": None,
         "first_seen": 1.0, "last_seen": 1.0, "retired_at": None, **_RUN} for t, e, i, f, p in releases])
    rawstore.write_rows("news_highlight", [{
        "session_date": "2026-11-10", "event_ts": _at(14, 30), "event": "CPI, Y/Y%", "type": "report", "importance": 3,
        "forecast": "3.6%", "prev": "3.7%", "text": "Consumer prices.", "text_source": "template", **_RUN}])
    rawstore.write_rows("news_headlines", [
        {"headline_id": f"ibkr:{i}", "provider": "ibkr", "published_at": NOW - i * 1260, "headline": text, "source": "Invented Wire",
         "tickers": json.dumps(tickers), "url": url, "fetched_at": NOW, "run_id": "t", "run_at": NOW - i}
        for i, (text, tickers, url) in enumerate([
            ("Zentara Quill raises its full-year outlook & names a new finance chief", ["ZQAF"], "https://example.com/a"),
            ("Boreal Quarry and Cinder Quay agree on a supply deal <update>", ["ZQBB", "ZQCQ"], None), ("A fourth story", [], None)], start=1)] + [
        # An X post between the first two: no provider's own words, and the check's badge.
        {"headline_id": "x:1", "provider": "x-follow", "published_at": NOW - 1800, "headline": "An invented level holds before the inflation report",
         "source": "@invented", "tickers": json.dumps(["ZQCQ"]), "url": "https://x.com/invented/status/1", "kind": "level", "fetched_at": NOW, "run_id": "t", "run_at": NOW - 2}])


def ipos() -> list[dict]:
    day = date(2026, 11, 10)
    return [{"name": n, "ipo_date": d, "ipo_status": s} for n, d, s in (
        ("Invented Listing One", day, "expected"), ("Invented Listing Two", date(2026, 11, 6), "priced"), ("Invented Listing Three", date(2026, 11, 20), "expected"))]


def board() -> None:
    first, second = date(2026, 11, 10), date(2026, 11, 11)
    names = [(first, f"ZQA{c}", "premarket" if i % 2 else "afterhours", f"Invented {c} Works", round(0.031 + i * 0.0125, 4)) for i, c in enumerate("ABCDEFGHIJ")]
    # Two full days, which is the tallest the card gets.
    names += [(second, "ZQBA", "unknown", None, None), (second, "ZQBB", "premarket", "Boreal Quarry", 0.0815)]
    names += [(second, f"ZQB{c}", "afterhours", f"Invented {c} Holdings", 0.05) for c in "CDEFGHIJ"]
    rawstore.write_rows("welcome_earnings", [
        {"earnings_date": d, "ticker": t, "report_session": s, "full_name": n, "expected_move_perc": m, "report_time": s, "source_session": date(2026, 11, 9),
         "first_seen": NOW - 3600, "last_seen": NOW, "retired_at": None, **_RUN} for d, t, s, n, m in names])
    closes = (("SPX", 6012.5, 38.25, [5900 + i * 6 for i in range(19)] + [6012.5]), ("VIX", 17.42, 0.61, [16 + i % 4 * 0.4 for i in range(19)] + [17.42]),
              ("US10Y", 4.05, -0.002, [4.1 - i * 0.002 for i in range(19)] + [4.05]), ("MOVE", 71.3, -2.4, [75 - i * 0.2 for i in range(19)] + [71.3]))
    rawstore.write_rows("welcome_snapshot", [
        {"series": s, "session_date": date(2026, 11, 9), "close": c, "prev_close": c - d, "change": d, "change_pct": round(d / (c - d), 6),
         "spark": json.dumps([round(x, 4) for x in line]), **_RUN} for s, c, d, line in closes])
    ok = {"last_status": "ok", "last_ok_at": NOW - 5400, "last_finished_at": NOW - 5400, "last_failed_at": None, "last_error": None}
    old = NOW - 9 * 86400
    rawstore.write_rows("welcome_freshness", [
        {**ok, **over, "job": job, **_RUN} for job, over in (
            ("spine", {}), ("prices", {"last_finished_at": NOW - 600, "last_ok_at": NOW - 600, "last_failed_at": NOW - 7200}),
            ("options", {"last_status": "error", "last_failed_at": NOW - 5400, "last_error": "HTTP 503 from the provider"}),
            ("ownership", {"last_finished_at": old, "last_ok_at": old}))])


def answers(v2_split) -> dict:
    """The sample file: the stored day, then a store that holds nothing yet. ``ipo_rows`` is the caller's to stand in."""
    none = v2_split.answer(set(), NOW)
    news()
    board()
    return {"day": v2_split.answer(MINE, NOW), "none": none}
