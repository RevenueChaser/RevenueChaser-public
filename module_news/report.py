"""The News board page (plan §6, mock ``News.dc.html``): today's US economic calendar, this week, the day's highlight
and the market headlines, times in Europe/Amsterdam.

Store-only: it reads ``boards/news.duckdb`` and never fetches. Event names stay as the provider serves them; the board's
own words are English (avo, 19 Nov 2026: every word the boards show is English). Phone first: one column under 900 px,
44 px touch targets, light and dark from the shell's theme.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from revenuechaser.core import econ_importance
from revenuechaser.core import universe
from revenuechaser.core.config import OUTPUT_DIR
from revenuechaser.core.html_safe import esc
from revenuechaser.core.html_safe import script_json
from revenuechaser.core.reporting_common import (FILTERS_CSS, FILTERS_JS, THEME_CSS, THEME_JS, combobox_html, help_html,
                                                 provider_health_html, watchlist_html, write_artifact)
from revenuechaser.module_news.calendar import AMS, FDA_TYPE, local_day, served_value
from revenuechaser.module_news import call_card, earnings, headlines, store_reads, x_check
from revenuechaser.module_news.x_lane import X_PROVIDERS

FILENAME = "news_latest.html"
WEEK_DAYS = 7
HEADLINE_HOURS = 24
HEADLINE_LIMIT = 30

#: ``target_precision`` of an FDA catalyst UW gives a real day for; anything else is a window (#807).
DAY_PRECISION = "day"
#: At most this many FDA catalysts with no day of their own stand in the "Later, no day yet" group (#808).
UNDATED_LIMIT = 40
#: How far back the undated group is read: a window that is still open can have begun up to a year ago (a
#: ``2026-Q4`` catalyst resolves to 1 October), so the rows are read wide and ``window_open`` cuts them.
UNDATED_LOOKBACK_DAYS = 370
#: How long an FDA window lasts from its first day, by precision: a month one, a quarter three months, a half year and "mid"
#: six, "late" the last quarter of the year.
_WINDOW_MONTHS = {"month": 1, "quarter": 3, "half": 6, "mid": 6, "late": 3}
#: How the tail of UW's target text reads on the board: ``2027-MID`` -> ``Mid 2027``, ``2027-Q2`` -> ``Q2 2027``.
_WINDOW_WORD = {"MID": "Mid", "LATE": "Late"}
#: An indication or a description is UW's free text; the row shows this much of it.
INDICATION_CHARS = 72

#: The IPO tab (#1855): how many days back a priced or filed listing stays, and the rows a group shows unfolded.
IPO_DAYS = 30
IPO_SHOWN = 8
IPO_WEEK_DAYS = 7

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_KIND = {"report": "Data", "fed-speaker": "Fed", "fomc": "FOMC"}
_LEVEL = {3: "high", 2: "medium", 1: "low"}


def hm(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), AMS).strftime("%H:%M")


def long_date(d) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def day_label(d) -> str:
    return f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def week_days(now: float) -> list[date]:
    """The seven days of the Amsterdam week today falls in, Monday first (#808's week strip)."""
    today = local_day(now)
    monday = today - timedelta(days=today.weekday())
    return [monday + timedelta(days=i) for i in range(WEEK_DAYS)]


def dated(e: dict) -> bool:
    """True when UW gave this catalyst a real day; false for a quarter, a half year, "mid" or "late" (#807)."""
    return str(e.get("target_precision") or DAY_PRECISION).lower() == DAY_PRECISION


def window_open(e: dict, today: date) -> bool:
    """True while an undated catalyst's window has not ended: its first day plus the precision's length."""
    months = _WINDOW_MONTHS.get(str(e.get("target_precision") or "").lower(), 0)
    d = local_day(e["event_ts"])
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1) > today


def window_label(text) -> str:
    """UW's own target text as the board writes it: ``2027-Q2`` -> ``Q2 2027``, ``2027-LATE`` -> ``Late 2027``."""
    raw = str(text or "").strip()
    year, _, part = raw.partition("-")
    if not part or not year.isdigit():
        return raw or "No date"
    part = part.upper()
    return f"{_WINDOW_WORD.get(part, part)} {year}"


def _load(now: float) -> tuple[list[dict], list[dict], dict | None, list[dict], float | None]:
    days = week_days(now)
    start = datetime(days[0].year, days[0].month, days[0].day, tzinfo=AMS)
    end = start + timedelta(days=WEEK_DAYS)
    today = local_day(now)
    # The FDA catalysts UW gives no day for (a quarter, a half year, "late"): they belong to no day of the strip,
    # so they stand in their own group under the FDA tab and are read outside the week's window (#808). One whose
    # window starts this week (1 Jan, 1 Apr, ...) is left out of the strip and the day lists too (BC-NEWS-F1).
    events = [e for e in store_reads.live_events_in_window(start.timestamp(), end.timestamp()) if dated(e)]
    # Every live undated row is read and the expired windows dropped before the cap, so they cannot crowd out the
    # open ones (BC-NEWS-F4).
    undated = [e for e in store_reads.live_fda_outside_a_day(
        DAY_PRECISION, (start - timedelta(days=UNDATED_LOOKBACK_DAYS)).timestamp())
        if window_open(e, today)][:UNDATED_LIMIT]
    hl = store_reads.highlight(today.isoformat())
    heads = store_reads.headlines_by_lane(now - HEADLINE_HOURS * 3600, HEADLINE_LIMIT)
    # The page's "updated" time is its newest write: the calendar's, or the 5-minute headline pass's.
    stamps = [float(t) for t in [store_reads.newest_event_run_at()] + [h.get("run_at") for h in heads]
              if t is not None]
    return events, undated, hl, heads, (max(stamps) if stamps else None)


def dots_words(level) -> tuple[str, str]:
    """An importance as its three dots and the words for them."""
    n = int(level or 1)
    return econ_importance.dots(n), f'{_LEVEL.get(n, "low")} importance'


def dots_html(level) -> str:
    dots, words = dots_words(level)
    return f'<span class="dots" title="{words}" aria-label="{words}">{dots}</span>'


def event_values(e: dict) -> tuple[str, str]:
    """The forecast and the previous value of a release as the board writes them."""
    return served_value(e.get("forecast")) or "–", served_value(e.get("prev")) or "–"


def vals_html(e: dict) -> str:
    fc, prev = event_values(e)
    return (f'<div class="vals"><span>Forecast <b>{esc(fc)}</b></span>'
            f'<span>Previous <b>{esc(prev)}</b></span></div>')


def kind_word(e: dict) -> str:
    return _KIND.get(str(e.get("type") or "").lower(), "Data")


def _day_attrs(e: dict, today: date) -> str:
    """What the week strip filters a row by: its own Amsterdam day, hidden unless that day is the pressed one."""
    d = local_day(e["event_ts"])
    return f' data-day="{d.isoformat()}"' + ("" if d == today else " hidden")


def _row(e: dict, now: float, hl_key) -> str:
    key = (e["event_ts"], e["event"], e["type"])
    cls = "ev hl" if key == hl_key else "ev"
    past = ' data-past="1"' if float(e["event_ts"]) < now else ""
    return (f'<li class="{cls}"{past}{_day_attrs(e, local_day(now))}>'
            f'<span class="t">{hm(e["event_ts"])}</span>'
            f'<div class="nm"><span class="kind">{kind_word(e)}</span> {dots_html(e.get("importance"))}'
            f'<div class="name">{esc(e["event"])}</div></div>{vals_html(e)}</li>')


def _clip(value, chars: int = INDICATION_CHARS) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= chars else text[:chars - 1].rstrip() + "…"


def fda_values(e: dict) -> tuple[str, str]:
    """An FDA row's two columns: what the drug is for, and where the application stands (#808's approved mock)."""
    return _clip(e.get("indication")) or "–", str(e.get("status") or "–")


def fda_vals_html(e: dict) -> str:
    indication, status = fda_values(e)
    return (f'<div class="vals"><span>Indication <b>{esc(indication)}</b></span>'
            f'<span>Status <b>{esc(status)}</b></span></div>')


def fda_sub(e: dict) -> str:
    """The small line under the name: the source's own target words when it is not a day, and the outcome once there
    is one."""
    parts = []
    if not dated(e) and e.get("target_text"):
        parts.append(f'The source gives this one as {e["target_text"]}, not a day')
    if e.get("outcome"):
        parts.append(f'Outcome: {_clip(e["outcome"])}')
    return " · ".join(parts)


def fda_when(e: dict) -> str:
    """The day a catalyst has as ``20 Nov``, or the window it has instead in its own words."""
    d = local_day(e["event_ts"])
    return f"{d.day} {MONTHS[d.month - 1][:3]}" if dated(e) else window_label(e.get("target_text"))


def _fda_row(e: dict, now: float, strip: bool = True) -> str:
    """One FDA catalyst. A day it really has stands as ``20 Nov``; a window stands as its own words with a
    "no day yet" chip, so a quarter is never read as a day (#807, #808)."""
    today, d = local_day(now), local_day(e["event_ts"])
    t = f'<span class="t{"" if dated(e) else " na"}">{esc(fda_when(e))}</span>'
    chip = "" if dated(e) else ' <span class="pchip">no day yet</span>'
    sub = f'<div class="sub">{esc(fda_sub(e))}</div>' if fda_sub(e) else ""
    past = ' data-past="1"' if d < today else ""
    return (f'<li class="ev"{past}{_day_attrs(e, today) if strip else ""}>{t}'
            f'<div class="nm"><span class="kind">FDA</span> {dots_html(e.get("importance"))}{chip}'
            f'<div class="name">{esc(e["event"])}</div>{sub}</div>{fda_vals_html(e)}</li>')


