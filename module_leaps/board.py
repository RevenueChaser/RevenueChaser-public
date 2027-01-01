"""The LEAPS board (#746): far-dated contracts, every name, and how much of a day's volume opened positions.

One session at a time, read from ``option_far_contract`` (``rcdata.read.far_contracts``). From 7 Dec 2026 on the
``thetadata/far_contracts`` dataset builds it from ThetaData's evening read, from 17:20 New York: every contract 183
days or more from expiry with volume on the day (avo 10 Dec 2026; IBKR's snapshot, #746 step 6, is the second
choice, and a session served from it says IBKR). The sessions before it are
Unusual Whales' (``uw/far_contracts``, $50k premium or more, until 30 Nov 2026) and stay as source ``uw``; a session
is one source's alone (``tables.Table.owner``), and the board names it (``SOURCES``, #1779). For each contract the
board shows the day's volume (and UW's premium), open interest before and after, and the **opened share**:

    (next session's open interest - open interest) / the day's volume

+1 means the volume became new positions, 0 that positions changed hands, -1 that positions were closed. It is a
measurement, not a label. Until ``MIN_SESSIONS`` sessions are stored and tested the board says "Collecting" and
ranks nothing on its own: the default sort is premium.

Read-only and rendered in memory on every load: the board fetches nothing, writes nothing to ``.cache`` and reads
no old table. The design is the mock avo approved on 12 Nov 2026 (14:14 Amsterdam, "Tamam uygundur"): theme D,
cards on a phone, a table-like row from 900 px, the shared watch-list pair before the ticker, value and change
stacked in one cell, one data colour for the bar, and amber for warnings only.
"""
from __future__ import annotations

import html
import re
from datetime import date

from revenuechaser.core.html_safe import script_json
from revenuechaser.core.reporting_common import THEME_CSS, THEME_JS, help_html, watchlist_html
from revenuechaser.rcdata import read

BOARD = "leaps"          # the X-RC-Panel value of its watch-list pair, as before (#730)
MIN_SESSIONS = 20
#: False until #746 step 6 shows the opened share says something about the following weeks; only then may the
#: board rank by it.
TESTED = False
PAGE_ROWS = 100
#: The Prints view (#746, avo 4 Dec 2026 "Onay"): the session's single prints of far-dated contracts from
#: ``option_far_print`` (``rcdata.read.far_prints``), this premium and up; the page's own picker starts at
#: ``PRINT_DEFAULT`` and offers ``PRINT_FLOORS``.
PRINT_FLOOR = 100_000
PRINT_DEFAULT = 250_000
PRINT_FLOORS = (100_000, 250_000, 1_000_000)
# UW's issue_type for an index option; these roots are index products whatever the field says.
INDEX_ROOTS = frozenset({"SPX", "SPXW", "RUT", "RUTW", "VIX", "VIXW", "NDX", "NDXP", "XSP", "DJX", "OEX", "XEO"})
_OCC = re.compile(r"^(?P<root>[A-Z0-9.]{1,6})(?P<y>\d{2})(?P<m>\d{2})(?P<d>\d{2})(?P<cp>[CP])(?P<k>\d{8})$")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
#: How the board names a session's source (#1779): the picker's short tag, the counts line, the header's scope and
#: when the open interest of the next session is read.
SOURCES = {
    "ibkr": {"tag": "IBKR", "line": "Source: IBKR, read each evening",
             "scope": "183+ days · every contract with volume · every name"},
    # avo 10 Dec 2026: the far contracts move to ThetaData (``thetadata/far_contracts``), read the same way.
    "thetadata": {"tag": "ThetaData", "line": "Source: ThetaData, read each evening",
                  "scope": "183+ days · every contract with volume · every name"},
    "uw": {"tag": "UW", "line": "Source: Unusual Whales (ended 6 Dec 2026)",
           "scope": "183+ days · $50k+ premium · every name"},
}


def product_of(ticker, issue_type) -> str:
    """``stocks``, ``etfs`` or ``index``: the board's three groups, from the row's own field (UW's ``issue_type``;
    IBKR rows have none). ``payload`` then lets the spine's ``etf`` table decide what is a fund (#1998)."""
    kind = str(issue_type or "").strip().lower()
    if str(ticker or "").upper() in INDEX_ROOTS or kind == "index":
        return "index"
    if kind in ("etf", "etn", "etp", "fund"):
        return "etfs"
    return "stocks"


def _strike_text(k) -> str:
    k = float(k)
    return f"{k:,.0f}" if k == int(k) else f"{k:,.2f}".rstrip("0").rstrip(".")


def _expiry_text(d: date) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def partner_label(symbol) -> str:
    """``NVDA271217C00100000`` -> ``C100 Dec 2027``: a roll partner, short enough for a chip."""
    m = _OCC.match(str(symbol or ""))
    if not m:
        return str(symbol or "")
    try:        # month 13 raised IndexError and month 00 read as Dec (#2244 xs2-29-I4); the date rule of core.options
        expiry = date(2000 + int(m["y"]), int(m["m"]), int(m["d"]))
    except ValueError:
        return str(symbol)
    k = int(m["k"]) / 1000
    return f"{m['cp']}{_strike_text(k)} {_MONTHS[expiry.month - 1]} {expiry.year}"


def _num(v):
    return None if v is None else float(v)


def _int(v):
    return None if v is None else int(v)


def _bid_share(r: dict):
    """``bid_side_volume / volume``, as the builder computes ``ask_share``: raw, no bought/sold word (D5 A)."""
    bid, vol = r.get("bid_side_volume"), r.get("volume")
    return None if bid is None or not vol else float(bid) / float(vol)


