"""The Welcome page, the dashboard's opening screen (welcome plan §2), in English with Amsterdam times.

Five cards: today's economic calendar in short and the three newest headlines (#673; both read from
``boards/news.duckdb``, nothing copied, the headlines refreshed by a 60 s poll), the earnings of
today and the next trading day, the last stored market closes, and how fresh each job's data is. Store-only: it
reads the two board files and never fetches. The US session clock runs in the page from the session times written
here (``core/calendar``: holidays and early closes included), so it stays right between renders.

Market tiles follow the stat-tile form (dataviz): label, value, signed change against the session before (green
when that direction is good for the reader, red when bad, plain when neither), and a 20-session line in a muted ink
with today's point in the accent.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from revenuechaser.core import calendar as mcal
from revenuechaser.core import rawstore
from revenuechaser.core.config import OUTPUT_DIR
from revenuechaser.core.reporting_common import THEME_CSS, THEME_JS, help_html, write_board
from revenuechaser.module_news import store_reads as news_reads
from revenuechaser.module_news.calendar import AMS, local_day
from revenuechaser.module_news.report import (WEEKDAYS, _head_li, dated, day_label, dots_html, esc, hm, ipo_line,
                                              ipo_rows, long_date, vals_html)
from revenuechaser.module_welcome import store_reads, widgets
from revenuechaser.module_welcome.build import FILE_LABELS, NY, UNKNOWN_SESSION, earnings_days
from revenuechaser.rcdata import read

FILENAME = "welcome_latest.html"
SESSION_DAYS = 8
FRESH_DAYS = 7
FRESH_LIMIT = 12
HEAD_LIMIT = 3
EARNINGS_PER_DAY = 8
_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

#: series -> (label, up is ..., unit). ``good``/``bad`` colours the change; ``neutral`` leaves it plain.
TILES = (("SPX", "S&P 500", "good", ""), ("VIX", "VIX", "bad", ""), ("US10Y", "US 10-year yield", "neutral", "%"),
         ("MOVE", "MOVE (bond volatility)", "bad", ""))
_SESSION_TEXT = {"premarket": "Pre-market", "afterhours": "After hours",
                 UNKNOWN_SESSION: "Time not confirmed"}


def num(x: float, decimals: int = 2, sign: bool = False) -> str:
    """English number writing: ``6012.5`` -> ``6,012.50``; ``sign`` adds ``+`` to a positive value."""
    lead = "-" if x < 0 else ("+" if sign and x > 0 else "")
    return lead + f"{abs(x):,.{decimals}f}"


def _short_date(d) -> str:
    return f"{d.day} {_SHORT[d.month - 1]}"


def _ago(ts: float, now: float) -> str:
    mins = max(0, int((now - float(ts)) // 60))
    if mins < 60:
        return f"{mins} min ago"
    if mins < 48 * 60:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} d ago"


def _open_tab(key: str, text: str) -> str:
    return (f'<button type="button" class="go" onclick="openTab(\'{key}\')">{esc(text)} →</button>')


# ── the cards ────────────────────────────────────────────────────────────────────────────────────────────────────
def _calendar_card(now: float) -> str:
    head = '<section class="card"><h2 class="lbl">Economic calendar · today</h2>'
    if not rawstore.board_db_path("news").exists():
        return head + '<p class="empty">The News board is not built yet.</p></section>'
    today = local_day(now)
    start = datetime(today.year, today.month, today.day, tzinfo=AMS).timestamp()
    # The News board's own reader, not SQL of this card's own (#217): a rename of a news table is one file.
    events = news_reads.live_events_in_window(start, start + 86400 + 3600)
    # An undated FDA window starting today (1 Jan, 1 Apr, ...) is no event of the day (BC-NEWS-F1).
    events = [e for e in events if local_day(e["event_ts"]) == today and dated(e)]
    hl = news_reads.highlight(today.isoformat())
    # A listing day is a US market day, so "today" is New York's, as the earnings card's is (#1855).
    ipo = ipo_line(ipo_rows(), datetime.fromtimestamp(now, NY).date())
    if not events:
        return head + '<p class="empty">Nothing on today\'s calendar.</p>' + ipo + \
            _open_tab("module_news", "See the week") + \
            "</section>"
    body = f'<div class="big">{len(events)} releases today</div>'
    if hl:
        body += (f'<div class="hl"><div class="muted">Highlight · {hm(hl["event_ts"])} '
                 f'{dots_html(hl.get("importance"))}'
                 f'</div><div class="name">{esc(hl["event"])}</div>{vals_html(hl)}</div>')
    hl_key = (hl["event_ts"], hl["event"]) if hl else None
    nxt = [e for e in events if float(e["event_ts"]) >= now and (e["event_ts"], e["event"]) != hl_key][:2]
    if nxt:
        body += '<div class="muted sub">Next up</div><ul class="list">' + "".join(
            f'<li class="row"><span class="t">{hm(e["event_ts"])}</span><span>{esc(e["event"])}</span>'
            f'{dots_html(e.get("importance"))}</li>' for e in nxt) + "</ul>"
    return head + body + ipo + _open_tab("module_news", "News board") + "</section>"


def _headlines_card(now: float) -> tuple[str, float]:
    """The three newest headlines of the last day, either lane, and the newest ``run_at`` the poll starts from."""
    head = '<section class="card"><h2 class="lbl">Latest headlines</h2>'
    rows = (news_reads.headlines_newest(now - 86400, HEAD_LIMIT)
            if rawstore.board_db_path("news").exists() else [])
    since = max((float(r["run_at"]) for r in rows if r.get("run_at") is not None), default=now)
    return (head + f'<p class="empty"{" hidden" if rows else ""}>No headline in the last 24 hours.</p>'
            f'<ul class="list" id="heads-all">{"".join(_head_li(r) for r in rows)}</ul></section>'), since


def _earnings_card(now: float, watchlist: set[str]) -> str:
    days = earnings_days(now)
    rows = store_reads.listed_earnings_rows(days)
    today_ny = datetime.fromtimestamp(now, NY).date()
    out = ['<section class="card"><h2 class="lbl">Earnings · today and the next trading day</h2>']
    if not rows:
        out.append('<p class="empty">No stored earnings for these two days.</p>')
    for d in days:
        got = [r for r in rows if r["earnings_date"] == d]
        got.sort(key=lambda r: (r["ticker"] not in watchlist, -(r.get("expected_move_perc") or 0), r["ticker"]))
        name = ("Today · " if d == today_ny else "") + day_label(d)
        out.append(f'<h3 class="day">{esc(name)} · {len(got)} companies</h3>')
        if not got:
            continue
        out.append('<ul class="list">')
        for r in got[:EARNINGS_PER_DAY]:
            mine = ' <span class="pill">on my list</span>' if r["ticker"] in watchlist else ""
            em = r.get("expected_move_perc")
            move = f'<span class="em">±{esc(num(em * 100, 1) + "%")}</span>' if em is not None else ""
            # The company name the screener row carries, else the spine's (#643 PR 5b); a name neither holds is
            # the ticker on its own, as before.
            name = str(r.get("full_name") or "").strip()
            name_html = f'<span class="muted nm">{esc(name)}</span>' if name else ""
            out.append(f'<li class="row"><span class="tk">{esc(r["ticker"])}</span>{mine}{name_html}'
                       f'<span class="muted">{_SESSION_TEXT.get(r["report_session"], esc(r["report_session"]))}'
                       f'</span>{move}</li>')
        out.append("</ul>")
        if len(got) > EARNINGS_PER_DAY:
            out.append(f'<p class="muted">and {len(got) - EARNINGS_PER_DAY} more companies</p>')
    src = {str(r.get("source_session")) for r in rows if r.get("source_session")}
    stored = f' · as stored on {esc(sorted(src)[-1])}' if src else ""
    out.append(f'<p class="muted note">± = the move the options price in{stored}</p>')
    out.append(_open_tab("module_earnings_radar", "Earnings Radar") + "</section>")
    return "".join(out)


def _spark(values: list[float]) -> str:
    if len(values) < 2:
        return ""
    w, h, pad = 160.0, 36.0, 3.0
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    pts = [(pad + i * (w - 2 * pad) / (len(values) - 1), h - pad - (v - lo) * (h - 2 * pad) / span)
           for i, v in enumerate(values)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    x, y = pts[-1]
    label = f"Last {len(values)} closes: lowest {num(lo)}, highest {num(hi)}"
    return (f'<svg class="spark" viewBox="0 0 {w:.0f} {h:.0f}" role="img" aria-label="{esc(label)}">'
            f'<title>{esc(label)}</title><polyline points="{line}" fill="none" stroke="var(--muted)" '
            f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="var(--amber)"/></svg>')


def _snapshot_card() -> str:
    latest = store_reads.latest_snapshot_by_series()
    tiles = []
    for key, label, up, unit in TILES:
        r = latest.get(key)
        if not r:
            continue
        value = (num(r["close"]) + unit) if unit == "%" else num(r["close"])
        change, direction, delta = r.get("change"), "flat", ""
        if change is not None:
            change = round(change, 2) or 0.0                      # a change that shows as 0.00 is flat
            rising = change > 0
            direction = "neutral" if up == "neutral" or change == 0 else (
                ("good" if rising else "bad") if up == "good" else ("bad" if rising else "good"))
            pct = f' ({num((r.get("change_pct") or 0) * 100, 2, sign=True).lstrip("+-")}%)' \
                if r.get("change_pct") is not None and unit != "%" else ""
            sign = "+" if change > 0 else ("-" if change < 0 else "")
            delta = (f'<div class="delta" data-dir="{direction}">{"▲" if rising else ("▼" if change < 0 else "•")} '
                     f'{sign}{num(abs(change), 2)}{pct}</div>')
        tiles.append(f'<div class="tile"><div class="muted">{esc(label)}</div><div class="val">{esc(value)}</div>'
                     f'{delta}{_spark(json.loads(r.get("spark") or "[]"))}'
                     f'<div class="muted small">{_short_date(r["session_date"])} close</div></div>')
    # With no row the card used to say only "no stored close", which reads as "no data" when the real cause is a
    # builder file that is not there yet (#642 F3, #643 PR 5): ``read.missing`` is that reason, in one line.
    reason = read.missing("market") if not tiles else None
    body = ('<div class="tiles">' + "".join(tiles) + "</div>") if tiles else (
        f'<p class="empty">No stored close{f" ({esc(reason)})" if reason else ""}.</p>')
    return ('<section class="card"><h2 class="lbl">Market · last close</h2>' + body +
            '<p class="muted note">Not a live price: the last stored close and its change against the session '
            'before.</p></section>')


def _freshness_card(now: float) -> str:
    """One row per builder file (avo's D2 of 10 Nov 2026): what it last did, and how long ago.

    Every file the build wrote a row for is listed, problems first, including one whose last finished run is older
    than the card's window: a file that has stopped building is the thing this card exists to show, so it reads
    "no run in 7 days" instead of leaving the row out.
    """
    rows = store_reads.freshness_rows()
    rows = [r for r in rows if r.get("last_finished_at") is not None and r["job"] in FILE_LABELS]
    cutoff = now - FRESH_DAYS * 86400

    def quiet(r):
        return float(r["last_finished_at"]) < cutoff

    def failing(r):
        return (r.get("last_status") in ("error", "gaps") or quiet(r)
                or (r.get("last_failed_at") or 0) >= now - 86400)

    order = list(FILE_LABELS)
    rows.sort(key=lambda r: (not failing(r), order.index(r["job"])))
    head = '<section class="card"><h2 class="lbl">Data freshness · the builder\'s files</h2>'
    if not rows:
        return head + '<p class="empty">No builder run is recorded yet.</p>' + \
            _open_tab("module_settings", "Settings") + \
            "</section>"
    n_bad = sum(1 for r in rows if failing(r))
    out = [head, f'<div class="big">{n_bad} file{"s" if n_bad != 1 else ""} with a problem</div>' if n_bad else
           '<div class="big">All good</div>',
           '<ul class="list">']
    for r in rows[:FRESH_LIMIT]:
        bad = failing(r)
        state = '<span class="st bad">✕ error</span>' if r.get("last_status") == "error" else (
            '<span class="st warn">! missing data</span>' if r.get("last_status") == "gaps" else (
                f'<span class="st warn">! no run in {FRESH_DAYS} days</span>' if quiet(r) else (
                    '<span class="st warn">! error in 24 h</span>' if bad else '<span class="st ok">✓ ok</span>')))
        err = f'<div class="muted small err">{esc(r["last_error"])}</div>' if bad and r.get("last_error") else ""
        out.append(f'<li class="row fr"><div><div class="name">{esc(FILE_LABELS[r["job"]])}</div>{err}</div>'
                   f'{state}<span class="muted small">{_ago(r["last_finished_at"], now)}</span></li>')
    out.append("</ul>" + _open_tab("module_settings", "Settings") + "</section>")
    return "".join(out)


def sessions(now: float) -> list[list[float]]:
    """``[open, close]`` epoch seconds of the US sessions from today's New York date on (early closes included)."""
    d, out = datetime.fromtimestamp(now, NY).date(), []
    if not mcal.is_trading_day(d):
        d = mcal.next_trading_day(d)
    while len(out) < SESSION_DAYS:
        opened = datetime.combine(d, dtime(9, 30), NY).timestamp()
        out.append([opened, mcal.session_close(d).timestamp()])
        d = mcal.next_trading_day(d)
    return out


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1200px;margin:0 auto;padding:16px}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 16px;align-items:flex-end;margin-bottom:12px}
.eyebrow{color:var(--muted);font-size:12px;letter-spacing:.04em;text-transform:uppercase}
h1{margin:2px 0 0;color:var(--bright);font-size:22px}
.clock{display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:0 14px;border-radius:10px;
 border:1px solid var(--border);background:var(--card);color:var(--bright)}