def strip_counts(events: list[dict], now: float) -> dict[date, list[int]]:
    """The week's seven days, Monday first, each with its number of releases and of FDA catalysts."""
    counts = {d: [0, 0] for d in week_days(now)}
    for e in events:
        row = counts.get(local_day(e["event_ts"]))
        if row is not None:
            row[1 if str(e.get("type") or "") == FDA_TYPE else 0] += 1
    return counts


def _strip(events: list[dict], now: float) -> str:
    """The week strip: each day with its two counts, today marked. Pressing a day filters both lists to it; without
    JavaScript the page stands on today (#808)."""
    today, out = local_day(now), []
    for d, (n_econ, n_fda) in strip_counts(events, now).items():
        cls = "wkd" + (" today" if d == today else "") + ("" if n_econ or n_fda else " empty")
        body = ((f'<i class="e">{n_econ}</i>' if n_econ else "") + (f'<i class="f">{n_fda}</i>' if n_fda else "")
                ) or "<i>&middot;</i>"
        out.append(f'<button type="button" class="{cls}" data-day="{d.isoformat()}" onclick="newsDay(this)" '
                   f'aria-pressed="{"true" if d == today else "false"}" '
                   f'aria-label="{day_label(d)}: {n_econ} releases, {n_fda} FDA catalysts">'
                   f'<span class="wd">{WEEKDAYS[d.weekday()][:3]}</span><span class="dn">{d.day}</span>'
                   f'<span class="cnt">{body}</span></button>')
    return '<div class="wk" role="group" aria-label="This week">' + "".join(out) + "</div>"


#: How UW's and Alpha Vantage's own words for the time of a report read on the board (#886).
_WHEN = {"pre-market": ("Before open", "bmo"), "premarket": ("Before open", "bmo"), "bmo": ("Before open", "bmo"),
         "post-market": ("After close", "amc"), "afterhours": ("After close", "amc"), "amc": ("After close", "amc")}


def when_words(value) -> tuple[str, str]:
    """The report's time of day and its class: before the open, after the close, or that it is not published."""
    return _WHEN.get(str(value or "").strip().lower(), ("Time not published", ""))


def when_html(value) -> str:
    text, cls = when_words(value)
    return f'<span class="when {cls}">{text}</span>' if cls else f'<span class="when">{text}</span>'


def _earnings_row(r: dict) -> str:
    return (f'<li class="er"><span class="sym">{esc(str(r["ticker"]).upper())}</span>'
            f'<div><div class="co">{esc(r.get("company") or r["ticker"])}</div></div>'
            f'{when_html(r.get("report_time"))}</li>')


def earnings_words(rows: list[dict], mark: float | None, now: float) -> dict:
    """The tab week's reports of the watch-list names, Monday to Friday (#886, the mock avo approved 20 Nov 2026;
    the running week on weekdays since avo's choice B, 7 Dec 2026, the coming one at the weekend).

    An empty week and an empty watch list are not the same answer, so each says its own thing; the note carries
    the day the pass last ran, because a tab that is simply stale must not read as a quiet week.
    """
    monday, friday = earnings.week(now)
    which = "This week" if earnings.is_this_week(now) else "Next week"
    span = (f"{monday.day}–{friday.day} {MONTHS[friday.month - 1]}" if monday.month == friday.month
            else f"{monday.day} {MONTHS[monday.month - 1]} – {friday.day} {MONTHS[friday.month - 1]}")
    refreshed = (f"last refresh {day_label(local_day(mark))} {hm(mark)}" if mark
                 else "not built yet; no News Fetch has run")
    days = [(monday + timedelta(days=i), [r for r in rows if earnings.day_of(r) == monday + timedelta(days=i)])
            for i in range(earnings.TRADING_DAYS)]
    return {"title": f"{which} · {span}",
            "count": f'{len(rows)} name{"" if len(rows) == 1 else "s"} from your watch lists',
            "note": f"Your watch lists only · refreshed with every News Fetch · {refreshed}",
            "empty": "" if rows else (f"No watch-list name reports {which.lower()}. If your watch lists are empty, add "
                                      "a name on any board to see its report day here."),
            "days": [{"label": day_label(day), "rows": mine,
                      "count": f'{len(mine)} name{"" if len(mine) == 1 else "s"}' if mine else "—"}
                     for day, mine in days] if rows else []}


NO_EARNINGS_DAY = "No watch-list name reports on this day."


def _earnings(rows: list[dict], mark: float | None, now: float) -> str:
    w = earnings_words(rows, mark, now)
    head = (f'<div class="erh" style="margin-top:0"><h3>{w["title"]}</h3><span class="n">{w["count"]}</span></div>'
            f'<p class="note">{w["note"]}</p>')
    if w["empty"]:
        return head + f'<p class="empty">{w["empty"]}</p>'
    return head + "".join(
        f'<div class="erh"><h3>{d["label"]}</h3><span class="n">{d["count"]}</span></div>'
        + (f'<ul class="list">{"".join(_earnings_row(r) for r in d["rows"])}</ul>' if d["rows"]
           else f'<p class="empty">{NO_EARNINGS_DAY}</p>') for d in w["days"])


def _cd(label: str, body: str) -> str:
    return f'<p class="cd" id="cd-{label}">{body}</p>'


NO_RELEASE = "No release left this week."
NO_FDA_DAY = "No FDA catalyst with a day of its own left this week."


def next_release(events: list[dict], now: float) -> dict | None:
    """The next release still to come this week, for the clock the page counts down (#808's approved mock)."""
    nxt = next((e for e in events if str(e.get("type") or "") != FDA_TYPE and float(e["event_ts"]) > now), None)
    if not nxt:
        return None
    d = local_day(nxt["event_ts"])
    day = "" if d == local_day(now) else f"{day_label(d)} "           # the day when it is not today (#2383)
    return {"ts": float(nxt["event_ts"]), "event": nxt["event"], "when": f'{day}{hm(nxt["event_ts"])}'}


def _econ_cd(events: list[dict], now: float) -> str:
    nxt = next_release(events, now)
    if not nxt:
        return _cd("econ", NO_RELEASE)
    return _cd("econ", f'Coming in <b data-ts="{nxt["ts"]:.0f}">{_hms(nxt["ts"] - now)}</b> · '
                       f'<span class="nm2">{esc(nxt["event"])}</span> {nxt["when"]}')


def next_fda(rows: list[dict], now: float) -> dict | None:
    """The next FDA catalyst with a day of its own. A catalyst has a date and no time, so there is no clock: today
    says so, a later day says how many days away it is."""
    today = local_day(now)
    nxt = next((e for e in rows if dated(e) and local_day(e["event_ts"]) >= today), None)
    if not nxt:
        return None
    d = local_day(nxt["event_ts"])
    days = (d - today).days
    return {"clock": "—" if days == 0 else f"{days} day{'s' if days != 1 else ''}", "event": nxt["event"],
            "when": "today, no time published" if days == 0 else day_label(d)}


def _fda_cd(rows: list[dict], now: float) -> str:
    nxt = next_fda(rows, now)
    if not nxt:
        return _cd("fda", NO_FDA_DAY)
    return _cd("fda", f'Coming in <b>{nxt["clock"]}</b> · <span class="nm2">{esc(nxt["event"])}</span> {nxt["when"]}')


def ipo_rows() -> list[dict]:
    """The newest IPO calendar the market store serves (``market.ipo_calendar``, #1855), read when the page is
    drawn. The newest snapshot is the whole list, so a listing the source dropped is gone with no retire step and
    nothing is copied into the board's file. A name here is the calendar's own text, never a spine ticker."""
    from revenuechaser.rcdata import read
    try:
        return read.ipo_calendar() or []
    except Exception:  # noqa: BLE001 - a page must render; the tab then says it has no calendar
        logging.getLogger(__name__).warning("the IPO calendar could not be read", exc_info=True)
        return []


def ipo_groups(rows: list[dict], today: date) -> dict[str, list[dict]]:
    """The listings of the last :data:`IPO_DAYS` days and every later one, by the source's status, newest first."""
    since = today - timedelta(days=IPO_DAYS)
    recent = sorted((r for r in rows if r.get("ipo_date") and r["ipo_date"] >= since),
                    key=lambda r: (r["ipo_date"], str(r.get("name"))), reverse=True)
    return {status: [r for r in recent if r.get("ipo_status") == status]
            for status in ("expected", "priced", "filed", "withdrawn")}


def _usd(value) -> str:
    """A deal's size in short: ``$81.3B``, ``$172.5M``, ``$80M``."""
    if not value:                                    # the source gives no size for some listings, or 0
        return "–"
    v = float(value)
    for cut, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(v) >= cut:
            return f"${v / cut:.1f}".removesuffix(".0") + unit
    return f"${v:.0f}"


def _ipo_words(r: dict, today: date) -> dict:
    d = r["ipo_date"]
    late = "date passed, not priced yet" if r.get("ipo_status") == "expected" and d < today else ""
    return {"t": f"{d.day} {MONTHS[d.month - 1][:3]}", "name": str(r.get("name") or ""),
            "sub": " · ".join(str(x) for x in (r.get("calendar_symbol"), r.get("exchange"), late) if x),
            "price": str(r.get("price_text") or "–"), "deal": _usd(r.get("total_value"))}