def row_of(r: dict) -> dict:
    """One stored contract as the page's compact row (short keys: the payload carries thousands)."""
    exp = r["expiry"]
    side = "C" if str(r.get("option_type") or "").lower().startswith("c") else "P"
    return {
        "t": r["ticker"], "sym": r["option_symbol"], "side": side,
        "con": f"{'Call' if side == 'C' else 'Put'} {_strike_text(r['strike'])} · {_expiry_text(exp)}",
        "dte": _int(r.get("days_to_expiry")), "prod": product_of(r["ticker"], r.get("issue_type")),
        "prem": _num(r.get("premium")), "vol": _int(r.get("volume")),
        "oi": _int(r.get("open_interest")), "next": _int(r.get("oi_next")), "chg": _int(r.get("oi_change")),
        "st": r.get("oi_status") or "pending", "share": _num(r.get("opened_share")),
        "ask": _num(r.get("ask_share")), "bid": _bid_share(r), "multi": _num(r.get("multileg_share")),
        "out": bool(r.get("out_of_range")), "roll": partner_label(r["roll_partner"]) if r.get("roll") else None,
    }


def _ny_time(text) -> str | None:
    """``HH:MM`` New York of a print's ``executed_at`` (UTC ISO text), or None."""
    from datetime import datetime
    from revenuechaser.core import calendar
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(calendar.NY).strftime("%H:%M")


def print_of(r: dict) -> dict:
    """One stored far print as the page's compact row."""
    side = "C" if str(r.get("option_type") or "").lower().startswith("c") else "P"
    return {"t": r["ticker"], "side": side, "prod": product_of(r["ticker"], None),
            "con": f"{'Call' if side == 'C' else 'Put'} {_strike_text(r['strike'])} · {_expiry_text(r['expiry'])}"
            if r.get("expiry") and r.get("strike") is not None else str(r.get("option_symbol") or ""),
            "prem": _num(r.get("premium")), "size": _int(r.get("size")), "at": r.get("side"),
            "iv": _num(r.get("implied_volatility")), "time": _ny_time(r.get("executed_at"))}


def payload(session_date=None, tickers=None) -> dict | None:
    """What the page draws for one session; ``None`` while no session is stored. An unknown ``session_date``
    falls back to the newest session rather than an empty board. ``tickers`` reads those names' rows only (the v2 ticker
    page); the counts stay the whole session's."""
    sessions = read.far_contract_sessions()
    if not sessions:
        return None
    days = [s["session_date"] for s in sessions]
    chosen = session_date if session_date in days else days[0]
    info = sessions[days.index(chosen)]
    # #746 step 6 (avo 5 Dec 2026): the 20 count IBKR sessions only; UW's stay visible but are another source.
    measured = sum(1 for s in sessions if s.get("ibkr_matched"))
    source = info.get("source") if info.get("source") in SOURCES else "uw"
    # IBKR gives no premium (#1778): its sessions list the largest volume first.
    big = "prem" if source == "uw" else "vol"
    rows = sorted((row_of(r) for r in read.far_contracts(chosen, tickers=tickers)),
                  key=lambda x: (-(x[big] or 0), x["t"], x["sym"]))
    # The spine's word on a fund (decision SP1: the spine owns ETF identity). Its whole ``etf`` table
    # (``read.etf_tickers``, #1998) says what is a fund whatever the row's own field says: IBKR rows and UW's prints
    # carry no ``issue_type`` at all, and UW sent BRZU and BSOL as stocks (17 Nov 2026). ``etf_class`` (#1031, the
    # ETFs of ``my_universe`` only) marks a leveraged, option-income or synthetic one so the page hides it until its
    # filter is switched on (avo's B). An index root stays Index. No spine file: the row's own group stands.
    prints = [print_of(r) for r in read.far_prints(chosen, tickers=tickers, min_premium=PRINT_FLOOR)]
    names = {r["t"] for r in rows} | {p["t"] for p in prints}
    funds = {c["ticker"]: bool(c.get("hidden_by_default")) for c in read.etf_class(names)}
    etfs = read.etf_tickers(names) | set(funds)
    for r in rows + prints:
        if r["t"] in etfs and r["prod"] != "index":
            r["prod"] = "etfs"
            if r["t"] in funds:
                r["lev"] = funds[r["t"]]
    return {
        # A session counts once its open interest is read: a sweep alone (pending) or a read that all went stale
        # holds no opened share.
        "session": chosen.isoformat(), "source": source, "source_line": SOURCES[source]["line"], "stored": measured, "min_sessions": MIN_SESSIONS,
        "collecting": measured < MIN_SESSIONS, "tested": TESTED,
        "sessions": [{"date": s["session_date"].isoformat(), "contracts": s["contracts"],
                      "source": s.get("source") if s.get("source") in SOURCES else "uw"} for s in sessions],
        "counts": {"contracts": info["contracts"], "names": info["tickers"], "matched": info["matched"],
                   "pending": info["pending"], "no_own": info.get("no_own") or 0,
                   "stale": info["stale"] + info["missing"] - (info.get("no_own") or 0)},
        "rows": rows, "prints": prints, "print_default": PRINT_DEFAULT,
    }


#: What the board says while no session is stored; the page adds the hint under it.
EMPTY_MESSAGE = "No data yet: the first session is still being collected."
EMPTY_HINT = ("This board reads far-dated contracts (183 days or more, every contract with volume) from the builder's "
              "thetadata/far_contracts dataset, which reads each session's open interest and volume from ThetaData "
              "from 17:20 New York. The first session appears once that read has run. Issue #746.")


def v2_answer(session_date=None) -> dict:
    """v2's LEAPS screen, drawn from the same :func:`payload` as v1's page, with the words v1 writes on the server:
    the scope and source lines, each session's label, the help, and the empty page's own sentences."""
    data = payload(session_date)
    if data is None:
        return {"ok": True, "session": None, "message": EMPTY_MESSAGE, "hint": EMPTY_HINT, "help": _help_lines()}
    return {"ok": True, **data, "scope": SOURCES[data["source"]]["scope"], "print_floors": list(PRINT_FLOORS),
            "sessions": [{**s, "label": session_label(s)} for s in data["sessions"]], "help": _help_lines()}


def _help_lines() -> list[str]:
    """The help's paragraphs as plain text."""
    return [html.unescape(re.sub(r"<[^>]+>", "", p)) for p in HELP_TEXT.split("<p>")[1:]]


def parse_session(text) -> date | None:
    try:
        return date.fromisoformat(str(text)) if text else None
    except ValueError:
        return None


