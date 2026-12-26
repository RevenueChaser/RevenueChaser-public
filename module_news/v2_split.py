"""What v2's News screen reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0230_claude-a_v2-implied-probability-news-plan.md``): the rows and the words of v1's page (``report.py``) as
data. The screen then follows v1's own poll (``/api/news/headlines``). Store reads only: no provider call, no write.
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta

from revenuechaser.core.calendar import AMS
from revenuechaser.core.html_safe import plain
from revenuechaser.module_news import earnings, headlines, report
from revenuechaser.module_news.calendar import FDA_TYPE, local_day

#: v1's help also tells of the charts drawn from Unusual Whales' check of an option post. The check ended on 6 Dec 2026
#: and the page holds one day of posts, so neither page draws them, and v2 does not speak of them.
_CHARTS = (", with the session's 5-minute price", "next day's open-interest change")


def _dots(e: dict) -> dict:
    dots, words = report.dots_words(e.get("importance"))
    return {"dots": dots, "dots_label": words}


def _release(e: dict, now: float, hl_key) -> dict:
    forecast, prev = report.event_values(e)
    return {"day": local_day(e["event_ts"]).isoformat(), "t": report.hm(e["event_ts"]), "kind": report.kind_word(e),
            **_dots(e), "event": e["event"], "forecast": forecast, "prev": prev, "past": float(e["event_ts"]) < now,
            "highlight": (e["event_ts"], e["event"], e["type"]) == hl_key}


def _catalyst(e: dict, now: float) -> dict:
    d = local_day(e["event_ts"])
    indication, status = report.fda_values(e)
    return {"day": d.isoformat(), "t": report.fda_when(e), "dated": report.dated(e), **_dots(e), "event": e["event"],
            "sub": report.fda_sub(e), "indication": indication, "status": status, "past": d < local_day(now)}


def _earnings(now: float) -> dict:
    rows, mark = earnings.stored(now)
    words = report.earnings_words(rows, mark, now)
    for day in words["days"]:
        day["rows"] = [{"ticker": str(r["ticker"]).upper(), "company": r.get("company") or r["ticker"],
                        "when": report.when_words(r.get("report_time"))[0]} for r in day["rows"]]
    return {**words, "names": len(rows), "empty_day": report.NO_EARNINGS_DAY}


def _calendar(events: list[dict], undated: list[dict], now: float, hl_key) -> dict:
    econ = [e for e in events if str(e.get("type") or "") != FDA_TYPE]
    fda = [e for e in events if str(e.get("type") or "") == FDA_TYPE]
    return {
        "week": [{"day": d.isoformat(), "wd": report.WEEKDAYS[d.weekday()][:3], "dn": d.day, "label": report.day_label(d),
                  "econ": n_econ, "fda": n_fda} for d, (n_econ, n_fda) in report.strip_counts(events, now).items()],
        "econ": {"rows": [_release(e, now, hl_key) for e in econ], "next": report.next_release(events, now),
                 "none_left": report.NO_RELEASE, "empty": report.NO_ECON_DAY},
        "fda": {"rows": [_catalyst(e, now) for e in fda], "next": report.next_fda(fda, now),
                "none_left": report.NO_FDA_DAY, "empty": report.NO_FDA_ON_DAY, "later": report.LATER,
                "undated": [_catalyst(e, now) for e in undated]},
        "earnings": _earnings(now),
        "ipo": {**report.ipo_words(report.ipo_rows(), now), "shown": report.IPO_SHOWN},
    }


def _highlight(hl: dict | None) -> dict | None:
    if not hl:
        return None
    forecast, prev = report.event_values(hl)
    return {"event": hl["event"], "at": f'{report.hm(hl["event_ts"])} Amsterdam', **_dots(hl), "forecast": forecast,
            "prev": prev, "text": hl.get("text") or ""}


def _lanes(heads: list[dict]) -> dict:
    fresh = headlines.lane_freshness()
    out = {}
    for key, (title, empty) in report._LANES.items():
        mine = report.lane_rows(heads, key)
        sent = report._sentiments(mine)
        out[key] = {"title": f"{title} · last {report.HEADLINE_HOURS} h", "empty": empty, "fresh_at": fresh.get(key),
                    "rows": [report._api_headline(r, sent.get(r["headline_id"])) for r in mine]}
    return out


def help_paragraphs() -> list[str]:
    """v1's help without its last paragraph (Fetch and Refresh: v2 has one press) and without the charts."""
    text = report.HELP_BODY
    start, end = _CHARTS
    if start in text:
        before, rest = text.split(start, 1)
        text = before + rest.split(end, 1)[1]
    return [plain(p) for p in text.split("</p>") if plain(p)][:-1]


def _turns_at(econ_next: dict | None, today: date) -> float:
    """When this answer stops being true by itself: at the release it counts down to, else at midnight."""
    midnight = datetime.combine(today + timedelta(days=1), datetime.min.time(), AMS).timestamp()
    return min(econ_next["ts"], midnight) if econ_next else midnight


def answer(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    events, undated, hl, heads, stamp = report._load(now)
    today = local_day(now)
    hl_key = (hl["event_ts"], hl["event"], hl["type"]) if hl else None
    calendar = _calendar(events, undated, now, hl_key)
    return {
        "ok": True, "now": now, "turns_at": _turns_at(calendar["econ"]["next"], today), "eyebrow": report.EYEBROW, "today": today.isoformat(), "title": report.long_date(today),
        "sub": f"{report.WEEKDAYS[today.weekday()]} · {report.counted(events, now)}", "updated": report.updated(stamp),
        "stamp": stamp,
        # Where the poll goes on from: the newest write among the headlines sent here.
        "since": max((float(h["run_at"]) for h in heads if h.get("run_at") is not None), default=now),
        "limit": report.HEADLINE_LIMIT, "health": list(headlines.lane_health().values()),
        "calendar": calendar, "highlight": _highlight(hl),
        "no_highlight": report.NO_HIGHLIGHT, "lanes": _lanes(heads), "foot": report.FOOT, "help": help_paragraphs(),
    }


def picker() -> dict:
    """The names of the "News for one stock" box. Apart from :func:`answer`: it is far larger and changes once a day."""
    return {"ok": True, "names": report._picker()}