def ipo_words(rows: list[dict], now: float) -> dict:
    """The IPO tab: its groups, its count (expected and priced) and its note. It stands by its own 30 days, as the
    Earnings tab stands by its own week: the week strip does not filter it, because a listing day is often weeks away
    or past."""
    if not rows:
        return {"count": 0, "groups": [], "empty": "No IPO calendar yet.", "note": ""}
    today = local_day(now)
    groups, out = ipo_groups(rows, today), []
    for status, title in (("expected", "Expected"), ("priced", f"Priced, last {IPO_DAYS} days"),
                          ("filed", f"Filed, last {IPO_DAYS} days")):
        # What is expected reads soonest first, so the fold hides the far ones; what happened, newest first.
        items = [_ipo_words(r, today) for r in (groups[status][::-1] if status == "expected" else groups[status])]
        if items:
            out.append({"title": f"{title} · {len(items)}", "rows": items})
    as_of = max(r["snapshot_date"] for r in rows)
    return {"count": len(groups["expected"]) + len(groups["priced"]), "groups": out,
            "empty": "" if out else f"No IPO in the last {IPO_DAYS} days.",
            "note": f'{len(groups["withdrawn"])} withdrawn not shown · as of {as_of.day} {MONTHS[as_of.month - 1][:3]}'}


def _ipo_row(w: dict) -> str:
    return (f'<li class="ev"><span class="t">{w["t"]}</span>'
            f'<div class="nm"><span class="kind">IPO</span><div class="name">{esc(w["name"])}</div>'
            + (f'<div class="sub">{esc(w["sub"])}</div>' if w["sub"] else "") +
            f'</div><div class="vals"><span>Price <b>{esc(w["price"])}</b></span>'
            f'<span>Deal <b>{esc(w["deal"])}</b></span></div></li>')


def _ipo_panel(w: dict) -> str:
    out = []
    for g in w["groups"]:
        items = [_ipo_row(r) for r in g["rows"]]
        more = (f'<details class="xd"><summary>+ {len(items) - IPO_SHOWN} more</summary><ul class="list">'
                f'{"".join(items[IPO_SHOWN:])}</ul></details>') if len(items) > IPO_SHOWN else ""
        out.append(f'<h3 class="day">{g["title"]}</h3><ul class="list">{"".join(items[:IPO_SHOWN])}</ul>{more}')
    return (f'<p class="empty">{w["empty"]}</p>' if w["empty"] else "".join(out)) + (
        f'<p class="muted">{w["note"]}</p>' if w["note"] else "")


def ipo_text(rows: list[dict], today: date) -> str:
    """The Welcome card's one line (#1855): listings today, priced in the last week, expected. Empty with no rows."""
    if not rows:
        return ""
    groups = ipo_groups(rows, today)
    n_today = sum(1 for k in ("expected", "priced") for r in groups[k] if r["ipo_date"] == today)
    week = sum(1 for r in groups["priced"] if today - timedelta(days=IPO_WEEK_DAYS) < r["ipo_date"] <= today)
    return (f'IPOs · {n_today or "none"} today · {week} priced in the last {IPO_WEEK_DAYS} days · '
            f'{len(groups["expected"])} expected')


def _hms(seconds: float) -> str:
    s = max(0, int(seconds))
    h, m, x = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{x:02d}" if h else f"{m}:{x:02d}"


def _list(rows: list[str], shown: int, empty: str) -> str:
    """One list and its own "nothing on this day" line. ``shown`` is how many of the rows the pressed day leaves
    visible: with none, the list goes and the line stands. The strip swaps the two as the day changes."""
    return (f'<ul class="list" data-day-list{"" if shown else " hidden"}>{"".join(rows)}</ul>'
            f'<p class="empty dayempty"{" hidden" if shown else ""}>{empty}</p>')


EYEBROW = "US · Calendar"
NO_ECON_DAY = "Nothing on this day’s economic calendar."
NO_FDA_ON_DAY = "No FDA catalyst on this day."
LATER = "Later, no day yet"
NO_HIGHLIGHT = "No highlight today."


def _calendar(events: list[dict], undated: list[dict], weeks: tuple[list[dict], float | None], now: float,
              hl_key) -> str:
    """The calendar card: the week strip, then the Economic and FDA lists of the pressed day (#808) and next
    week's watch-list earnings (#886), which stand by their own week and are not filtered by the strip."""
    today = local_day(now)
    econ = [e for e in events if str(e.get("type") or "") != FDA_TYPE]
    fda = [e for e in events if str(e.get("type") or "") == FDA_TYPE]
    n_econ = sum(1 for e in econ if local_day(e["event_ts"]) == today)
    n_fda = sum(1 for e in fda if local_day(e["event_ts"]) == today)
    ipos = ipo_words(ipo_rows(), now)
    later = (f'<h3 class="day">{LATER}</h3><ul class="list">'
             + "".join(_fda_row(e, now, strip=False) for e in undated) + "</ul>") if undated else ""
    return (f'{_strip(events, now)}'
            f'<div class="tabs" role="tablist" aria-label="Calendar">'
            f'<button type="button" role="tab" aria-selected="true" aria-controls="cal-econ" '
            f'onclick="newsTab(this)">Economic <span class="n" data-n="econ">{n_econ}</span></button>'
            f'<button type="button" role="tab" aria-selected="false" aria-controls="cal-fda" '
            f'onclick="newsTab(this)">FDA <span class="n" data-n="fda">{n_fda}</span></button>'
            f'<button type="button" role="tab" aria-selected="false" aria-controls="cal-earn" '
            f'onclick="newsTab(this)">Earnings <span class="n">{len(weeks[0])}</span></button>'
            f'<button type="button" role="tab" aria-selected="false" aria-controls="cal-ipo" '
            f'onclick="newsTab(this)">IPO <span class="n">{ipos["count"]}</span></button></div>'
            f'<div id="cal-econ" role="tabpanel">{_econ_cd(events, now)}'
            f'{_list([_row(e, now, hl_key) for e in econ], n_econ, NO_ECON_DAY)}</div>'
            f'<div id="cal-fda" role="tabpanel" hidden>{_fda_cd(fda, now)}'
            f'{_list([_fda_row(e, now) for e in fda], n_fda, NO_FDA_ON_DAY)}{later}</div>'
            f'<div id="cal-earn" role="tabpanel" hidden>{_earnings(weeks[0], weeks[1], now)}</div>'
            f'<div id="cal-ipo" role="tabpanel" hidden>{_ipo_panel(ipos)}</div>')


def _highlight(hl: dict | None) -> str:
    if not hl:
        return ('<section class="card feat"><h2 class="lbl">Highlight</h2>'
                f'<p class="empty">{NO_HIGHLIGHT}</p></section>')
    return (f'<section class="card feat"><h2 class="lbl">Highlight</h2>'
            f'<div class="feat-name">{esc(hl["event"])}</div>'
            f'<div class="muted">{hm(hl["event_ts"])} Amsterdam · {dots_html(hl.get("importance"))}</div>'
            f'{vals_html(hl)}<p class="why">{esc(hl.get("text"))}</p></section>')


def _tickers(value) -> list[str]:
    try:
        got = json.loads(value) if isinstance(value, str) else (value or [])
    except ValueError:
        return []
    return [str(t) for t in got if t][:4] if isinstance(got, list) else []


def lane(row: dict) -> str:
    """``x`` for a tweet (RC's own X reader), ``market`` for a broad-tape headline (no ticker, #673), else
    ``stocks``."""
    if row.get("provider") in X_PROVIDERS:
        return "x"
    return "stocks" if _tickers(row.get("tickers")) else "market"


_LANES = {"market": ("Market", "No headline from the market tape yet."),
          "stocks": ("Stocks", "No headline yet."),
          "x": ("X", "No post from the X summaries yet.")}
#: The tweet kinds of the X lane, in the board's words (the JS keeps the same map).
X_KINDS = {"news": "news", "level": "level", "option": "option", "macro": "macro", "position": "position",
           "other": "other"}


def _check(r: dict) -> dict:
    try:
        return json.loads(r["x_check"]) if r.get("x_check") else {}
    except ValueError:
        return {}


def x_lines(r: dict) -> tuple[str, str]:
    """An X row's contract chip and its fact line: the UW check for an option tweet, else the row's option field."""
    state = _check(r)
    return x_check.chip(state), (x_check.facts(state) or (r.get("option") or ""))


def _curated(rows: list[dict]) -> list[dict]:
    """The X lane: one card a contract and session (the same print tweeted by two accounts is one card, the
    accounts joined), newest first."""
    out, seen = [], {}
    for r in rows:
        state = _check(r)
        key = (state.get("occ"), state.get("session")) if state.get("occ") else None
        if key and key in seen:
            first = seen[key]
            if r.get("source") and r["source"] not in first["source"]:
                first["source"] = f'{first["source"]}, {r["source"]}'
            continue
        r = dict(r)
        out.append(r)
        if key:
            seen[key] = r
    return out


def _badge_html(state: dict) -> str:
    cls, icon, label, tip = x_check.badge(state)
    return f'<span class="vb {cls}" title="{esc(tip)}"><b aria-hidden="true">{icon}</b>{esc(label)}</span>'


def _fold(label: str, chart: str) -> str:
    """A chart closed until clicked (avo, 11 Nov 2026 08:34 Amsterdam: "Plotlar click to expand ile gosterilmeli")."""
    return f'<details class="xd"><summary>{label}</summary>{chart}</details>' if chart else ""


#: The sentiment label of a headline (``news_sentiment.label``, the hourly LLM pass) as its dot's class and word.
_SENT = {"positive": ("pos", "positive"), "neutral": ("neu", "neutral"), "negative": ("neg", "negative")}


def _sent_html(label) -> str:
    """The headline's sentiment dot (#2106 step 2), or nothing for a headline not scored yet or an unknown label."""
    got = _SENT.get(str(label or "").lower())
    if not got:
        return ""
    return (f'<span class="sd {got[0]}" role="img" title="Sentiment: {got[1]}" '
            f'aria-label="Sentiment: {got[1]}"></span>')