HELP_TEXT = (
    "<p><b>Opened share</b> = (next session's open interest − open interest) ÷ the day's volume. +1: the volume "
    "became new positions. 0: positions changed hands. −1: positions were closed. Beyond ±1, open interest moved "
    "more than the day's volume, which trading alone cannot do: an exercise, an adjustment or a data error.</p>"
    "<p><b>From 7 Dec 2026, ThetaData:</b> every contract 183 days or more from expiry with volume on the day, every "
    "name that lists one. Each session's open interest and volume are read that evening from 17:20 New "
    "York; the next session's evening read gives the open interest after it. <b>Stale</b> means that read did not "
    "come in time, <b>missing</b> that it came without the contract, so no share is shown. A contract without open "
    "interest on the day itself has no share either. ThetaData gives no premium, "
    "no side and no multi-leg split, so those cells show –, and the list is ordered by volume.</p>"
    "<p><b>Before, Unusual Whales</b> (the session picker marks each session UW or ThetaData): contracts with $50k "
    "premium or more, open interest read the next trading morning. UW ended on 6 Dec 2026; its sessions stay as "
    "an archive and do not count toward the 20.</p>"
    "<p>A <b>possible roll</b> pairs a closing contract with an opening one of the same name and side on the same "
    "day, by volume alone: two legs of a spread can look the same.</p>"
    "<p><b>At ask</b> and <b>at bid</b> (UW sessions only) are the shares of the day's volume UW put at the ask and "
    "at the bid; the rest traded between them. <b>Names</b> folds a name's contracts into sums: premium, volume and "
    "open interest change. <b>My lists</b> shows only names on your watch lists; the store keeps every name.</p>"
    "<p>Not answered here: who traded, and whether the opener bought or sold. Until 20 sessions are stored "
    "and tested the board shows raw numbers only, with no ranking or label.</p>"
    "<p><b>Prints</b> lists single trades of these far-dated contracts from the end of the session, $100k premium "
    "and up, largest first. Only the last 1,500 or so trades of a session were stored, so a larger trade earlier in "
    "the day can be missing. They are Unusual Whales', so only for UW's sessions (up to 30 Nov 2026). "
    "<b>At ask</b> / <b>at bid</b> / <b>mid</b> is UW's side tag: an estimate, not who bought.</p>"
    "<p>There is no <b>Fetch</b> on this tab: the builder reads each session on its evening, hourly, on its own "
    "schedule. <b>Refresh</b> redraws the page from the stored table; it calls no provider.</p>")
HELP = help_html(HELP_TEXT)

