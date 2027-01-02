"""What the SEC 13F board writes for v2 (#1814; claude-coordinator ``repos/revenuechaser/board_sec_13f/plans/2026-12-23_
2240_claude-a_v2-sec-13f-board-plan.md``, PR A).

The payload file of the v1 page was 3.52 MB gzip on 6 Dec 2026 and grows with the names, so v2 gets it in pieces:

- :func:`split`: the envelope's ``data`` = ``head`` (what v1's page shows around the rows), the first ``FIRST`` rows in
  v1's own order, and the counts; and the ``ix-<nnn>`` parts with every other row, ``INDEX_ROWS`` each, in that order.
  A client reads the next part for the next page, and all of them before it sorts, filters or searches.
- :func:`detail_parts`: what one opened row needs, ``rows-<xxx>``: the payload's own row in full (every column, the
  tooltips, the filer breaks) and its chart's series. The bucket is 32-bit FNV-1a of the ticker's UTF-8 bytes modulo
  ``BUCKETS`` (#1760's rule).
- :func:`type_parts`: ``type-<tag>``, the three charts of one investor type.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from bisect import bisect_right
from datetime import date, timedelta

from revenuechaser.core.html_safe import plain
from revenuechaser.module_sec_13f import report

logger = logging.getLogger(__name__)

#: Bump it when a key of ``head`` or of a row pack changes its meaning.
HEAD_VERSION = 1
FIRST = 300
INDEX_ROWS = 1000
INDEX_PREFIX = "ix-"
BUCKETS = 1024
PART_PREFIX = "rows-"
TYPE_PREFIX = "type-"
ZERO = "zero"


def fnv1a32(text: str) -> int:
    """32-bit FNV-1a of ``text``'s UTF-8 bytes (offset 2166136261, prime 16777619)."""
    h = 2166136261
    for byte in text.encode("utf-8"):
        h = ((h ^ byte) * 16777619) & 0xFFFFFFFF
    return h


def bucket_key(ticker: str) -> str:
    """The detail part that holds ``ticker``: ``rows-000`` .. ``rows-3ff``."""
    return f"{PART_PREFIX}{fnv1a32(ticker) % BUCKETS:03x}"


def stamp_id(stamp: str | None) -> str | None:
    """A build stamp (``store.source_stamp``) as an opaque id: a client only asks whether two are the same."""
    return hashlib.sha256(stamp.encode("utf-8")).hexdigest()[:16] if stamp else None


def _round(v, digits: int = 4):
    """``v`` short enough to send; ``digits`` 0 is a whole number, from 1 up: a share count of 0.4 is not no shares. A
    NaN has no JSON form, so it is missing."""
    if not isinstance(v, float):
        return v
    if not math.isfinite(v):
        return None
    return round(v) if digits == 0 and abs(v) >= 1 else round(v, digits or 4)


# ── the rows of the table ────────────────────────────────────────────────────

def table_cols(cols: list[str]) -> list[str]:
    """The columns v1's table draws; the others are in the row's detail."""
    return [c for c in cols if c.startswith(("sh_", "ch_")) or c in report._TABLE_SNAP]


def pack(payload: dict, entries: list[dict], quarters: list[str], start: int, stop: int) -> dict:
    """The rows ``start`` to ``stop`` of the board, column by column, with what the filters read.

    ``cells`` is ``{column: [texts, sort values, tones]}``, the tones left out where all are ``zero``. ``last`` is the
    place in ``quarters`` of the quarter a row's snapshot is of; ``filter_name`` holds the names the search reads where
    they are not the shown ones. ``fixed`` is ``{column: [rows]}``: the totals that stand on lines the build corrected
    (``report._corrected``, #3167)."""
    rows, fields = payload["rows"][start:stop], payload.get("fields") or {}
    of = [fields.get(r[0]) or {} for r in rows]
    sectors = sorted({r[2] for r in rows})
    paths: dict[tuple, int] = {}
    gics = [paths.setdefault(tuple(f["gics"]), len(paths)) if f.get("gics") else None for f in of]
    cells = {}
    for col in table_cols(payload["cols"]):
        at = payload["cols"].index(col)
        column = [r[3][at] for r in rows]
        digits = 0 if col == "value" or col.startswith("sh_") else 4
        cells[col] = [[c[0] for c in column], [_round(c[1], digits) for c in column]]
        if any(c[2] != ZERO for c in column):
            cells[col].append([c[2] for c in column])
    fixed: dict[str, list[int]] = {}
    for i, e in enumerate(entries[start:stop]):
        for q, on in e["corrected"].items():
            if on["shares"]:
                fixed.setdefault(f"sh_{q}", []).append(i)
            if on["value"] and q == e["last_period"]:
                fixed.setdefault("value", []).append(i)
    return {
        "start": start,
        "ticker": [r[0] for r in rows],
        "name": [r[1] for r in rows],
        "sectors": sectors,
        "sector": [sectors.index(r[2]) for r in rows],
        "last": [quarters.index(e["last_period"]) if e.get("last_period") in quarters else None
                 for e in entries[start:stop]],
        "mark": [i for i, r in enumerate(rows) if r[5]],
        "fixed": fixed,
        "cells": cells,
        "index": [f.get("index") or [] for f in of],
        "market_cap": [_round(f.get("market_cap"), 0) for f in of],
        "gics_paths": [list(p) for p in paths],
        "gics": gics,
        "theme_ids": [f.get("theme_ids") or [] for f in of],
        "filter_name": {i: f["name"] for i, (r, f) in enumerate(zip(rows, of)) if (f.get("name") or r[1]) != r[1]},
    }