def _sentiments(rows: list[dict]) -> dict[str, str]:
    """``{headline_id: label}`` of the non-X rows that have a stored sentiment: one read for the page or a poll."""
    got = store_reads.sentiment_of(r["headline_id"] for r in rows if lane(r) != "x")
    # One closed set for the page and the poll's script: the canonical word, or nothing.
    return {hid: word for hid, row in got.items() if (word := str(row.get("label") or "").strip().lower()) in _SENT}


def _head_li(r: dict, sentiment: str | None = None) -> str:
    tk = "".join(f'<span class="tk">{esc(t)}</span>' for t in _tickers(r.get("tickers")))
    kind = f'<span class="xk">{esc(X_KINDS.get(r.get("kind") or "", r.get("kind")))}</span>' if r.get("kind") else ""
    src = f' · {esc(r["source"])}' if r.get("source") else ""
    text = esc(r.get("headline"))
    if r.get("url") and str(r["url"]).startswith(("https://", "http://")):
        text = f'<a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{text}</a>'
    x = lane(r) == "x"
    state = _check(r) if x else {}
    chip, line = x_lines(r) if x else ("", "")
    if chip:
        tk = f'<span class="tk">{esc(chip)}</span>'
    elif x:
        tk = ""                                    # the group's header names the ticker
    opt = f'<div class="xo{" ok" if state.get("status") == "seen" else ""}">{esc(line)}</div>' if line else ""
    if x:
        move = x_check.price_move(state, float(r["published_at"]))
        opt += f'<div class="xm">{esc(move)}</div>' if move else ""
        opt += _fold("Trade chart", x_check.chart_svg(state, float(r["published_at"])))
    badge = _badge_html(state) if x else ""
    return (f'<li class="hd" data-hid="{esc(r["headline_id"])}" data-at="{float(r["published_at"])}">'
            f'<div class="muted meta">{_sent_html(sentiment) if not x else ""}{hm(r["published_at"])}{src} '
            f'{kind}{tk}{badge}</div>'
            f'<div class="htext">{text}</div>{opt}</li>')


def x_group(r: dict) -> str:
    """The X lane's group of a row: its contract's ticker, else its first ticker, else "" (General)."""
    state = _check(r)
    return state.get("ticker") or state.get("px_tk") or (_tickers(r.get("tickers")) or [""])[0].upper()


def _group_li(key: str, rows: list[dict]) -> str:
    """One ticker: its name, how many posts of which kinds, how many UW confirmed, the session's price line with every
    tweet on it, then the posts."""
    kinds = ", ".join(dict.fromkeys(X_KINDS.get(r.get("kind") or "", r.get("kind") or "") for r in rows if r.get("kind")))
    seen = sum(1 for r in rows if _check(r).get("status") == "seen")
    opts = sum(1 for r in rows if r.get("kind") == "option")
    conf = (f' · <span class="vb {"ok" if seen else "wait"}"><b aria-hidden="true">{"✓" if seen else "–"}</b>'
            f'{seen}/{opts} UW confirmed</span>') if opts and seen else ""   # no new UW check since 6 Dec 2026
    with_px = [r for r in rows if _check(r).get("px")]
    chart = ""
    if with_px:
        newest = with_px[0]
        session = x_check.session_day(float(newest["published_at"]))
        marks = [(float(r["published_at"]), f'{hm(r["published_at"])} {r.get("source") or ""}'.strip())
                 for r in rows if x_check.session_day(float(r["published_at"])) == session]
        chart = _fold("Price chart", x_check.price_svg(_check(newest)["px"], marks))
    name = f'<span class="sym">{esc(key)}</span>' if key else '<span class="sym gen">General</span>'
    return (f'<li class="xg" data-grp="{esc(key)}" data-at="{float(rows[0]["published_at"])}">'
            f'<div class="xgh">{name}<span class="muted">{len(rows)} posts · {esc(kinds)}{conf}</span></div>'
            f'{chart}<ul class="list">{"".join(_head_li(r) for r in rows)}</ul></li>')


def _x_groups(rows: list[dict]) -> str:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(x_group(r), []).append(r)
    order = sorted(groups.items(), key=lambda kv: (kv[0] == "", -float(kv[1][0]["published_at"])))
    return "".join(_group_li(k, v) for k, v in order)


def _ago(seconds: float) -> str:
    """How long ago, coarse: ``just now``, ``7 min ago``, ``3 h ago``, ``2 d ago`` (avo, 19 Nov 2026: every word
    the boards show is English)."""
    s = max(0.0, float(seconds))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} d ago"


def _fresh_html(key: str, fresh: dict, now: float) -> str:
    """The lane's own freshness line (review F2, 18 Nov 2026).

    The page's header time is the board's newest write of any lane, so a dead per-ticker fetch cannot be seen there
    while the X load keeps writing. Each lane says when its own newest row was fetched; the page states it and never
    judges it, because every lane has its own cadence (the tape writes in seconds, the per-ticker pass goes round in
    about an hour, X is hourly) and the alarm belongs in Grafana, where the threshold can be changed."""
    at = fresh.get(key)
    if at is None:
        return '<p class="fresh">no data in this lane yet</p>'
    return f'<p class="fresh">last data {hm(at)} · {_ago(now - at)}</p>'


def lane_rows(rows: list[dict], key: str) -> list[dict]:
    """The rows of one lane as the page opens with them."""
    mine = [r for r in rows if lane(r) == key]
    return (_curated(mine) if key == "x" else mine)[:HEADLINE_LIMIT]


def _headlines(rows: list[dict], fresh: dict, now: float) -> dict[str, str]:
    """One card a lane: Market (the broad tape), Stocks (per ticker) and X (RC's own reader,
    one group a ticker), each with its row count and its own freshness; the page's poll adds to their lists."""
    out = {}
    for key, (title, empty) in _LANES.items():
        mine = lane_rows(rows, key)
        sent = {} if key == "x" else _sentiments(mine)
        body = _x_groups(mine) if key == "x" else "".join(_head_li(r, sent.get(r["headline_id"])) for r in mine)
        out[key] = (f'<section class="card"><h2 class="lbl">{title} · last {HEADLINE_HOURS} h</h2>'
                    f'{_fresh_html(key, fresh, now)}'
                    f'<p class="empty"{" hidden" if mine else ""}>{empty}</p>'
                    f'<ul class="list" id="heads-{key}">{body}</ul></section>')
        out[key + "_n"] = len(mine)
    return out


def api_rows(since: float, limit: int = 2 * HEADLINE_LIMIT) -> list[dict]:
    """Headlines stored after ``since`` (their ``run_at``), plus the tape lines not stored yet (``peek_tape``), newest
    first, as the poll draws them."""
    rows = store_reads.headlines_since(since, time.time() - HEADLINE_HOURS * 3600, limit)
    rows = [r for r in rows if not (lane(r) == "x" and r.get("kind") == "other")]
    cutoff, seen = time.time() - HEADLINE_HOURS * 3600, {r["headline_id"] for r in rows}
    rows += [r for r in headlines.peek_tape() if r["headline_id"] not in seen and r["published_at"] >= cutoff]
    rows = sorted(rows, key=lambda r: -float(r["published_at"]))[:int(limit)]
    sent = _sentiments(rows)
    return [_api_headline(r, sent.get(r["headline_id"])) for r in rows]


def _api_headline(r: dict, sentiment: str | None = None) -> dict:
    """One stored headline as every read-only answer writes it: the page's poll and #809's windowed read alike."""
    return {"sentiment": sentiment or "",
            "headline_id": r["headline_id"], "published_at": r["published_at"], "hm": hm(r["published_at"]),
            "headline": r["headline"], "source": r.get("source") or "",
            "tickers": [x_lines(r)[0]] if lane(r) == "x" and x_lines(r)[0] else (
                [] if lane(r) == "x" else _tickers(r.get("tickers"))),
            "kind": X_KINDS.get(r.get("kind") or "", r.get("kind") or ""),
            "option": x_lines(r)[1] if lane(r) == "x" else "",
            "badge": list(x_check.badge(_check(r))) if lane(r) == "x" else None,
            "move": x_check.price_move(_check(r), float(r["published_at"])) if lane(r) == "x" else "",
            "group": x_group(r) if lane(r) == "x" else "",
            "url": r["url"] if str(r.get("url") or "").startswith(("https://", "http://")) else "",
            "lane": lane(r), "run_at": r["run_at"]}


# ── the read-only serving of the board's rows (#809, slice N3 of #783) ───────────────────────────────────────────
#: The most rows one read-only call answers with, whichever window it asks for: a reader (the MCP server, a script)
#: asks for a window, not for the table.
API_LIMIT = 200
#: The widest window a read-only call may ask for, in days: a month of calendar, and the same cap on a headline
#: window. The board file keeps more; a caller that wants more asks again with another window.
API_MAX_DAYS = 31


def event_rows(now: float | None = None, days: int = WEEK_DAYS, types: tuple[str, ...] | None = None) -> list[dict]:
    """The live calendar rows of the next ``days`` days from today (Amsterdam), oldest first: what
    ``GET /api/news/events`` serves. Read-only, store-only, every type the board holds unless ``types`` names some.

    A retired row is never served: it is an event the source stopped listing (``module_news/calendar.py``)."""
    now = time.time() if now is None else now
    today = local_day(now)
    start = datetime(today.year, today.month, today.day, tzinfo=AMS)
    end = start + timedelta(days=max(1, min(int(days), API_MAX_DAYS)))
    rows = store_reads.live_events_of_types(start.timestamp(), end.timestamp(), types or None, API_LIMIT)
    return [{"event_ts": float(r["event_ts"]),
             "event_utc": datetime.fromtimestamp(float(r["event_ts"]), timezone.utc).isoformat(),
             "event_local": datetime.fromtimestamp(float(r["event_ts"]), AMS).isoformat(),
             "day": local_day(r["event_ts"]).isoformat(), "hm": hm(r["event_ts"]),
             "event": r["event"], "type": r["type"], "importance": r.get("importance"),
             "forecast": served_value(r.get("forecast")), "prev": served_value(r.get("prev")),
             "reported_period": r.get("reported_period"), **_api_fda(r)} for r in rows]