_CSS = """
body{margin:0;background:var(--bg);color:var(--fg);font:var(--fs-base)/1.4 var(--font-sans);font-variant-numeric:tabular-nums}
.lp{max-width:1600px;margin:0 auto;padding:var(--sp-3);display:flex;flex-direction:column;gap:var(--sp-2);box-sizing:border-box}
.lp *{box-sizing:border-box}
.lp-muted{color:var(--muted)}
.lp-top{display:flex;align-items:center;gap:var(--sp-3);flex-wrap:wrap}
.lp-top h1{margin:0;font-size:var(--fs-lg);font-weight:600;color:var(--bright)}
.lp-top .sub{font-size:var(--fs-xs);color:var(--muted)}
.lp-collect{display:flex;align-items:center;gap:var(--sp-2);margin-left:auto;font-size:var(--fs-sm);color:var(--bright)}
.lp-track{position:relative;width:96px;height:6px;border-radius:var(--r-pill);background:var(--grid)}
.lp-track>i{position:absolute;top:0;bottom:0;left:0;border-radius:var(--r-pill);background:var(--data-1)}
.lp-controls{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-2)}
.lp-controls>#lp-session,.lp-seg,.lp-counts{grid-column:1/-1}
.lp-seg.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.lp input[type=search]{height:var(--touch);border-radius:var(--r-sm);border:1px solid var(--input-border);
  background:var(--input-bg);color:var(--bright);padding:0 var(--sp-2);font:500 var(--fs-sm) var(--font-sans);min-width:0}
.lp input:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.lp-open{align-self:flex-start;min-height:var(--touch);margin:-10px 0;padding:0;border:0;background:none;cursor:pointer;
  font:600 var(--fs-base) var(--font-sans);color:var(--accent);text-align:left}
.lp-open:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.c-x.three{grid-template-columns:repeat(3,minmax(0,1fr))}
.c-x.two{grid-template-columns:repeat(2,minmax(0,1fr))}
.lp-pick{display:contents}
.lp select{height:var(--touch);border-radius:var(--r-sm);border:1px solid var(--input-border);background:var(--input-bg);
  color:var(--bright);padding:0 var(--sp-2);font:500 var(--fs-sm) var(--font-sans);min-width:0}
.lp-seg{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:2px;padding:2px;border-radius:var(--r-sm);
  background:var(--card-2);border:1px solid var(--border)}
.lp-seg button{min-height:var(--touch);border:0;border-radius:var(--r-sm);background:transparent;color:var(--fg);cursor:pointer;
  font:500 var(--fs-sm) var(--font-sans)}
.lp-seg button[aria-pressed="true"]{background:var(--accent-soft);color:var(--accent);font-weight:600}
.lp-seg button span{color:var(--muted);font-weight:400;margin-left:4px;font-size:var(--fs-xs)}
.lp-counts{display:flex;flex-wrap:wrap;gap:2px var(--sp-3);font-size:var(--fs-xs);color:var(--muted)}
.lp-counts b{color:var(--bright);font-weight:600}
.lp-counts .warn b{color:var(--amber)}
.lp button:focus-visible,.lp select:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.lp-head{display:none}
.lp-rows{display:flex;flex-direction:column;gap:var(--sp-2)}
.ct{display:grid;grid-template-columns:auto minmax(0,1fr) auto;grid-template-areas:"w n p" "s s s" "x x x";
  gap:var(--sp-2);align-items:center;padding:var(--sp-2) var(--sp-3);border-radius:var(--r-md);background:var(--card);
  border:1px solid var(--border)}
.c-w{grid-area:w}.c-n{grid-area:n;min-width:0}.c-p{grid-area:p}.c-s{grid-area:s}.c-x{grid-area:x}.c-f{grid-column:1/-1}
.c-n{display:flex;flex-direction:column;min-width:0}
.c-n b,.c-p b{font-size:var(--fs-base);font-weight:600;color:var(--bright)}
.c-n span{font-size:var(--fs-xs);color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.c-p{text-align:right}
/* The "add to list" bookmark (watch lists, step 5): the shared component draws it; the board only sizes it,
   28 px with a mouse, 44 px on a touch screen. */
.lp .rc-watch{margin:0;flex:none}
.lp .rc-watch button{min-width:28px;min-height:28px;height:28px;padding:0 4px;border-radius:var(--r-sm)}
.lp .rc-watch button svg{width:12px;height:12px}
@media (pointer:coarse){.lp .rc-watch button{min-width:36px;min-height:36px;height:36px}}
.sh{display:flex;align-items:center;gap:var(--sp-2)}
.sh .lab{font-size:var(--fs-xs);color:var(--muted);flex:none}
.sh .val{font-size:var(--fs-base);font-weight:700;color:var(--bright);width:48px;text-align:right;flex:none}
.sh .bar{position:relative;flex:1;height:6px;border-radius:var(--r-pill);background:var(--grid)}
.sh .bar i{position:absolute;top:0;bottom:0;border-radius:var(--r-pill);background:var(--data-1)}
.sh .bar s{position:absolute;top:-3px;bottom:-3px;left:50%;width:1px;background:var(--muted)}
.note{display:flex;gap:var(--sp-2);align-items:center;padding:2px var(--sp-2);border-radius:var(--r-sm);
  font-size:var(--fs-xs);background:var(--card-2);color:var(--fg)}
.note i{width:6px;height:6px;flex:none;border-radius:var(--r-pill);background:var(--muted)}
.note.warn{background:var(--amber-soft);color:var(--amber)}
.note.warn i{background:var(--amber)}
.c-x{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:var(--sp-2)}
.c-x div{display:flex;flex-direction:column;min-width:0}
.c-x small{font-size:var(--fs-xs);color:var(--muted)}
.c-x b{font-size:var(--fs-sm);font-weight:600;color:var(--bright);overflow-wrap:anywhere}
.c-x em{font-style:normal;font-size:var(--fs-xs);color:var(--muted);white-space:nowrap}
.c-x em:empty{display:none}
.c-f{display:flex;flex-wrap:wrap;gap:4px}
.c-f:empty{display:none}
.chip{padding:1px var(--sp-2);border-radius:var(--r-sm);font-size:var(--fs-xs);font-weight:500;background:var(--accent-soft);
  color:var(--accent)}
.chip.warn{background:var(--amber-soft);color:var(--amber)}
.lp-more,.lp-index{min-height:var(--touch);border-radius:var(--r-md);border:1px dashed var(--input-border);
  background:transparent;color:var(--fg);font:500 var(--fs-sm) var(--font-sans);padding:var(--sp-2) var(--sp-3);
  cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:var(--sp-2);text-align:left}
.lp-more[hidden],.lp-index[hidden]{display:none}
.lp-empty{padding:var(--sp-5);text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:var(--r-md)}
@media (min-width:900px){
  .lp{padding:var(--sp-4) var(--sp-5);gap:var(--sp-3)}
  .lp-controls{display:flex;flex-wrap:wrap;align-items:center;gap:var(--sp-2)}
  .lp-controls>#lp-session{min-width:240px}
  .lp-controls>#lp-q{width:160px}
  .lp-seg{display:flex}.lp-seg button{padding:0 var(--sp-3)}
  .lp-counts{margin-left:auto}
  .lp-table{border-radius:var(--r-md);background:var(--card);border:1px solid var(--border);overflow:hidden}
  .lp-head,.ct{display:grid;grid-template-columns:60px minmax(0,1.7fr) 64px minmax(0,1.3fr) minmax(0,2fr) minmax(0,1.1fr);
    grid-template-areas:"w n p s x f";gap:var(--sp-3);padding:4px var(--sp-3);align-items:center}
  .lp-head{font-size:var(--fs-xs);color:var(--muted);background:var(--card-2);border-bottom:1px solid var(--border);
    padding-top:6px;padding-bottom:6px;text-align:center}
  /* Cell grid (rules/ui-design.md): the leftmost cell left, middle cells centred, the rightmost cell right. */
  .lp-head>:first-child{text-align:left}.lp-head>:last-child{text-align:right}
  .lp-head .x{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:var(--sp-2)}
  .lp-head .x.three{grid-template-columns:repeat(3,minmax(0,1fr))}
  .lp-head .x.two{grid-template-columns:repeat(2,minmax(0,1fr))}
  .lp-head[hidden]{display:none}
  .lp-rows{gap:0}
  .ct{min-height:40px;border:0;border-bottom:1px solid var(--border);border-radius:0;background:transparent}
  .ct:hover{background:var(--hover-faint)}
  .c-n{flex-direction:row;align-items:baseline;justify-content:center;gap:var(--sp-2)}
  .c-p{text-align:center}.c-s .note{justify-content:center}
  /* The header row is aria-hidden: the per-cell names stay for screen readers, hidden only from sight. */
  .ct .sh .lab,.c-x small{position:absolute;width:1px;height:1px;margin:-1px;overflow:hidden;clip:rect(0 0 0 0);
    white-space:nowrap}
  .c-x div{align-items:center}
  .c-x b{font-weight:500}
  .c-f{grid-area:f;justify-content:flex-end}
}
"""