.clock[data-state="open"]{border-color:var(--pos)}
.muted{color:var(--muted);font-size:12.5px}
.small{font-size:12px}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;align-items:start}
.col{display:flex;flex-direction:column;gap:16px}
.card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.lbl{margin:0 0 10px;font-size:12px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);font-weight:600}
.big{font-size:18px;color:var(--bright);font-weight:600;margin-bottom:8px}
.hl{border:1px solid var(--amber);border-radius:10px;background:var(--input-bg);padding:10px 12px;margin-bottom:10px}
.name{color:var(--bright)}
.dots{color:var(--amber);letter-spacing:1px;font-size:11px}
.vals{display:flex;gap:12px;font-size:12.5px;color:var(--muted);flex-wrap:wrap;margin-top:4px}
.vals b{color:var(--fg);font-weight:600}
.sub{margin:4px 0}
.list{list-style:none;margin:0;padding:0}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;min-height:44px;padding:6px 0;
 border-bottom:1px solid var(--border)}
.row.fr{display:grid;grid-template-columns:1fr auto auto;gap:4px 12px}
.t{font-variant-numeric:tabular-nums;color:var(--bright);font-weight:600;min-width:44px}
.tk{color:var(--bright);font-weight:600;min-width:52px}
.pill{font-size:11px;padding:1px 8px;border-radius:999px;border:1px solid var(--amber);color:var(--amber)}
/* The company name beside the ticker (#643 PR 5b): it gives way first, so the session and the move keep their
   place on a phone. */