def _api_fda(r: dict) -> dict:
    """What an FDA row (#807) carries beyond an economic one; empty for an economic row, so one answer holds both.

    ``target_precision`` travels with the day: a reader must be able to tell "4 Dec 2026" from "some time in
    Q2 2027", which is why ``target_text`` is served as UW wrote it.
    """
    if str(r.get("type") or "") != FDA_TYPE:
        return {}
    return {"ticker": r.get("ticker"), "drug": r.get("drug"), "catalyst": r.get("catalyst"),
            "indication": r.get("indication"), "application_status": r.get("status"),
            "outcome": r.get("outcome"), "url": r.get("url"),
            "target_text": r.get("target_text"), "target_precision": r.get("target_precision")}


def headline_rows(start: float, end: float, ticker: str | None = None, limit: int = API_LIMIT,
                  around: float | None = None) -> tuple[list[dict], bool]:
    """Stored headlines published inside ``[start, end]``, newest first, optionally of one ticker, and whether ``limit``
    cut the answer: what ``GET /api/news/headlines`` serves when it is asked for a window instead of the page's ``since`` poll.

    The window is what makes the join of #809 possible: the headlines around a release, not the last 24 hours. A cut answer
    holds the newest rows, or with ``around`` the ones nearest to that second on both sides of it."""
    limit = max(1, min(int(limit), API_LIMIT))
    want = str(ticker or "").strip().upper()
    rows = store_reads.headline_search(start, end, None if want else limit + 1, want or None, around)
    if want:
        rows = [r for r in rows if want in {t.upper() for t in _tickers(r.get("tickers"))}
                or want == (x_group(r) or "").upper()]
    cut, rows = len(rows) > limit, rows[:limit]
    if around is not None:
        rows.sort(key=lambda r: r["published_at"], reverse=True)
    sent = _sentiments(rows)
    return [_api_headline(r, sent.get(r["headline_id"])) for r in rows], cut


def _picker() -> list[dict]:
    """The ticker box's names: My Universe (a watch list holds names picked inside it; avo, 18 Nov 2026), with the
    spine's company name; with the News stock filter switch on (#2191 PR 2), less the stocks the filter catches. A
    spine that cannot be read leaves the box open to any symbol instead of empty."""
    from revenuechaser.rcdata import ops
    from revenuechaser.rcdata import read
    try:
        names = read.my_universe_tickers() or set()
        if names and ops.stock_filter_on("news"):
            names = names - universe.stock_filter_caught()
        by = {r["ticker"]: r.get("name") or "" for r in read.identity(names)} if names else {}
    except Exception:  # noqa: BLE001 - a page must render; the box then takes any symbol
        return []
    # A fund the spine holds only as an ETF has no security row (VOO, QQQ; #2430): its name comes from the spine's
    # fund table, then from My Universe, as the 13F board names them (module_sec_13f/engine.py). A fallback that
    # fails leaves the name blank, never the box empty.
    missing = {t for t in names if not by.get(t)}
    try:
        if missing:
            by.update({r["ticker"]: r["name"] for r in read.etf_names(missing) if r.get("name")})
            rest = missing - {t for t in missing if by.get(t)}
            if rest:
                by.update({r["ticker"]: r["name"] for r in read.my_universe()
                           if r.get("ticker") in rest and r.get("name")})
    except Exception:  # noqa: BLE001 - the names stay blank
        logging.getLogger(__name__).warning("the ticker box's fund names could not be read", exc_info=True)
    return [{"ticker": t, "name": by.get(t, "")} for t in sorted(names)]


def _ticker_box() -> str:
    """One name's headlines on demand (plan step 3, mock approved by avo 18 Nov 2026 23:16): pick, ask IBKR, read back."""
    return (f'<section class="card tbox" aria-labelledby="tq-l"><h2 class="lbl" id="tq-l">News for one stock</h2>'
            f'<div class="tq">{combobox_html("tq", "tq-l", "Ticker or company name, e.g. NVDA")}'
            f'<button type="button" class="go" id="tq-go" disabled onclick="tqAsk()">Get headlines</button></div>'
            f'<div id="tq-out" hidden><div class="th"><span id="tq-watch"></span><span class="sym" id="tq-sym"></span>'
            f'<span class="muted" id="tq-meta"></span></div>'
            f'<div class="chips" id="tq-chips" role="group" aria-label="Source"></div>'
            f'<div class="state" id="tq-state" role="status" hidden></div>'
            f'<ul class="list" id="tq-rows"></ul><div id="tq-call"></div></div></section>')


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1200px;margin:0 auto;padding:16px}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 16px;align-items:flex-end;margin-bottom:12px}
.eyebrow{color:var(--muted);font-size:12px;letter-spacing:.04em;text-transform:uppercase}
h1{margin:2px 0 0;color:var(--bright);font-size:22px}
.muted{color:var(--muted);font-size:12.5px}
.grid{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:16px}
.side{display:flex;flex-direction:column;gap:16px}
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.lbl{margin:0 0 10px;font-size:12px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);font-weight:600}
.fresh{margin:-6px 0 10px;color:var(--muted);font-size:12px;font-variant-numeric:tabular-nums}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
.ptabs{display:flex;gap:4px;margin-bottom:16px;border-bottom:1px solid var(--border);overflow-x:auto}
.ptabs button{min-height:44px;padding:0 16px;border:0;border-bottom:2px solid transparent;background:transparent;
 color:var(--muted);font:inherit;font-weight:600;cursor:pointer;white-space:nowrap}
.ptabs button[aria-selected="true"]{color:var(--bright);border-bottom-color:var(--amber)}
.ptabs .n{margin-left:6px;padding:1px 7px;border-radius:999px;background:var(--input-bg);font-size:11.5px;
 font-variant-numeric:tabular-nums}
.cols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
#pg-x{max-width:900px}
.tabs button{min-height:44px;padding:0 18px;border-radius:10px;border:1px solid var(--border);background:transparent;
 color:var(--fg);font:inherit;cursor:pointer}
.tabs button[aria-selected="true"]{background:var(--input-bg);color:var(--bright);border-color:var(--amber)}
.list{list-style:none;margin:0;padding:0}
.ev{display:grid;grid-template-columns:60px 1fr auto;gap:8px 12px;align-items:center;padding:10px 8px;
 border-bottom:1px solid var(--border);min-height:44px}
.ev.hl{border:1px solid var(--amber);border-radius:10px;background:var(--input-bg)}
.ev.hl .t{color:var(--amber)}
.ev[data-past="1"]{opacity:.55}
.t{font-variant-numeric:tabular-nums;color:var(--bright);font-weight:600}
.kind{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.dots{color:var(--amber);letter-spacing:1px;font-size:11px}
.name{color:var(--bright)}
.vals{display:flex;gap:12px;font-size:12.5px;color:var(--muted);flex-wrap:wrap}
.vals b{color:var(--fg);font-weight:600}
.day{margin:14px 0 4px;font-size:13px;color:var(--muted);font-weight:600}
.feat-name{font-size:18px;color:var(--bright);font-weight:600;margin-bottom:2px}
.feat .vals{margin:10px 0}
.why{margin:8px 0 0;line-height:1.6}
.hd{padding:10px 0;border-bottom:1px solid var(--border);overflow-wrap:anywhere}
.htext a{color:var(--bright);text-decoration:none}
.htext a:hover{text-decoration:underline}
.tk{display:inline-block;margin-left:4px;padding:0 6px;border-radius:6px;background:var(--input-bg);
 color:var(--sky);font-size:11.5px}
.xk{display:inline-block;margin-left:4px;padding:0 6px;border-radius:6px;border:1px solid var(--border);
 color:var(--amber);font-size:11.5px}
.xo{margin-top:4px;color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums}
.xo.ok{color:var(--fg);border-left:3px solid var(--amber);padding-left:8px}
.xc{margin:8px 0 0}
.xc svg{display:block;width:100%;height:72px}
.xc .xb{stroke:var(--border);stroke-width:1;vector-effect:non-scaling-stroke}
.xc .xt{stroke:var(--amber);stroke-width:2;stroke-dasharray:4 3;vector-effect:non-scaling-stroke}
.xc .pa{fill:var(--pos)}.xc .pb{fill:var(--neg)}.xc .pm{fill:var(--badge-gray)}
.xc figcaption{display:flex;justify-content:space-between;gap:8px;color:var(--muted);font-size:11.5px;
 font-variant-numeric:tabular-nums}
.xc .lg i{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 3px 0 8px;vertical-align:-1px}
.xc .lg i.pa{background:var(--pos)}.xc .lg i.pb{background:var(--neg)}
.xc .lg i.xt{height:0;border-top:2px dashed var(--amber);border-radius:0}
.meta{display:flex;flex-wrap:wrap;align-items:center;gap:4px}
.vb{display:inline-flex;align-items:center;gap:4px;margin-left:4px;padding:0 7px;border-radius:999px;font-size:11.5px;
 border:1px solid currentColor;line-height:18px;white-space:nowrap}
.vb b{font-weight:700}
.sd{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;vertical-align:1px}
.sd.pos{background:var(--pos)}.sd.neg{background:var(--neg)}.sd.neu{border:1.5px solid var(--muted);box-sizing:border-box}
.vb.ok{color:var(--pos)}.vb.no{color:var(--neg)}.vb.warn{color:var(--amber)}.vb.wait{color:var(--muted)}
.vb.id{color:var(--sky)}
.xg{padding:12px 0 4px;border-bottom:2px solid var(--border)}
.xg:first-child{padding-top:0}
.xg>.list>.hd:last-child{border-bottom:0}
.xgh{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px}
.sym{font:600 16px/1.3 ui-monospace,"JetBrains Mono","SFMono-Regular",Menlo,monospace;color:var(--bright)}
.sym.gen{font-family:inherit}
.xm{margin-top:2px;color:var(--muted);font-size:12.5px;font-variant-numeric:tabular-nums}
.xp{position:relative;margin:8px 0 2px}
.xp svg{display:block;width:100%;height:96px}
.xp .ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round;vector-effect:non-scaling-stroke}
.xp .ln.up{stroke:var(--pos)}.xp .ln.down{stroke:var(--neg)}
.xp .hit{fill:transparent}
.xd>summary{min-height:44px;display:flex;align-items:center;gap:6px;cursor:pointer;color:var(--sky);font-size:12.5px;
 list-style:none}
