"""The Welcome board's v2 widget parts (#1820): the macro and market widgets of the Dashboard, one part each.

avo, 6 Dec 2026 (card in the Brain thread, "B: Welcome işine ekle"): the widgets are fed by the Welcome job, not by
a board of their own. Each part is a job-computed slice, small (``v2_envelope.WARN_PART_GZIP_BYTES``), with its own
as-of date and source; no long history goes into a part (at most the ``SPARK_DAYS`` line the Welcome tiles draw).
The part key is the web widget's id, as for the six board widgets (#1788).

Store-only: every part is read from the board's own file through ``store_reads``, except the stress block
(``stress.py``, #64) and the risk score (``risk.py``), which read the market serving file through their needs, the
calendar, which reads the News board through that board's reader, and the boards block (#1834 N7), which reads four
other boards' stored numbers through their owners' readers only (``boards_part``); nothing here fetches.
"""
from __future__ import annotations

import json
import logging
import time

from revenuechaser.module_welcome import build, risk, store_reads, stress

BREADTH = "macro-breadth"
CURVE = "macro-curve"
VIX = "macro-vix"
SERIES = "macro-series"
CALENDAR = "macro-calendar"
#: The cross-asset derivatives stress block (#64 slice 2): CFTC positioning, rates and energy legs, one regime.
STRESS = "macro-stress"
#: The risk-on / risk-off score and its five inputs (#1820 step 6).
RISK = "macro-risk"
#: Four other boards' stored numbers, each with its own data day (#1834 N7, NorthStar page 01).
BOARDS = "macro-boards"
#: The calendar part: the next releases from now, at most this many, over this many days.
CALENDAR_DAYS = 7
CALENDAR_LIMIT = 12
#: The Earnings Radar's ledger source name; the Radar stopped freezing in RC-ER0, so its tile is absent after the purge.
EARNINGS_SOURCE = "earnings_radar"

#: Tenor -> months, for the curve's x position.
_MONTHS = {t: (float(t[:-1]) * (12 if t.endswith("Y") else 1)) for t in build.CURVE_TENORS}
#: The VIX index term structure in days to expiry, Cboe's own horizons. Not the futures curve.
VIX_DAYS = (("VIX9D", 9), ("VIX", 30), ("VIX3M", 93), ("VIX6M", 183), ("VIX1Y", 365))
#: The macro tiles: snapshot key, label, unit, source. ``US10Y`` and ``MOVE`` are the v1 tiles' own rows.
TILES = (
    ("DGS2", "US 2-year yield", "%", "FRED DGS2"),
    ("US10Y", "US 10-year yield", "%", "FRED DGS10"),
    ("DGS30", "US 30-year yield", "%", "FRED DGS30"),
    ("T10YIE", "10-year breakeven inflation", "%", "FRED T10YIE"),
    ("BAMLH0A0HYM2", "High-yield OAS", "%", "FRED BAMLH0A0HYM2 (held from 2023-10-30)"),
    ("BAMLC0A0CM", "Investment-grade OAS", "%", "FRED BAMLC0A0CM (held from 2023-10-30)"),
    ("MORTGAGE30US", "30-year mortgage rate", "%", "FRED MORTGAGE30US (weekly)"),
    ("WALCL", "Fed balance sheet", "USD mn", "FRED WALCL (weekly)"),
    ("RRPONTSYD", "Overnight reverse repo", "USD bn", "FRED RRPONTSYD"),
    ("DCOILWTICO", "WTI crude", "USD", "FRED DCOILWTICO"),
    ("MOVE", "MOVE (bond volatility)", "", "Yahoo ^MOVE"),
)


def _pct(n: int, of: int) -> float | None:
    return round(100.0 * n / of, 1) if of else None


def breadth_part(rows: list[dict]) -> dict | None:
    """The breadth widget's part from the stored sessions (oldest first); ``None`` when nothing is stored."""
    if not rows:
        return None
    last = rows[-1]
    return {
        "as_of": str(last["session_date"]),
        "source": "prices store (daily bars, split basis) over the board universe's operating companies",
        "universe": last["universe"], "names": last["names"],
        "advancers": last["advancers"], "decliners": last["decliners"],
        "above_50d": last["above_50d"], "above_50d_of": last["above_50d_of"],
        "pct_above_50d": _pct(last["above_50d"], last["above_50d_of"]),
        "near_high": last["near_high"], "near_high_of": last["near_high_of"],
        "pct_near_high": _pct(last["near_high"], last["near_high_of"]),
        "rule": {"ma_sessions": build.MA_SESSIONS, "high_sessions": build.HIGH_SESSIONS,
                 "near_high": build.NEAR_HIGH},
        "line": {"session_date": [str(r["session_date"]) for r in rows],
                 "pct_above_50d": [_pct(r["above_50d"], r["above_50d_of"]) for r in rows],
                 "ad_net": [r["advancers"] - r["decliners"] for r in rows]},
    }