_JS = r"""
var LP = {view: 'contracts', product: 'stocks', side: 'all', sort: LP_DATA.source !== 'uw' ? 'volume' : 'premium', q: '', list: '', lev: false, shown: PAGE_ROWS,
          min: LP_DATA.print_default || 250000};
var LP_AT = {ask: 'At ask', bid: 'At bid', mid: 'Mid'};
function lpPrintCard(p){
  var e = rcEsc, stats = [['Time (NY)', p.time || '–'], ['Size', lpInt(p.size)], ['IV', lpPct(p.iv)]];
  return '<article class="ct pr"><div class="c-w">' + rcWatchButtons(p.t) + '</div>' +
    '<div class="c-n"><b>' + e(p.t) + '</b><span>' + e(p.con) + '</span></div>' +
    '<div class="c-p" title="Premium"><b>' + lpMoney(p.prem) + '</b></div>' +
    '<div class="c-s"><div class="note" title="UW\'s side tag: an estimate, not who bought"><span>' +
    e(LP_AT[p.at] || 'No side') + '</span></div></div><div class="c-x three">' + stats.map(function(s){
      return '<div><small>' + s[0] + '</small><b>' + e(s[1]) + '</b><em></em></div>'; }).join('') + '</div></article>';
}
function lpMoney(v){ if(v == null) return '–'; var a = Math.abs(v);
  if(a >= 1e9) return '$' + (v / 1e9).toFixed(1) + 'B'; if(a >= 1e6) return '$' + (v / 1e6).toFixed(1) + 'M';
  if(a >= 1e3) return '$' + Math.round(v / 1e3) + 'k'; return '$' + Math.round(v); }
function lpInt(v){ return v == null ? '–' : Math.round(v).toLocaleString('en-US'); }
function lpSigned(v){ return v == null ? '' : (v > 0 ? '+' : v < 0 ? '−' : '') + lpInt(Math.abs(v)); }
function lpPct(v){ return v == null ? '–' : Math.round(v * 100) + '%'; }
function lpShare(v){ return (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2); }
function lpBar(v){ var c = Math.max(-1, Math.min(1, v)), w = Math.abs(c) * 50;
  return 'left:' + (c >= 0 ? 50 : 50 - w) + '%;width:' + w + '%'; }
// When and where the next session's open interest is read depends on the session's source (#1779).
var LP_TAG = LP_DATA.source === 'thetadata' ? 'ThetaData, from 17:20 New York' : 'IBKR, from 16:15 New York';
var LP_IBKR = LP_DATA.source !== 'uw';   // IBKR and ThetaData: both read each evening, volume, no premium
var LP_NOTES = LP_IBKR ? {
  pending: ['', 'Open interest is read on the next session\'s evening (' + LP_TAG + ').', 'Read next evening'],
  stale: ['warn', 'Stale: the next session\'s evening passed without reading this contract, so no share is shown.', 'Stale: not read in time'],
  missing: ['warn', 'Missing: the next evening\'s snapshot finished without this contract, so no share is shown.', 'Missing from next read'],
  noown: ['', 'No open interest for this day from the provider, so no share is shown.', 'No open interest that day'],
  noshare: ['', 'Open interest was read, but the day has no volume to divide by, so no share is shown.', 'No volume: no share'],
  unread: ['', 'The next evening\'s snapshot had the contract without an open interest, so no share is shown.', 'Open interest not read']} : {
  pending: ['', 'Open interest is read the next trading morning from 07:30 New York (UW).', 'Read next morning, 07:30 NY'],
  stale: ['warn', 'Stale: the next-morning read did not line up with this session, so no share is shown.', 'Stale: read did not match'],
  missing: ['warn', 'Missing: the contract was not in the next-morning chain, so no share is shown.', 'Missing from next chain'],
  noown: ['', 'No open interest for this day from the provider, so no share is shown.', 'No open interest that day'],
  noshare: ['', 'Open interest was read, but the day has no volume to divide by, so no share is shown.', 'No volume: no share'],
  unread: ['', 'The contract was in the next-morning chain without an open interest, so no share is shown.', 'Open interest not read']};
function lpCard(r){
  var e = rcEsc, mid;
  if(r.st === 'matched' && r.share != null){
    mid = '<div class="sh"><span class="lab">Opened</span><div class="bar" role="img" aria-label="Opened share ' +
      lpShare(r.share) + ' on a scale from minus 1 to plus 1"><s></s><i style="' + lpBar(r.share) + '"></i></div>' +
      '<b class="val">' + lpShare(r.share) + '</b></div>';
  } else {
    var n = LP_NOTES[r.st !== 'matched' ? (r.oi == null ? 'noown' : r.st) : r.next == null ? 'unread' : 'noshare'] || LP_NOTES.pending;
    mid = '<div class="note ' + n[0] + '" title="' + e(n[1]) + '"><i aria-hidden="true"></i><span>' + e(n[2]) +
      '</span></div>';
  }
  var oiSub = r.st === 'matched' && r.chg != null ? lpSigned(r.chg) : (r.st === 'pending' ? (LP_IBKR ? 'next evening' : 'next morning') : '?');
  var stats = [['Volume', lpInt(r.vol), ''], ['Open int.', r.st === 'matched' && r.next != null ? lpInt(r.next) : lpInt(r.oi), oiSub,
                'Open interest before: ' + lpInt(r.oi)],
               ['At ask', lpPct(r.ask), ''], ['At bid', lpPct(r.bid), ''], ['Multi-leg', lpPct(r.multi), '']];
  if(LP_IBKR) stats = stats.slice(0, 2);   // IBKR and ThetaData carry no side split: no column of dashes (#2268 F8)
  var flags = (r.out ? '<span class="chip warn">Beyond ±1</span>' : '') +
              (r.roll ? '<span class="chip">Possible roll ↔ ' + e(r.roll) + '</span>' : '');
  return '<article class="ct" data-sym="' + e(r.sym) + '"><div class="c-w">' + rcWatchButtons(r.t) + '</div>' +
    '<div class="c-n"><b>' + e(r.t) + '</b><span>' + e(r.con) + '</span></div>' +
    '<div class="c-p" title="Premium"><b>' + lpMoney(r.prem) + '</b></div><div class="c-s">' + mid + '</div>' +
    '<div class="c-x' + (LP_IBKR ? ' two' : '') + '">' + stats.map(function(s){ return '<div' + (s[3] ? ' title="' + e(s[3]) + '"' : '') +
      '><small>' + s[0] + '</small><b>' + e(s[1]) +
      '</b><em>' + e(s[2]) + '</em></div>'; }).join('') + '</div>' + (flags ? '<div class="c-f">' + flags + '</div>' : '') +
    '</article>';
}
var LP_SORTS = {
  premium: function(r){ return -(r.prem || 0); },
  share: function(r){ return r.share == null ? Infinity : -r.share; },
  volume: function(r){ return -(r.vol || 0); },
  change: function(r){ return r.chg == null ? Infinity : -r.chg; }  // the largest rise first, falls last
};
function lpOnList(t){
  if(!LP.list) return true;
  return RC_WATCH.lists.some(function(l){ return (LP.list === '*' || l.id === LP.list) && l.has[t]; });
}
// Side, search, "My lists" (D2 A) and the leveraged funds (hidden until switched on): display filters only, the
// store keeps every name. A search for a ticker shows it whatever the switch says.
function lpSided(r){ return (LP.side === 'all' || r.side === LP.side) && (!LP.q || r.t.indexOf(LP.q) === 0) && lpOnList(r.t)
  && (LP.lev || LP.q || !r.lev); }
function lpSorted(rows){
  // Prints are always largest premium first: the sorts of the contracts do not apply to a single trade.
  var key = LP_SORTS[LP.view === 'prints' ? 'premium' : LP.view === 'names' && LP.sort === 'share'
                     ? (LP_IBKR ? 'volume' : 'premium') : LP.sort]
            || LP_SORTS.premium;
  return rows.map(function(r, i){ return [key(r), i, r]; }).sort(function(a, b){
    return a[0] - b[0] || a[1] - b[1]; }).map(function(x){ return x[2]; });
}
function lpSource(){ return LP.view === 'prints' ? (LP_DATA.prints || []).filter(function(p){ return (p.prem || 0) >= LP.min; })
                                                 : LP_DATA.rows; }
function lpVisible(){ return lpSource().filter(function(r){ return r.prod === LP.product && lpSided(r); }); }
// "Names" (D1 A): a name's contracts folded into sums, in premium order until a sort is picked. Sums only.
function lpNames(rows){
  var by = {}, out = [];
  rows.forEach(function(r){
    var g = by[r.t];
    if(!g){ g = by[r.t] = {t: r.t, n: 0, prem: null, vol: 0, chg: null, read: 0, calls: 0, puts: 0, cvol: 0, pvol: 0,
                           out: 0, roll: 0};
            out.push(g); }
    if(r.prem != null) g.prem = (g.prem || 0) + r.prem;   // no contract with a premium: a dash, not $0 (#3075)
    g.n++; g.vol += r.vol || 0; g[r.side === 'C' ? 'calls' : 'puts'] += r.prem || 0;
    g[r.side === 'C' ? 'cvol' : 'pvol'] += r.vol || 0;
    if(r.st === 'matched' && r.chg != null){ g.chg = (g.chg || 0) + r.chg; g.read++; }
    if(r.out) g.out++; if(r.roll) g.roll++;
  });
  return out;
}
function lpNameCard(g){
  var e = rcEsc;
  var flags = (g.out ? '<span class="chip warn">Beyond ±1 × ' + g.out + '</span>' : '') +
              (g.roll ? '<span class="chip">Possible roll × ' + g.roll + '</span>' : '');
  var stats = [['Volume', lpInt(g.vol), ''], ['Open int. change', g.chg == null ? '–' : (lpSigned(g.chg) || '0'),
                g.read + ' of ' + g.n + ' read'], ['Contracts', lpInt(g.n), '']];
  return '<article class="ct nm" data-t="' + e(g.t) + '"><div class="c-w">' + rcWatchButtons(g.t) + '</div>' +
    '<div class="c-n"><button type="button" class="lp-open" data-t="' + e(g.t) + '" title="Show the contracts of ' +
    e(g.t) + '">' + e(g.t) + ' ›</button><span>' + g.n + (g.n === 1 ? ' contract' : ' contracts') + '</span></div>' +
    '<div class="c-p" title="Premium, all contracts"><b>' + lpMoney(g.prem) + '</b></div>' +
    '<div class="c-s"><div class="note"><span>Calls ' + (LP_IBKR ? lpInt(g.cvol) : lpMoney(g.calls)) + ' · Puts ' +
    (LP_IBKR ? lpInt(g.pvol) : lpMoney(g.puts)) +
    '</span></div></div><div class="c-x three">' + stats.map(function(s){ return '<div><small>' + s[0] +
      '</small><b>' + e(s[1]) + '</b><em>' + e(s[2]) + '</em></div>'; }).join('') + '</div>' +
    (flags ? '<div class="c-f">' + flags + '</div>' : '') + '</article>';
}
// The counts follow the side picked (R11) and the counts line the rows listed (R6), not the whole session.
function lpCounts(rows){
  LP_COUNT = {stocks: 0, etfs: 0, index: 0};
  var seen = {};
  lpSource().forEach(function(r){
    if(!lpSided(r) || (LP.view === 'names' && seen[r.prod + '|' + r.t])) return;
    seen[r.prod + '|' + r.t] = 1; LP_COUNT[r.prod] = (LP_COUNT[r.prod] || 0) + 1; });
  document.querySelectorAll('.lp-prod button').forEach(function(b){
    b.querySelector('span').textContent = lpInt(LP_COUNT[b.getAttribute('data-product')] || 0); });
  document.getElementById('lp-index').querySelector('b').textContent = lpInt(LP_COUNT.index);
  var st = {matched: 0, pending: 0, noown: 0, stale: 0}, names = {};
  if(LP.view === 'prints'){
    rows.forEach(function(r){ names[r.t] = 1; });
    document.getElementById('lp-counts').innerHTML = '<span><b>' + lpInt(rows.length) + '</b> prints</span><span><b>' +
      lpInt(Object.keys(names).length) + '</b> names</span><span>Source: Unusual Whales (ended 6 Dec 2026)</span>';
    return;
  }
  rows.forEach(function(r){ names[r.t] = 1; var k = r.st !== 'matched' && r.oi == null ? 'noown' : r.st === 'missing' ? 'stale' : r.st; st[k] = (st[k] || 0) + 1; });
  document.getElementById('lp-counts').innerHTML = [[rows.length, 'contracts'], [Object.keys(names).length, 'names'],
    [st.matched, 'matched'], [st.pending, 'waiting for open interest'], [st.noown, 'without open interest that day'], [st.stale, 'stale or missing', st.stale]]
    .filter(function(c){ return (c[1] !== 'waiting for open interest' && c[1] !== 'without open interest that day') || c[0]; })
    .map(function(c){ return '<span' + (c[2] ? ' class="warn"' : '') + '><b>' + lpInt(c[0]) + '</b> ' + c[1] + '</span>'; })
    .join('') + '<span>' + rcEsc(LP_DATA.source_line || '') + '</span>';
}
function lpDraw(){
  var rows = lpVisible(), box = document.getElementById('lp-rows');
  lpCounts(rows);
  // A search that finds nothing in the picked group but finds it in another moves there (SPY typed on Stocks).
  if(!rows.length && LP.q){
    var other = ['stocks', 'etfs', 'index'].filter(function(k){ return LP_COUNT[k]; })[0];
    if(other){ LP.product = other; rows = lpVisible(); lpCounts(rows); }
  }
  var names = LP.view === 'names', prints = LP.view === 'prints';
  rows = lpSorted(names ? lpNames(rows) : rows);
  document.getElementById('lp-head-c').hidden = names || prints;
  document.getElementById('lp-head-n').hidden = !names;
  document.getElementById('lp-head-p').hidden = !prints;
  document.getElementById('lp-min').hidden = !prints;
  document.getElementById('lp-sort').hidden = prints;
  box.innerHTML = rows.length ? rows.slice(0, LP.shown).map(prints ? lpPrintCard : names ? lpNameCard : lpCard).join('')
    : '<div class="lp-empty">' + (LP.q || LP.list ? 'Nothing matches the search or the list in this group.'
                                                   : prints ? (LP_IBKR ? 'Prints came from Unusual Whales and end with its last session (30 Nov 2026); IBKR and ThetaData sessions have none.'
                                                                       : LP_DATA.prints.length ? 'No print this large in this group for this session.'
                                                                       : 'No prints are stored for this session.')
                                                   : 'No contract in this group for this session.') + '</div>';
  var more = document.getElementById('lp-more');
  more.hidden = rows.length <= LP.shown;
  more.querySelector('span').textContent = 'Show more · ' + Math.min(rows.length, LP.shown) + ' of ' + rows.length;
  var idx = document.getElementById('lp-index');
  idx.hidden = LP.product === 'index' || !LP_COUNT.index;
  document.querySelectorAll('.lp-prod button').forEach(function(b){
    b.setAttribute('aria-pressed', b.getAttribute('data-product') === LP.product ? 'true' : 'false'); });
  rcWatchSync(box);
}
var LP_COUNT = {stocks: 0, etfs: 0, index: 0};
LP_DATA.rows.forEach(function(r){ LP_COUNT[r.prod] = (LP_COUNT[r.prod] || 0) + 1; });
document.querySelectorAll('.lp-prod button').forEach(function(b){
  b.addEventListener('click', function(){ LP.product = b.getAttribute('data-product'); LP.shown = PAGE_ROWS; lpDraw(); });
});
document.getElementById('lp-index').addEventListener('click', function(){ LP.product = 'index'; LP.shown = PAGE_ROWS; lpDraw(); });
document.querySelectorAll('.lp-view button').forEach(function(b){
  b.addEventListener('click', function(){
    LP.view = b.getAttribute('data-view'); LP.shown = PAGE_ROWS;
    document.querySelectorAll('.lp-view button').forEach(function(x){ x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
    lpDraw(); });
});
document.getElementById('lp-q').addEventListener('input', function(ev){
  LP.q = ev.target.value.trim().toUpperCase(); LP.shown = PAGE_ROWS; lpDraw(); });
document.getElementById('lp-list').addEventListener('change', function(ev){ LP.list = ev.target.value; LP.shown = PAGE_ROWS; lpDraw(); });
document.getElementById('lp-min').addEventListener('change', function(ev){ LP.min = +ev.target.value; LP.shown = PAGE_ROWS; lpDraw(); });
document.getElementById('lp-lev').addEventListener('change', function(ev){ LP.lev = !!ev.target.value; LP.shown = PAGE_ROWS; lpDraw(); });
document.getElementById('lp-rows').addEventListener('click', function(ev){
  var b = ev.target.closest('.lp-open');
  if(!b) return;
  LP.q = b.getAttribute('data-t'); document.getElementById('lp-q').value = LP.q;
  document.querySelector('.lp-view [data-view="contracts"]').click();
});
// The lists come from the shared watch-list read (GET /api/watchlists) after the page loads: fill the picker then.
function lpLists(){
  var sel = document.getElementById('lp-list'), keep = sel.value;
  sel.innerHTML = '<option value="">All names</option><option value="*">On any of my lists</option>' +
    RC_WATCH.lists.map(function(l){ return '<option value="' + rcEsc(l.id) + '">' + rcEsc(l.name) + ' · ' +
      lpInt(l.count) + '</option>'; }).join('');
  sel.value = keep;
}
var lpWatchSync = rcWatchSync;
rcWatchSync = function(root){ lpWatchSync(root); if(root === document) lpLists(); };
document.getElementById('lp-side').addEventListener('change', function(ev){ LP.side = ev.target.value; LP.shown = PAGE_ROWS; lpDraw(); });
document.getElementById('lp-sort').addEventListener('change', function(ev){ LP.sort = ev.target.value; lpDraw(); });
document.getElementById('lp-more').addEventListener('click', function(){ LP.shown += PAGE_ROWS; lpDraw(); });
document.getElementById('lp-session').addEventListener('change', function(ev){
  if(ev.target.value && ev.target.value !== LP_DATA.session) location.search = '?session=' + encodeURIComponent(ev.target.value); });
if(!LP_COUNT.stocks){ LP.product = LP_COUNT.etfs ? 'etfs' : (LP_COUNT.index ? 'index' : 'stocks'); }
lpDraw();
"""