.xd>summary::-webkit-details-marker{display:none}
.xd>summary::before{content:"▸";width:12px}
.xd[open]>summary::before{content:"▾"}
.plot{position:relative;margin-right:64px}
.plot .ya{position:absolute;left:100%;padding-left:6px;transform:translateY(-50%);color:var(--muted);font-size:11px;
 line-height:1;font-variant-numeric:tabular-nums;white-space:nowrap}
.xp .gr,.xc .gr{stroke:var(--border);stroke-width:1;stroke-dasharray:2 3;vector-effect:non-scaling-stroke}
.plot>i.tw{position:absolute;width:12px;height:12px;margin:-6px 0 0 -6px;border-radius:50%;background:var(--amber);
 border:2px solid var(--card);cursor:default}
.xp figcaption{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 8px;color:var(--muted);
 font-size:11.5px;font-variant-numeric:tabular-nums}
.xp .lg i.tw{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--amber);margin-right:4px;
 vertical-align:-1px}
.empty{color:var(--muted);margin:6px 0}
.tbox{margin-bottom:16px}
.tq{display:flex;gap:8px;align-items:stretch;flex-wrap:wrap}
.tq .rcf-combo{flex:1 1 220px;min-width:0}
.tq .rcf-combo input{min-height:44px;width:100%;background:var(--input-bg);color:var(--fg);border:1px solid var(--border);
 border-radius:10px}
.tq .go{min-height:44px;padding:0 18px;border-radius:10px;border:1px solid var(--amber);background:var(--input-bg);
 color:var(--bright);font:inherit;font-weight:600;cursor:pointer}
.tq .go:disabled{opacity:.5;cursor:default}
.th{display:flex;align-items:center;flex-wrap:wrap;gap:4px 10px;margin:14px 0 4px}
.th .sym{font-size:18px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 4px}
.chip{min-height:44px;display:inline-flex;align-items:center;padding:0 12px;border-radius:999px;background:transparent;
 border:1px solid var(--border);color:var(--muted);font:inherit;font-size:12.5px;cursor:pointer}
.chip[aria-pressed="true"]{color:var(--bright);border-color:var(--amber)}
.tday{margin:12px 0 0;font-size:12.5px;color:var(--muted);font-weight:600}
.state{margin:10px 0;padding:12px 14px;border-radius:10px;border:1px dashed var(--border)}
.state.err{border:1px solid var(--neg)}
.spin{display:inline-block;width:12px;height:12px;border:2px solid var(--border);border-top-color:var(--amber);
 border-radius:50%;margin-right:8px;vertical-align:-1px;animation:tqspin 1s linear infinite}
@keyframes tqspin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.spin{animation:none}}
.foot{margin-top:16px;color:var(--muted);font-size:12px}
/* ── #808: the week strip, the category tabs' counts and the countdown (mock approved by avo 20 Nov 2026) ── */
.wk{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;margin:0 0 14px}
.wkd{min-height:var(--touch);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;
 padding:8px 2px;border:1px solid var(--border);border-radius:10px;background:transparent;color:var(--fg);
 font:inherit;cursor:pointer;text-align:center}
.wkd .wd{font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
.wkd .dn{font-size:16px;font-weight:600;color:var(--bright);font-variant-numeric:tabular-nums;line-height:1.1}
.wkd .cnt{display:flex;gap:6px;font-size:11px;font-variant-numeric:tabular-nums;color:var(--muted)}
.wkd .cnt i{font-style:normal}
.wkd .cnt .e::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;
 background:var(--accent);margin-right:3px;vertical-align:1px}
.wkd .cnt .f::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;
 background:var(--amber);margin-right:3px;vertical-align:1px}
.wkd[aria-pressed="true"]{border-color:var(--accent);background:var(--input-bg)}
.wkd.today .dn{color:var(--accent)}
.wkd.today{box-shadow:inset 0 -2px 0 var(--accent)}
.wkd.empty .dn{color:var(--muted)}
.cd{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin:0 0 10px;padding:8px 12px;
 border:1px dashed var(--border);border-radius:10px;color:var(--muted);font-size:12.5px}
.cd b{color:var(--bright);font-variant-numeric:tabular-nums}
.cd .nm2{color:var(--fg)}
.pchip{display:inline-block;padding:0 6px;border-radius:6px;background:var(--input-bg);color:var(--muted);
 font-size:11px;white-space:nowrap}
.ev .t.na{color:var(--muted);font-weight:400;font-size:12px}
.sub{color:var(--muted);font-size:12px;margin-top:2px}
/* ── #886: next week's earnings of the watch-list names (mock approved by avo 20 Nov 2026) ── */
.er{display:grid;grid-template-columns:76px 1fr auto;gap:8px 12px;align-items:center;padding:10px 8px;
 border-bottom:1px solid var(--border);min-height:44px}
.er .sym{font:600 15px/1.3 ui-monospace,"JetBrains Mono","SFMono-Regular",Menlo,monospace;color:var(--bright)}
.er .co{color:var(--fg)}
.er .when{display:inline-block;padding:0 8px;border-radius:999px;border:1px solid var(--border);
 color:var(--muted);font-size:11.5px;line-height:20px;white-space:nowrap}
.er .when.bmo{color:var(--sky)}
.er .when.amc{color:var(--amber)}
.erh{display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px 12px;align-items:baseline;margin:14px 0 2px}
.erh h3{margin:0;font-size:13px;color:var(--muted);font-weight:600}
.erh .n{color:var(--muted);font-size:12px}
.note{margin:-4px 0 12px;color:var(--muted);font-size:12px}
[hidden]{display:none!important}
@media (max-width:900px){.grid,.cols{grid-template-columns:minmax(0,1fr)}.feat{order:-1}}
@media (max-width:560px){.ev{grid-template-columns:60px 1fr}.vals{grid-column:2}.wrap{padding:12px}
 .wk{gap:4px}.wkd{padding:6px 0}.wkd .cnt{flex-direction:column;gap:0}
 .er{grid-template-columns:76px 1fr}.er .when{grid-column:2}}