.nm{flex:1 1 40%;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.em{margin-left:auto;font-variant-numeric:tabular-nums;color:var(--fg)}
.day{margin:12px 0 2px;font-size:13px;color:var(--muted);font-weight:600}
.note{margin:10px 0 0}
.tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.tile{border:1px solid var(--border);border-radius:10px;padding:10px 12px}
.val{font-size:20px;font-weight:600;color:var(--bright);font-variant-numeric:tabular-nums}
.delta{font-size:12.5px;font-variant-numeric:tabular-nums;color:var(--fg)}
.delta[data-dir="good"]{color:var(--pos)}
.delta[data-dir="bad"]{color:var(--neg)}
.spark{display:block;width:100%;height:auto;margin:6px 0 2px}
.st{font-size:12px;white-space:nowrap}
.st.ok{color:var(--pos)}.st.bad{color:var(--neg)}.st.warn{color:var(--amber)}
.err{overflow-wrap:anywhere}
.go{margin-top:12px;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid var(--border);
 background:transparent;color:var(--sky);font:inherit;cursor:pointer}
.go:hover{background:var(--hover-soft)}
.empty{color:var(--muted);margin:6px 0}
.hd{padding:8px 0;border-bottom:1px solid var(--border);overflow-wrap:anywhere}
.hd .tk{min-width:0;margin-left:4px;font-size:11.5px;color:var(--sky)}
[hidden]{display:none!important}
.foot{margin-top:16px;color:var(--muted);font-size:12px}
@media (max-width:900px){.grid{grid-template-columns:minmax(0,1fr)}}
@media (max-width:560px){.wrap{padding:12px}.go{width:100%}}
"""

_JS = """
function openTab(key){
  try{ parent.postMessage({type:'rc-open-tab', key:key}, location.origin); }catch(e){}
}
function _amsHM(t){
  return new Date(t * 1000).toLocaleTimeString('en-GB', {timeZone:'Europe/Amsterdam', hour:'2-digit', minute:'2-digit'});
}
function _amsDay(t){
  return new Date(t * 1000).toLocaleDateString('en-GB', {timeZone:'Europe/Amsterdam', weekday:'long'});
}
function _left(s){
  var m = Math.max(0, Math.round(s / 60)), h = Math.floor(m / 60);
  return (h ? h + ' h ' : '') + (m % 60) + ' min';
}
function sessionClock(){
  var el = document.getElementById('clock'); if(!el) return;
  var now = Date.now() / 1000, text = 'No session data (refresh the page)', state = 'closed';
  for(var i = 0; i < SESSIONS.length; i++){
    var o = SESSIONS[i][0], c = SESSIONS[i][1];
    if(now >= o && now < c){ state = 'open'; text = 'US market open · ' + _left(c - now) + ' to the close (' + _amsHM(c) + ')'; break; }
    if(now < o){
      state = (o - now < 5.5 * 3600) ? 'pre' : 'closed';
      text = (state === 'pre' ? 'Pre-market · ' + _left(o - now) + ' to the open'
                               : 'US market closed · opens ' + _amsDay(o)) + ' ' + _amsHM(o);
      break;
    }
  }
  el.setAttribute('data-state', state); el.textContent = text;
}
sessionClock(); setInterval(sessionClock, 30000);
function headsPoll(){
  fetch('/api/news/headlines?since=' + HEADS_SINCE, {cache: 'no-store'}).then(function(r){ return r.json(); })
    .then(function(d){
      var ul = document.getElementById('heads-all'); if(!d || !d.ok || !ul) return;
      d.rows.slice().reverse().forEach(function(r){
        HEADS_SINCE = Math.max(HEADS_SINCE, r.run_at);
        if(document.querySelector('[data-hid="' + r.headline_id + '"]')) return;
        var li = document.createElement('li'); li.className = 'hd'; li.setAttribute('data-hid', r.headline_id);
        li.setAttribute('data-at', r.published_at);
        var m = document.createElement('div'); m.className = 'muted';
        m.textContent = r.hm + (r.tickers.length ? ' · ' + r.tickers.slice(0, 4).join(' ') : ' · Market');
        var h = document.createElement('div'); h.textContent = r.headline;
        li.appendChild(m); li.appendChild(h);
        var kids = ul.children, i = 0;          // by publish time: a re-stored older story never jumps the newer ones
        while(i < kids.length && parseFloat(kids[i].getAttribute('data-at')) > r.published_at) i++;
        ul.insertBefore(li, kids[i] || null);
      });
      while(ul.children.length > 3) ul.removeChild(ul.lastChild);
      if(ul.children.length){ var e = ul.parentNode.querySelector('.empty'); if(e) e.hidden = true; }
    }).catch(function(){});
}
setInterval(headsPoll, 60000);
"""


HELP = help_html(
    "<p>The day in short: today's economic calendar, the companies reporting earnings today and on the next "
    "trading day, the last close of SPX, VIX, MOVE and the US 10-year yield, and when each job last ran.</p>"
    "<p><b>Fetch</b> updates <code>boards/welcome.duckdb</code> incrementally from stored data and makes no "
    "network call. <b>Refresh</b> only redraws the page.</p>")


def render_html(now: float | None = None, *, watchlist: set[str]) -> str:
    now = time.time() if now is None else now
    today = local_day(now)
    heads, heads_since = _headlines_card(now)
    left = _calendar_card(now) + heads + _earnings_card(now, watchlist)
    right = _snapshot_card() + _freshness_card(now)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Today</title><script>{THEME_JS}</script><style>{THEME_CSS}{_CSS}</style></head>
<body><div class="wrap">
<header class="top"><div><div class="eyebrow">RevenueChaser · Today</div><h1>{long_date(today)}</h1>
<div class="muted">{WEEKDAYS[today.weekday()]} · times Amsterdam · page built at {hm(now)}</div></div>
<div class="clock" id="clock" role="status" data-state="closed">US session</div></header>
<div class="grid"><div class="col">{left}</div><div class="col">{right}</div></div>
<p class="foot">Built from stored data, no network call · Source: Unusual Whales, Yahoo, FRED</p>
{HELP}
</div><script>var SESSIONS = {json.dumps(sessions(now))};var HEADS_SINCE = {heads_since!r};{_JS}</script></body></html>"""


def render(now: float | None = None, *, watchlist: set[str]) -> Path:
    """Write the board file ``.cache/welcome_latest.html`` and return its path.

    With it, the v2 envelope and the macro widget parts (#1820): the page itself reads neither, so it is unchanged.
    """
    now = time.time() if now is None else now
    built = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    parts = widgets.parts(now)
    # The data's own newest session; the calendar's as-of is the build time, not a market session.
    asof = max((str(p["as_of"]) for k, p in parts.items() if p.get("as_of") and k != widgets.CALENDAR),
               default=built)
    return write_board(Path(OUTPUT_DIR) / FILENAME, render_html(now, watchlist=watchlist),
                       widgets.payload(parts, built), board="module_welcome", asof=asof, extras=parts)