def _session_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[d.weekday()]} {d.day} {_MONTHS[d.month - 1]} {d.year}"


def session_label(s: dict) -> str:
    """One row of the session picker: the day, its number of contracts and who gave them."""
    return f"{_session_label(s['date'])} · {s['contracts']:,} contracts · {SOURCES[s.get('source', 'uw')]['tag']}"


def render_html(data: dict) -> str:
    """The whole board for one session's ``payload``."""
    e = html.escape
    c = data["counts"]
    options = "".join(
        f'<option value="{e(s["date"])}"{" selected" if s["date"] == data["session"] else ""}>'
        f'{e(session_label(s))}</option>' for s in data["sessions"])
    src = SOURCES[data.get("source", "uw")]
    stored, need = data["stored"], data["min_sessions"]
    if data["collecting"]:
        state = (f'<div class="lp-collect" title="Raw numbers only until {need} sessions are stored and tested.">'
                 f'<b>Collecting</b><span class="lp-track" role="img" aria-label="{stored} of {need} sessions stored">'
                 f'<i style="width:{min(100, stored * 100 // need)}%"></i></span><span>{stored} / {need} sessions</span>'
                 f'</div>')
    else:
        # Stored is not tested (#746 step 6): until then the banner says so and nothing is ranked by the share.
        state = (f'<div class="lp-collect lp-muted">{stored} sessions stored.</div>' if data.get("tested") else
                 f'<div class="lp-collect lp-muted">{stored} sessions stored, not tested yet: raw numbers only.</div>')
    counts = "".join(
        f'<span{cls}><b>{n:,}</b> {label}</span>'
        for n, label, cls in ((c["contracts"], "contracts", ""), (c["names"], "names", ""),
                              (c["matched"], "matched", ""), (c["pending"], "waiting for open interest", ""),
                              (c.get("no_own"), "without open interest that day", ""),
                              (c["stale"], "stale or missing", ' class="warn"' if c["stale"] else ""))
        if n or label not in ("waiting for open interest", "without open interest that day")) + f'<span>{e(src["line"])}</span>'
    # Nothing is ranked by the measure itself until it is collected and tested (#746 step 6).
    floors = "".join(f'<option value="{v}"{" selected" if v == data.get("print_default") else ""}>'
                     f'Prints: ${v // 1_000_000}M and up</option>' if v >= 1_000_000 else
                     f'<option value="{v}"{" selected" if v == data.get("print_default") else ""}>'
                     f'Prints: ${v // 1000}k and up</option>' for v in PRINT_FLOORS)
    share_sort = ('<option value="share">Sort: opened share</option>'
                  if not data["collecting"] and data.get("tested") else "")
    uw = data.get("source", "uw") == "uw"
    # A session with no premium and no side split offers neither (#2268 UXV1B-F8).
    prem_sort = '<option value="premium">Sort: premium</option>\n' if uw else ""
    head_x = ('<span class="x"><span>Volume</span><span>Open int.</span>\n<span>At ask</span><span>At bid</span>'
              '<span>Multi-leg</span></span>' if uw else
              '<span class="x two"><span>Volume</span><span>Open int.</span></span>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LEAPS</title><script>{THEME_JS}</script><style>{THEME_CSS}{_CSS}</style></head>
<body><main class="lp">
<header class="lp-top"><h1>LEAPS</h1><span class="sub">{e(src["scope"])}</span>{state}</header>
<div class="lp-controls">
<select id="lp-session" aria-label="Session">{options}</select>
<div class="lp-seg lp-view" role="group" aria-label="View">
<button type="button" data-view="contracts" aria-pressed="true">Contracts</button>
<button type="button" data-view="names" aria-pressed="false">Names</button>
<button type="button" data-view="prints" aria-pressed="false">Prints</button></div>
<div class="lp-seg lp-prod" role="group" aria-label="Product">
<button type="button" data-product="stocks" aria-pressed="true">Stocks<span></span></button>
<button type="button" data-product="etfs" aria-pressed="false">ETFs<span></span></button>
<button type="button" data-product="index" aria-pressed="false">Index<span></span></button></div>
<div class="lp-pick"><select id="lp-side" aria-label="Side"><option value="all">Calls and puts</option>
<option value="C">Calls</option><option value="P">Puts</option></select>
<select id="lp-sort" aria-label="Sort">{prem_sort}{share_sort}<option value="volume"{" selected" if data.get("source") != "uw" else ""}>Sort: volume</option>
<option value="change">Sort: open interest rise</option></select>
<select id="lp-list" aria-label="My lists"><option value="">All names</option>
<option value="*">On any of my lists</option></select>
<select id="lp-min" aria-label="Smallest premium" hidden>{floors}</select>
<select id="lp-lev" aria-label="Leveraged funds"><option value="">Leveraged funds hidden</option>
<option value="1">Leveraged funds shown</option></select></div>
<input type="search" id="lp-q" placeholder="Ticker" aria-label="Search a ticker" autocomplete="off" spellcheck="false"
 autocapitalize="characters">
<div class="lp-counts" id="lp-counts">{counts}</div>
</div>
<div class="lp-table"><div class="lp-head" id="lp-head-c" aria-hidden="true"><span>Watch</span><span>Contract</span>
<span>Premium</span><span>Opened share</span>{head_x}
<span>Flags</span></div><div class="lp-head" id="lp-head-n" aria-hidden="true" hidden><span>Watch</span><span>Name</span>
<span>Premium</span><span>Calls · puts</span><span class="x three"><span>Volume</span><span>Open int. change</span>
<span>Contracts</span></span><span>Flags</span></div><div class="lp-head" id="lp-head-p" aria-hidden="true" hidden>
<span>Watch</span><span>Print</span><span>Premium</span><span>Side (estimate)</span><span class="x three"><span>Time (NY)</span>
<span>Size</span><span>IV</span></span><span></span></div><div class="lp-rows" id="lp-rows"></div></div>
<button type="button" class="lp-more" id="lp-more" hidden><span></span><span aria-hidden="true">›</span></button>
<button type="button" class="lp-index" id="lp-index" hidden><span>Index products (SPX, SPXW, RUT, VIX)</span>
<span class="lp-muted"><b></b> ›</span></button>
{HELP}
</main>
{watchlist_html(BOARD)}
<script>
var PAGE_ROWS = {PAGE_ROWS};
var LP_DATA = {script_json(data)};
{_JS}</script></body></html>"""