def split(payload: dict, entries: list[dict], quarters: list[str], head: dict) -> tuple[dict, dict]:
    """``(envelope data, {ix-<nnn>: pack})``: every row of the board once, in the board's order."""
    n = len(payload["rows"])
    index = {f"{INDEX_PREFIX}{i:03d}": pack(payload, entries, quarters, start, start + INDEX_ROWS)
             for i, start in enumerate(range(FIRST, n, INDEX_ROWS))}
    shares = [i for i, c in enumerate(payload["cols"]) if c.startswith("sh_")]
    # v1's rule for a row it hides until asked: no 13F shares in any quarter shown.
    empty = sum(not any(r[3][i][1] for i in shares) for r in payload["rows"])
    return {
        "head": head,
        "row_count": n,
        "empty_count": empty,
        "first": pack(payload, entries, quarters, 0, FIRST),
        "parts": {"index": {"prefix": INDEX_PREFIX, "count": len(index), "rows": INDEX_ROWS},
                  "detail": {"prefix": PART_PREFIX, "buckets": BUCKETS, "cols": payload["cols"],
                             "hash": "fnv1a32(ticker utf-8) % buckets, 3 hex"},
                  "type": {"prefix": TYPE_PREFIX}},
    }, index


# ── one row's detail ─────────────────────────────────────────────────────────

def ticker_series(ticker: str, periods: dict, enrichment: dict) -> dict:
    """The chart's numbers since 2019. A quarter still arriving carries the board's mark in its label."""
    from revenuechaser.module_sec_13f import engine
    s = report.chart_series(ticker, {q: c for q, c in periods.items() if q >= engine.START_QUARTER}, enrichment)
    return {"labels": s["labels"], "shares": [_round(v, 0) for v in s["shares"]],
            "price": [_round(v) for v in s["price"]] if any(p is not None for p in s["price"]) else None,
            "value": [_round(v, 0) for v in s["value"]], "holders": [_round(v, 0) for v in s["holders"]]}


#: The filers named per quarter in the list of corrected lines, the largest first.
CORRECTED_TOP = 10


def corrected_view(corrected: dict[str, dict]) -> list[dict]:
    """The opened row's lists of corrected lines (#3167), one per marked quarter, the newest first: ``title``, ``note``
    and ``rows`` of ``[filer, as filed, "shares" or "value", as used]``. A filer whose two columns were swapped has two
    rows."""
    out = []
    for q in sorted(corrected, reverse=True):
        on, lines = corrected[q], corrected[q]["lines"]
        parts = " and ".join(f"{on[k] * 100:.0f}% of the {k}" for k in ("shares", "value") if on[k])
        n = len(lines)
        rows = [[r.get("filer_name") or f"CIK {r['cik']}", fmt(r[f"filed_{k}"]), k, fmt(r[k])]
                for r in lines[:CORRECTED_TOP]
                for k, fmt in (("shares", report._fmt_shares), ("value", report._fmt_money)) if r[k] != r[f"filed_{k}"]]
        out.append({"title": f"Corrected lines, {report._qlabel(q)}",
                    "note": f"{parts} rest{'' if ' and ' in parts else 's'} on lines of {n} filer{'s' if n > 1 else ''} "
                            "that the build corrected, because their value per share, in the filer's usual unit, was 3 "
                            "times or more off the 13F's own price. Shares are on that quarter's basis."
                            + (f" The largest {CORRECTED_TOP} filers are shown." if n > CORRECTED_TOP else ""),
                    "rows": rows})
    return out