def _tile(row: dict | None) -> dict | None:
    """One stored snapshot row as a widget value: newest close, change, its session and the 20-session line."""
    if not row:
        return None
    return {"value": row["close"], "change": row.get("change"), "as_of": str(row["session_date"]),
            "line": json.loads(row["spark"]) if row.get("spark") else []}


def curve_part(latest: dict[str, dict]) -> dict | None:
    """The par curve on its newest session (tenors of an older session are left out and counted), 2s10s, 3m10y."""
    rows = {t: latest.get(f"UST_PAR_{t}") for t in build.CURVE_TENORS}
    held = [r["session_date"] for r in rows.values() if r]
    if not held:
        return None
    day = max(held)
    tenors = [{"tenor": t, "months": _MONTHS[t], "value": r["close"]} for t, r in rows.items()
              if r and r["session_date"] == day]
    ten, three = rows.get("10Y"), rows.get("3M")
    m3y10 = None
    if ten and three and ten["session_date"] == three["session_date"]:
        a, b = json.loads(ten["spark"] or "[]"), json.loads(three["spark"] or "[]")
        m3y10 = {"value": round(ten["close"] - three["close"], 4), "as_of": str(ten["session_date"]),
                 "source": "UST_PAR_10Y - UST_PAR_3M, same session",
                 "line": [round(x - y, 4) for x, y in zip(a, b)] if len(a) == len(b) else []}
    s2s10 = _tile(latest.get("T10Y2Y"))
    if s2s10:
        s2s10["source"] = "FRED T10Y2Y"
    return {"as_of": str(day), "source": "US Treasury daily par yield curve (par, not CMT)", "unit": "%",
            "tenors": tenors, "tenors_older": len(held) - len(tenors),
            "spreads": {"2s10s": s2s10, "3m10y": m3y10}}


def vix_part(latest: dict[str, dict]) -> dict | None:
    """Cboe's VIX index term structure on its newest session, with VVIX. Not the futures curve."""
    rows = [(k, d, latest.get(k)) for k, d in VIX_DAYS]
    held = [r["session_date"] for _, _, r in rows if r]
    if not held:
        return None
    day = max(held)
    curve = [{"series": k, "days": d, "value": r["close"], "change": r.get("change")}
             for k, d, r in rows if r and r["session_date"] == day]
    by = {c["series"]: c["value"] for c in curve}
    ratio = round(by["VIX3M"] / by["VIX"], 4) if by.get("VIX") and by.get("VIX3M") else None
    return {"as_of": str(day), "source": "Cboe volatility indices (index term structure, not futures)",
            "curve": curve, "vix3m_over_vix": ratio, "vvix": _tile(latest.get("VVIX"))}


def series_part(latest: dict[str, dict]) -> dict | None:
    """The macro tiles, each with its own session and source; a series not stored is left out."""
    tiles = []
    for key, label, unit, source in TILES:
        t = _tile(latest.get(key))
        if t:
            tiles.append({"series": key, "label": label, "unit": unit, "source": source, **t})
    if not tiles:
        return None
    return {"as_of": max(t["as_of"] for t in tiles), "source": "market store (FRED, Yahoo)", "tiles": tiles}