"""

_JS = """
function _headLi(r){
  var li = document.createElement('li'); li.className = 'hd';
  li.setAttribute('data-hid', r.headline_id); li.setAttribute('data-at', r.published_at);
  var m = document.createElement('div'); m.className = 'muted';
  var sk = String(r.sentiment || '').toLowerCase();
  var sw = sk === 'positive' ? 'pos' : sk === 'neutral' ? 'neu' : sk === 'negative' ? 'neg' : '';
  if(sw && r.lane !== 'x'){ var sd = document.createElement('span'); sd.className = 'sd ' + sw;
    sd.setAttribute('role', 'img'); sd.title = 'Sentiment: ' + r.sentiment;
    sd.setAttribute('aria-label', 'Sentiment: ' + r.sentiment); m.appendChild(sd); }
  m.appendChild(document.createTextNode(r.hm + (r.source ? ' · ' + r.source : '') + ' '));
  if(r.kind){ var k = document.createElement('span'); k.className = 'xk'; k.textContent = r.kind; m.appendChild(k); }
  r.tickers.forEach(function(t){ var s = document.createElement('span'); s.className = 'tk'; s.textContent = t; m.appendChild(s); });
  if(r.badge){ var b = document.createElement('span'); b.className = 'vb ' + r.badge[0];
    var bi = document.createElement('b'); bi.setAttribute('aria-hidden', 'true'); bi.textContent = r.badge[1];
    b.appendChild(bi); b.appendChild(document.createTextNode(r.badge[2])); m.appendChild(b); }
  m.className = 'muted meta';
  var h = document.createElement('div'); h.className = 'htext';
  if(r.url){ var a = document.createElement('a'); a.href = r.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
    a.textContent = r.headline; h.appendChild(a); } else { h.textContent = r.headline; }
  li.appendChild(m); li.appendChild(h);
  if(r.option){ var o = document.createElement('div'); o.className = r.option.indexOf('UW confirmed:') === 0 ? 'xo ok' : 'xo';
    o.textContent = r.option; li.appendChild(o); }
  if(r.move){ var mv = document.createElement('div'); mv.className = 'xm'; mv.textContent = r.move; li.appendChild(mv); }
  return li;
}
function _addHead(r){
  if(document.querySelector('[data-hid="' + r.headline_id + '"]')) return;
  var ul = document.getElementById('heads-' + r.lane); if(!ul) return;
  if(r.lane === 'x'){ ul = _xGroup(ul, r); }
  var li = _headLi(r), kids = ul.children, i = 0;
  while(i < kids.length && parseFloat(kids[i].getAttribute('data-at')) > r.published_at) i++;
  ul.insertBefore(li, kids[i] || null);
  while(ul.children.length > HEAD_LIMIT) ul.removeChild(ul.lastChild);
  var empty = ul.parentNode.querySelector('.empty'); if(empty) empty.hidden = true;
}
function _xGroup(top, r){
  var g = null, gs = top.children;
  for(var i = 0; i < gs.length; i++){ if(gs[i].getAttribute('data-grp') === r.group){ g = gs[i]; break; } }
  if(!g){
    g = document.createElement('li'); g.className = 'xg'; g.setAttribute('data-grp', r.group);
    var h = document.createElement('div'); h.className = 'xgh'; var n = document.createElement('span');
    n.className = r.group ? 'sym' : 'sym gen'; n.textContent = r.group || 'General'; h.appendChild(n); g.appendChild(h);
    var l = document.createElement('ul'); l.className = 'list'; g.appendChild(l);
    top.insertBefore(g, top.firstChild);
  }
  g.setAttribute('data-at', Math.max(parseFloat(g.getAttribute('data-at') || 0), r.published_at));
  return g.querySelector('ul');
}
function newsPoll(){
  fetch('/api/news/headlines?since=' + NEWS_SINCE, {cache: 'no-store'}).then(function(r){ return r.json(); })
    .then(function(d){
      if(!d || !d.ok) return;
      d.rows.forEach(function(r){ NEWS_SINCE = Math.max(NEWS_SINCE, r.run_at); _addHead(r); });
    }).catch(function(){});
}
setInterval(function(){ if(!document.hidden) newsPoll(); }, 2000);   // the tape is read live (peek_tape)
function pageTab(btn, keep){
  newsTab(btn);
  if(!keep){ try { localStorage.setItem('rc-news-page', btn.getAttribute('aria-controls')); } catch(e) {} }
}
(function(){
  var want = null; try { want = localStorage.getItem('rc-news-page'); } catch(e) {}
  var b = want && document.querySelector('.ptabs [aria-controls="' + want + '"]'); if(b) pageTab(b, true);
})();
function newsTab(btn){
  var tabs = btn.parentNode.querySelectorAll('button');
  for(var i = 0; i < tabs.length; i++){
    var on = tabs[i] === btn;
    tabs[i].setAttribute('aria-selected', on ? 'true' : 'false');
    document.getElementById(tabs[i].getAttribute('aria-controls')).hidden = !on;
  }
}
function _hms(s){                                     // the countdown's clock: m:ss, h:mm:ss past the hour
  s = Math.max(0, Math.round(s));
  var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  var p = function(n){ return (n < 10 ? '0' : '') + n; };
  return h ? h + ':' + p(m) + ':' + p(x) : m + ':' + p(x);
}
function newsTick(){
  var b = document.querySelector('#cd-econ b[data-ts]'); if(!b) return;
  var left = parseFloat(b.getAttribute('data-ts')) - Date.now() / 1000;
  b.textContent = left > 30 ? _hms(left) : 'now';
}
setInterval(newsTick, 1000); newsTick();
function newsDay(btn){                                // the week strip: one day's releases and catalysts at a time
  var day = btn.getAttribute('data-day'), s = document.querySelectorAll('.wkd'), i = 0;
  for(i = 0; i < s.length; i++) s[i].setAttribute('aria-pressed', s[i] === btn ? 'true' : 'false');
  var lists = document.querySelectorAll('[data-day-list]');
  for(i = 0; i < lists.length; i++){
    var ul = lists[i], rows = ul.children, n = 0;
    for(var j = 0; j < rows.length; j++){
      var mine = rows[j].getAttribute('data-day') === day;
      rows[j].hidden = !mine; if(mine) n++;
    }
    ul.hidden = n === 0;
    var empty = ul.parentNode.querySelector('.empty.dayempty'); if(empty) empty.hidden = n > 0;
    var panel = ul.parentNode.getAttribute('id') || '';
    var cnt = document.querySelector('.tabs .n[data-n="' + panel.replace('cal-', '') + '"]');
    if(cnt) cnt.textContent = n;
  }
}
"""


_TQ_JS = r"""
var TQ = {t: null, src: '', data: null};
var TQ_MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
function tqParts(sec){
  var p = {}; new Intl.DateTimeFormat('en-GB', {timeZone: 'Europe/Amsterdam', year: 'numeric', month: '2-digit',
    day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(new Date(sec * 1000))
    .forEach(function(x){ p[x.type] = x.value; });
  return {day: p.year + '-' + p.month + '-' + p.day, hm: p.hour + ':' + p.minute, d: +p.day, m: +p.month};
}
function tqDay(sec){
  var a = tqParts(sec), now = Date.now() / 1000;
  if(a.day === tqParts(now).day) return 'Today';
  if(a.day === tqParts(now - 86400).day) return 'Yesterday';
  return a.d + ' ' + TQ_MONTHS[a.m - 1];
}
function tqEl(tag, cls, text){ var e = document.createElement(tag); if(cls) e.className = cls;
  if(text != null) e.textContent = text; return e; }
function tqState(kind, text){
  var s = document.getElementById('tq-state'); s.hidden = !kind; s.className = 'state' + (kind === 'err' ? ' err' : '');
  s.textContent = '';
  if(kind === 'wait'){ var sp = tqEl('span', 'spin'); sp.setAttribute('aria-hidden', 'true'); s.appendChild(sp); }
  if(text) s.appendChild(document.createTextNode(text));
  document.getElementById('tq-out').hidden = false;
}
function tqWhy(err){
  if(/historical data farm is down/.test(err)) return "IBKR's historical news server is down, so no headline came back.";
  if(/does not know/.test(err)) return 'IBKR does not know this symbol.';
  if(/gateway|session|connect/i.test(err)) return 'Could not connect to the IBKR Gateway.';
  return 'IBKR answered: ' + err;
}
function tqPick(t){
  TQ.t = t; TQ.src = ''; TQ.data = null;
  document.getElementById('tq-go').disabled = !t;
  if(t) tqLoad(null);
}
function tqCall(t){
  var box = document.getElementById('tq-call'); box.textContent = '';
  fetch('/api/news/call/' + encodeURIComponent(t), {cache: 'no-store'}).then(function(r){ return r.json(); })
    .then(function(d){ if(d && d.ok && d.ticker === TQ.t) ccDraw(box, d.card); })
    .catch(function(){});
}
function tqLoad(after){
  var t = TQ.t;
  if(!after) tqCall(t);
  fetch('/api/news/ticker/' + encodeURIComponent(t), {cache: 'no-store'}).then(function(r){ return r.json(); })
    .then(function(d){ if(d && d.ok && d.ticker === TQ.t){ TQ.data = d; tqDraw(after); } })
    .catch(function(){ if(TQ.t === t) tqState('err', 'Could not read the stored headlines.'); });
}
function tqAsk(retry){
  var t = TQ.t; if(!t) return;
  document.getElementById('tq-go').disabled = true;
  tqState('wait', 'Asking IBKR for ' + t + ', this takes a few seconds.');
  fetch('/run/news_ticker', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-RC-Panel': 'news'},
    body: JSON.stringify({ticker: t})})
    .then(function(r){ return r.json().then(function(d){ return {s: r.status, d: d || {}}; }); })
    .then(function(x){
      if(!x.d.job_id){ document.getElementById('tq-go').disabled = false;
        tqState('err', x.d.error || 'The request did not start.'); return; }
      // 409: another name's ask is running; follow it, then ask for this one once.
      tqWait(x.d.job_id, 0, function(){ if(x.s === 409 && !retry) tqAsk(true); else if(TQ.t === t) tqLoad('asked'); });
    })
    .catch(function(){ document.getElementById('tq-go').disabled = false; tqState('err', 'Could not reach the dashboard.'); });
}
function tqWait(id, n, then){
  fetch('/api/job/' + encodeURIComponent(id), {cache: 'no-store'}).then(function(r){ return r.json(); })
    .then(function(d){
      var s = d && d.job && d.job.status;
      if(s === 'done' || s === 'error' || s === 'cancelled' || n > 120){
        document.getElementById('tq-go').disabled = !TQ.t; then(); return; }
      setTimeout(function(){ tqWait(id, n + 1, then); }, 1000);
    }).catch(function(){ setTimeout(function(){ tqWait(id, n + 1, then); }, 2000); });
}
function tqDraw(after){
  var d = TQ.data, t = d.ticker, rows = d.rows || [], ask = d.ask;
  document.getElementById('tq-out').hidden = false;
  document.getElementById('tq-sym').textContent = t;
  document.getElementById('tq-watch').innerHTML = rcWatchButtons(t);
  var meta = 'last 7 days · ' + rows.length + ' headlines · ' +
    (ask ? 'asked at ' + tqParts(ask.at).hm : 'not asked yet');
  document.getElementById('tq-meta').textContent = meta;
  var counts = {}; rows.forEach(function(r){ counts[r.source] = (counts[r.source] || 0) + 1; });
  var chips = document.getElementById('tq-chips'); chips.textContent = '';
  [['', 'All ' + rows.length]].concat(Object.keys(counts).sort().map(function(k){ return [k, k + ' ' + counts[k]]; }))
    .forEach(function(c){
      var b = tqEl('button', 'chip', c[1]); b.type = 'button';
      b.setAttribute('aria-pressed', TQ.src === c[0] ? 'true' : 'false');
      b.onclick = function(){ TQ.src = c[0]; tqDraw(null); }; chips.appendChild(b);
    });
  if(ask && ask.error) tqState('err', tqWhy(ask.error) + (rows.length ? ' The last stored headlines are below.' : ''));
  else if(!rows.length) tqState('', ask ? 'No Dow Jones or Briefing headline for ' + t + ' in the last 7 days.'
                                        : "Not asked yet: press 'Get headlines'.");
  else tqState(null);
  if(!(ask && ask.error) && !rows.length) document.getElementById('tq-state').hidden = false;
  var ul = document.getElementById('tq-rows'); ul.textContent = '';
  var last = null;
  rows.filter(function(r){ return !TQ.src || r.source === TQ.src; }).forEach(function(r){
    var day = tqDay(r.published_at);
    if(day !== last){ ul.appendChild(tqEl('li', 'tday', day)); last = day; }
    var li = tqEl('li', 'hd'), m = tqEl('div', 'muted meta', tqParts(r.published_at).hm + ' · ' + (r.source || ''));
    var others = []; try { others = JSON.parse(r.tickers || '[]'); } catch(e) {}
    others.filter(function(x){ return x !== t; }).forEach(function(x){ m.appendChild(tqEl('span', 'tk', x)); });
    var h = tqEl('div', 'htext');
    if(/^https?:\/\//.test(r.url || '')){ var a = tqEl('a', null, r.headline); a.href = r.url; a.target = '_blank';
      a.rel = 'noopener noreferrer'; h.appendChild(a); } else { h.textContent = r.headline; }
    li.appendChild(m); li.appendChild(h); ul.appendChild(li);
  });
}
(function(){
  var input = document.getElementById('tq');
  if(input && window.RCCombobox) RCCombobox.mount({input: input, list: '#tq-list', rows: TQ_PICK,
    allowFree: !TQ_PICK.length, clear: true, onPick: function(r){ tqPick(r.ticker); }});
})();
"""


HELP_BODY = (
    "<p>The US economic calendar (today and this week, times in Amsterdam), the Dow Jones headlines of the watch "
    "list and the largest US companies (<b>Stocks</b>), IBKR's market-wide news tape (<b>Market</b>) and the posts "
    "in RC's own X account feed (<b>X</b>; every post's X id is checked "
    "against its own time, the \"other\" kind and repeats of the same contract are dropped). An option post's "
    "contract was looked up in Unusual Whales until its subscription ended on 6 Dec 2026 (badge: \u2713 UW "
    "confirmed, \u2717 not in UW, \u25f7 waiting); a post checked since then carries \u2713 X id and the posts are grouped by stock, with the session's 5-minute price "
    "and the tweet moments drawn above each group: from 4 hours before the tweet to 15 minutes after it, that "
    "contract's trades over $25k (size, contract, premium, ask/bid side) and the next day's open-interest change. "
    "The actual value is not shown: forecast and previous value.</p>"
    "<p>The <b>dot</b> before a Market or Stocks headline's time is its sentiment as a language model read it "
    "(green positive, red negative, hollow neutral); the hourly sentiment pass labels new headlines, so a headline "
    "not read yet has no dot. X posts carry none.</p>"
    "<p><b>The week strip</b> stands above the calendar: one button a day, Monday to Sunday, with that day's "
    "number of economic releases and of FDA catalysts, and today marked. Pressing a day shows that day under "
    "both the <b>Economic</b> and the <b>FDA</b> tab; the line above each list is the next one still to come.</p>"
    "<p><b>FDA</b> is the FDA calendar read from companies' 8-K filings at the SEC (PDUFA dates) and from the "
    "Federal Register (advisory committee meetings), with where an application stands when the filing says. A "
    "filing does not give every catalyst a day — some are served as a month, a quarter, a half year, \"mid\" or \"late\" in a year. Those carry a <b>no day "
    "yet</b> chip and stand together under <b>Later, no day yet</b>, never snapped onto a day they do not have. "
    "An FDA catalyst has a date and no time of day, so it shows no clock.</p>"
    "<p><b>IPO</b> is the IPO calendar as Finnhub lists it, read once a day: the listings it expects, and the "
    "ones priced or filed in the last 30 days, with the price or range and the deal's size when the source gives "
    "them. A filed listing's date is the day it filed. Withdrawn listings are counted, not shown. The week strip "
    "does not filter this tab. A name here is the calendar's own; it is not yet a ticker in the store.</p>"
    "<p><b>Earnings</b> is this week, Monday to Friday (on Saturday and Sunday the coming week): the report day "
    "of every name on your watch lists, from the Alpha Vantage earnings calendar the market store already holds. "
    "It is <b>your watch lists only</b>, and it is refreshed <b>with every News Fetch</b> (hourly); "
    "the line under the heading says when it last ran. <b>Before open</b> and <b>After close</b> "
    "are the calendar's own words; a company whose time is not published says so.</p>"
    "<p>Market headlines land on the page within seconds of arriving; stock headlines come every 5 minutes. "
    "Under each lane's heading stands that lane's <b>own</b> last data time: the clock at the top of the page is "
    "the newest write to any lane of the board, so on its own it cannot show a lane that has died.</p>"
    "<p><b>News for one stock</b>: pick a stock from My Universe and press <b>Get headlines</b> to ask IBKR for "
    "that name's Dow Jones and Briefing headlines of the last 7 days (at most 300) and store them; if IBKR does "
    "not answer, the last stored headlines are shown. Under them stands the name's newest <b>earnings call</b> "
    "read: the guide, what it leaves out, the three main numbers against last year, the reason management gives, the "
    "risks it names, questions left unanswered, the analysts' hard questions, management changes and dated promises; "
    "a call read under an older prompt keeps its older parts. A part that is not there was not found or is not shown "
    "(the foot names what is not shown), which does not mean the call had none. Every item carries "
    "its source chip (R = a release paragraph, T = a call turn); tap it for the exact quote. A guide stated only on "
    "the call is marked <b>call only</b>; a range is shown whole, in the quote's own words when only one number "
    "was kept; a KPI's beat or miss is shown only when the quote says what it is compared with. Only reads whose "
    "prompt passed the audit (at most 5 % wrong numbers) are shown. The same-industry line is a note, never a "
    "score.</p>"
    "<p><b>Fetch</b> writes the stored calendar into <code>boards/news.duckdb</code> incrementally (new and "
    "changed events; an event that drops off the list is not deleted, it is retired) and asks the IBKR Gateway "
    "for the latest headlines. <b>Refresh</b> only redraws the page from stored data and downloads nothing.</p>")
HELP = help_html(HELP_BODY)
FOOT = ("Source: economic calendar TradingView and the Federal Reserve, FDA calendar SEC 8-K filings and the Federal "
        "Register, earnings days Alpha Vantage, IPO calendar Finnhub, headlines Dow Jones (IBKR), X posts RC's own X "
        "reader · Times Europe/Amsterdam · Importance: ●●● high ●●○ medium ●○○ low")


def counted(events: list[dict], now: float) -> str:
    """The header's line: how much stands on today's calendar."""
    n_today, n_fda = strip_counts(events, now)[local_day(now)]
    return (f"{n_today} release{'' if n_today == 1 else 's'} and {n_fda} FDA "
            f"catalyst{'' if n_fda == 1 else 's'} today")


def updated(stamp: float | None) -> str:
    return f"Data updated at {hm(stamp)}" if stamp else "No data built yet"


def render_html(now: float | None = None, provider_health: dict | None = None) -> str:
    """The page; ``provider_health`` (a Fetch whose gateway did not answer) adds the "Data incomplete" banner."""
    now = time.time() if now is None else now
    events, undated, hl, heads, stamp = _load(now)
    since = max((float(h["run_at"]) for h in heads if h.get("run_at") is not None), default=now)
    today = local_day(now)
    hl_key = (hl["event_ts"], hl["event"], hl["type"]) if hl else None
    cal_html = _calendar(events, undated, earnings.stored(now), now, hl_key)
    lanes = _headlines(heads, headlines.lane_freshness(), now)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>News</title><script>{THEME_JS}</script><style>{THEME_CSS}{_CSS}{call_card.CSS}</style>{FILTERS_CSS}</head>
<body><div class="wrap">
<header class="top"><div><div class="eyebrow">{EYEBROW}</div><h1>{long_date(today)}</h1>
<div class="muted">{WEEKDAYS[today.weekday()]} · {counted(events, now)}</div></div>
<div class="muted">{updated(stamp)}</div></header>
{provider_health_html(provider_health)}
<nav class="ptabs" role="tablist" aria-label="Sections">
<button type="button" role="tab" aria-selected="true" aria-controls="pg-cal" onclick="pageTab(this)">Calendar</button>
<button type="button" role="tab" aria-selected="false" aria-controls="pg-heads" onclick="pageTab(this)">Headlines
<span class="n">{lanes["market_n"] + lanes["stocks_n"]}</span></button>
<button type="button" role="tab" aria-selected="false" aria-controls="pg-x" onclick="pageTab(this)">X
<span class="n">{lanes["x_n"]}</span></button>
</nav>
<div id="pg-cal" role="tabpanel"><div class="grid">
<section class="card">{cal_html}</section>
<div class="side">{_highlight(hl)}</div>
</div></div>
<div id="pg-heads" role="tabpanel" hidden>{_ticker_box()}<div class="cols">{lanes["market"]}{lanes["stocks"]}</div></div>
<div id="pg-x" role="tabpanel" hidden>{lanes["x"]}</div>
<p class="foot">{FOOT}</p>
{HELP}
</div>{watchlist_html("news")}<script>{FILTERS_JS}</script>
<script>var NEWS_SINCE = {since!r}, HEAD_LIMIT = {HEADLINE_LIMIT}, TQ_PICK = {script_json(_picker())};{_JS}{call_card.JS}{_TQ_JS}</script>
</body></html>"""


def render(now: float | None = None, provider_health: dict | None = None) -> Path:
    """Write the board file ``.cache/news_latest.html`` and return its path."""
    return write_artifact(Path(OUTPUT_DIR) / FILENAME, render_html(now, provider_health))