def detail_parts(payload: dict, totals: dict, enrichment: dict, entries: list[dict] = ()) -> dict:
    """``{rows-<xxx>: {"rows": {ticker: row}, "series": {ticker: series}, "corrected": {ticker: lists}}}`` for every
    ticker of the board; ``corrected`` holds only the tickers that have marked totals (``corrected_view``).

    Every bucket is written, empty ones too, so a client never meets a missing part for a valid key.
    """
    parts = {f"{PART_PREFIX}{b:03x}": {"rows": {}, "series": {}, "corrected": {}} for b in range(BUCKETS)}
    for row in payload["rows"]:
        part = parts[bucket_key(row[0])]
        part["rows"][row[0]] = row
        part["series"][row[0]] = ticker_series(row[0], totals.get(row[0]) or {}, enrichment.get(row[0]) or {})
    for e in entries:
        if e["corrected"]:
            parts[bucket_key(e["ticker"])]["corrected"][e["ticker"]] = corrected_view(e["corrected"])
    return parts


# ── the Investors tab's charts ───────────────────────────────────────────────

def lines_of(fig: dict | None) -> dict | None:
    """The numbers of one of v1's figures, for a client that draws its own: ``x`` and one line a series, in the
    figure's order. ``None`` for no figure."""
    if not fig:
        return None
    traces = fig["data"]
    return {"x": list(traces[0]["x"]), "lines": [{"name": t["name"], "y": [_round(v) for v in t["y"]]} for t in traces]}


#: A type with filers whose rows did not come: v1 asks again on the next click, a part keeps what the draw got.
TYPE_UNREAD = "The investor types could not be read at the last draw. Press REFRESH to draw the board again."


def type_parts(types: list[dict]) -> dict:
    """``{type-<tag>: {label, note, holdings, sectors, flow}}`` for ``types``, the head's list: every investor type the
    board offers with its count of filers."""
    from revenuechaser.core import ownership
    late = ownership.sec13f_open_periods()
    out = {}
    for tag, label, filers in ((t["tag"], t["label"], t["filers"]) for t in types):
        held = ownership.sec13f_type_holdings(tag)
        fig, note = report.build_type_fig(label, held, late)
        if not held and filers != 0:
            note = TYPE_UNREAD
        out[f"{TYPE_PREFIX}{tag}"] = {
            "label": label, "note": note, "holdings": lines_of(fig),
            "sectors": lines_of(report.build_sector_fig(label, ownership.sec13f_type_sector(tag), late)),
            "flow": lines_of(report.build_flow_fig(label, ownership.sec13f_type_flow(tag), late))}
    return out


# ── what stands around the rows ──────────────────────────────────────────────

#: v2's row has no hover: the count as filed is in its detail.
HOVER = " (hover a cell for the count as filed)"


def head(quarters: list[str], entries: list[dict], late: set[str], status: list[tuple[str, str]],
         notices: list[str], provider_health: dict | None, stamp: str | None = None) -> dict:
    """What v1's page shows outside the rows, its texts as plain text, and the defaults its script starts from."""
    from revenuechaser.core import ownership
    settled = [q for q in quarters if q not in late]
    filers = ownership.sec13f_type_filers()
    meta = report.kit_meta()
    out = {
        "head_version": HEAD_VERSION,
        "sub": report.sub_line(len(entries)),
        "status": [{"state": state, "text": text} for state, text in status],
        "notices": notices,
        "help": plain(report.HELP % "REFRESH redraws"),
        "legend": [plain(p).replace(HOVER, "") for p in re.split(r"\n+(?=<b>)", report.legend_html(late))],
        "quarters": [{"key": q, "label": report._qlabel(q), "arriving": q in late} for q in quarters],
        "arriving_mark": report.ARRIVING_MARK,
        "default_sort": f"sh_{(settled or quarters)[-1]}" if quarters else "ticker",
        "stats": [{"key": key, "label": label, "table": key in report._TABLE_SNAP} for key, label in report._SNAP_COLS],
        "filters": {**meta, "explain": {k: plain(v) for k, v in meta["explain"].items()}},
        # ``filers`` is None when the store cannot say how many filers a type has.
        "types": [{"tag": tag, "label": label, "filers": filers.get(tag, 0) if filers else None}
                  for tag, label in ownership.SEC13F_TYPES],
        "defaults": {"filer": report.DEFAULT_FILER, "etf": report.DEFAULT_ETF, "type": report.DEFAULT_TYPE},
        "source": "SEC EDGAR bulk data",
        # The ownership build and the day these rows are of; ``/api/sec_13f/v2/state`` says the live one.
        "stamp": stamp_id(stamp),
    }
    # The "Data incomplete." banner; a run whose sources were all read has none.
    if provider_health:
        out["provider_health"] = {k: provider_health.get(k) for k in ("provider", "calls", "failed", "auth_error")}
        out["provider_health"]["failures"] = (provider_health.get("failures") or [])[:1]    # the banner names one
    return out