def calendar_part(now: float) -> dict | None:
    """The ``CALENDAR_LIMIT`` most important economic releases of the coming ``CALENDAR_DAYS`` days, in time order,
    from the News board's file.

    The News board's own reader (#217), the same rows the v1 calendar card shows; FDA dates are that board's other
    calendar and are left out. ``None`` when the News board is not built.
    """
    from revenuechaser.core import rawstore
    from revenuechaser.module_news import store_reads as news_reads
    from revenuechaser.module_news.calendar import FDA_TYPE
    if not rawstore.board_db_path("news").exists():
        return None
    live = [e for e in news_reads.live_events_in_window(now, now + CALENDAR_DAYS * 86400) if e.get("type") != FDA_TYPE]
    # The most important releases of the window, earliest first on a tie, then shown in time order: the first 12
    # by time were all importance-1 Treasury auctions on the live store (6 Dec 2026).
    keep = sorted(live, key=lambda e: -(e.get("importance") or 1))[:CALENDAR_LIMIT]
    rows = sorted(keep, key=lambda e: (e["event_ts"], e["event"]))
    return {"as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "source": "News board calendar (TradingView, Federal Reserve Board)",
            "note": "Fed: Board members only; regional Fed presidents' speeches have no source",
            "days": CALENDAR_DAYS,
            "events": [{"ts": e["event_ts"], "event": e["event"], "type": e.get("type"),
                        "importance": e.get("importance"), "forecast": e.get("forecast"), "prev": e.get("prev"),
                        "period": e.get("reported_period")} for e in rows]}


logger = logging.getLogger(__name__)


def _guarded(what: str, read):
    """One owner's read; a failure costs that tile (logged), never the Welcome job."""
    try:
        return read()
    except Exception:                     # noqa: BLE001 - the tile shows "—" and the log says why
        logger.exception("Welcome boards tile %s not read", what)
        return None


def boards_part() -> dict | None:
    """Four tiles from other boards' stored output, each the owner's own number for its own day (#1834 N7).

    - ``swing``: the Swing board's regime, from its ``swing-head`` part (``module_swing_potential.head``).
    - ``turnaround``: the Fundamentals Turnaround picks frozen on the newest day (``core.ledger.newest_day``).
    - ``sector``: the Sector Rotation board's strongest sector fund (``module_sector_rotation.report``).
    - ``earnings``: the Earnings Radar cards frozen on the newest day (``core.ledger.newest_day``).

    A tile with nothing stored is absent (the web draws "—" in its place); no part when all four are absent.
    """
    from revenuechaser.core import ledger
    from revenuechaser.module_fundamentals.freeze import TURN_SOURCE
    from revenuechaser.module_sector_rotation.report import strongest_sector
    from revenuechaser.module_swing_potential import head as swing_head

    tiles = {}
    swing = _guarded("swing", swing_head.read)
    if swing and swing.get("data_as_of"):
        tiles["swing"] = {"as_of": str(swing["data_as_of"]), **{k: swing.get(k) for k in swing_head.SUMMARY_KEYS}}
    for key, source in (("turnaround", TURN_SOURCE), ("earnings", EARNINGS_SOURCE)):
        day = _guarded(key, lambda source=source: ledger.newest_day(source))
        if day:
            tiles[key] = {"as_of": day["forecast_date"], "count": day["count"], "model_version": day["model_version"]}
    sector = _guarded("sector", strongest_sector)
    if sector:
        tiles["sector"] = sector
    if not tiles:
        return None
    days = [str(t["as_of"])[:10] for t in tiles.values() if t.get("as_of")]  # ISO days compare as text
    return {"as_of": max(days, default=None),
            "source": "Swing Potential, Fundamentals (Turnaround), Sector Rotation and Earnings Radar stored output",
            "tiles": tiles}


def parts(now: float | None = None) -> dict[str, dict]:
    """``{key: payload}`` of every widget part the board has data for; a widget with nothing stored has no part."""
    now = time.time() if now is None else now
    out = {}
    breadth = breadth_part(store_reads.breadth_rows(build.SPARK_DAYS))
    if breadth is not None:
        out[BREADTH] = breadth
    latest = store_reads.latest_snapshot_by_series()
    for key, make in ((CURVE, curve_part), (VIX, vix_part), (SERIES, series_part)):
        part = make(latest)
        if part is not None:
            out[key] = part
    calendar = calendar_part(now)
    if calendar is not None:
        out[CALENDAR] = calendar
    boards = boards_part()
    if boards is not None:
        out[BOARDS] = boards
    stressed = stress.part(build.ny_day(now))
    if stressed is not None:
        out[STRESS] = stressed
    scored = risk.part(build.ny_day(now))
    if scored is not None:
        out[RISK] = scored
    return out


def payload(parts_: dict[str, dict], generated_at: str) -> dict:
    """The Welcome envelope's ``data``: an index of the parts, not the parts themselves."""
    return {"generated_at": generated_at,
            "parts": {key: part.get("as_of") for key, part in sorted(parts_.items())}}