INSIDER_DAYS = 30           # the insiders' trades of all names filed in this many days (#3259)
INSIDER_MOST = 5000         # the trades sent with the grants and the rest among them; the buys and sales are sent whole
#: What the Insiders tab reads of ``ownership.insider_trades_filed``' rows.
INSIDER_FIELDS = ("ticker", "day", "filed", "name", "others", "role", "trade", "side", "shares", "price", "value", "notes")


def insiders_view(rows: list[dict], most: int | None = None) -> dict:
    """The Insiders tab's trades (#3259) from ``ownership.insider_trades_filed``, the newest filing first and the largest
    of a day first: one row per insider, day and kind of trade, in the words of the ticker page's list.
    ``rows`` are the first ``most`` of them, ``total`` counts them all."""
    newest = sorted(rows, key=lambda r: (r["filed"], r["value"] or 0.0, r["ticker"], r["name"]), reverse=True)[:most]
    return {"days": INSIDER_DAYS, "total": len(rows), "rows": [{k: r[k] for k in INSIDER_FIELDS} for r in newest]}


#: What of a Congress trade the share's own price says something of; a bond with the company's ticker moves on its own.
CONGRESS_SHARES = (None, "option", "ETF", "restricted stock")
CONGRESS_RECENT = 400       # few report a trade later than this; years of closes are read for those only
CONGRESS_FROM = date(2012, 4, 4)    # the STOCK Act: an earlier trade day (0001-01-05) is a misprint, and no close is read for it


def congress_returns(trades: list[dict]) -> dict:
    """``congress_view``'s trades each with ``since`` (#3268): ``pct``, the share's move in percent from the close of the
    trade day (the last one before it on a day without a session) to its newest close, ``spy``, SPY's between the same two
    sessions, and ``to``, the newest session where it is older than SPY's (the share stopped trading, or its bars are late).
    Closes are on today's share basis (``ticker_bars``' ``split``), dividends not counted. ``since`` is None for a trade
    without a date the law covers, one with no session after it, and a share without a stored close: most delisted shares,
    since the prices store holds the names we keep now. ``priced_to`` is SPY's newest session, None
    where the prices could not be read: the trades are listed all the same."""
    from revenuechaser.core import calendar
    from revenuechaser.core.ownership import SPLIT_LOOKBACK_DAYS
    from revenuechaser.rcdata import read

    oldest: dict[str, date] = {}
    for t in trades:
        day = date.fromisoformat(t["traded"]) if t["traded"] else date.min
        if day >= CONGRESS_FROM and t["tag"] in CONGRESS_SHARES:
            oldest[t["ticker"]] = min(oldest.get(t["ticker"], day), day)
    closes: dict[str, tuple[list[date], list[float]]] = {}
    try:
        oldest["SPY"] = min(oldest.values(), default=calendar.today_ny())
        recent = calendar.today_ny() - timedelta(days=CONGRESS_RECENT)
        for late in (False, True):
            of = [t for t, day in oldest.items() if (day < recent) is late]
            if of:
                bars = read.ticker_bars(of, start=min(oldest[t] for t in of) - timedelta(days=SPLIT_LOOKBACK_DAYS), basis="split")
                for ticker, mine in bars.groupby("ticker"):
                    closes[ticker] = [d.date() for d in mine["session_date"]], [float(c) for c in mine["close"]]
    except Exception as exc:  # noqa: BLE001 - the trades are the tab; a return that is not there is an empty cell
        logger.warning("Congress trades without their returns, prices unread: %s: %s", type(exc).__name__, exc)
        closes = {}
    spy = dict(zip(*closes.get("SPY", ((), ()))))
    newest = max(spy, default=None)

    def since(t: dict) -> dict | None:
        days, prices = closes.get(t["ticker"], ((), ()))
        if not days or not t["traded"] or t["tag"] not in CONGRESS_SHARES:
            return None
        day = date.fromisoformat(t["traded"])
        i = bisect_right(days, day) - 1
        if i < 0 or i == len(days) - 1 or (day - days[i]).days > SPLIT_LOOKBACK_DAYS or not prices[i]:
            return None
        a, b = spy.get(days[i]), spy.get(days[-1])
        return {"pct": _round(100 * (prices[-1] / prices[i] - 1), 2), "spy": _round(100 * (b / a - 1), 2) if a and b else None,
                "to": days[-1].isoformat() if newest and days[-1] < newest else None}
    return {"rows": [{**t, "since": since(t)} for t in trades], "priced_to": newest.isoformat() if newest else None}
