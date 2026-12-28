"""What v2's Sector Rotation screen reads (claude-coordinator ``repos/revenuechaser/_V2plan/plans/
2026-12-24_0425_claude-a_v2-sector-rotation-plan.md``): v1's own map, table, cards and notes as data, in the words v1's
page writes. Read live from the stores as v1's Refresh is. No provider call, no write, no file.
"""
from __future__ import annotations

import json
import math
from datetime import date

from revenuechaser.core import rotation_reference
from revenuechaser.core.html_safe import plain
from revenuechaser.core.ownership import etf_13f_text

from . import report, store
from .universe import MACRO_SERIES

BENCHMARK = "SPY"
#: v1's help ends with what its Fetch and Refresh do; v2 has one press.
REFRESH_WORDS = ("The map is computed from the stored daily prices every night and stored as a snapshot. REFRESH reads the "
                 "newest snapshot again; the board itself calls no provider.")
#: v1's empty page tells to click Refresh; in v2 the nightly run brings the first snapshot.
EMPTY = "No Sector Rotation data yet. The nightly run stores the first snapshot."
NO_HOLDINGS = "No stored holdings for this ETF yet — the spine holds no list for it."
NO_INDUSTRIES = "No industry holdings yet — refresh the shared universe first."


def _finite(v):
    """A NaN the store carries is a missing value on the screen."""
    return None if isinstance(v, float) and not math.isfinite(v) else v


def _name(ticker: str) -> str:
    return rotation_reference.rotation_etfs().get(ticker, {}).get("name", "")


def _fetched(stamp) -> str:
    """The snapshot's time as v1's header cuts it."""
    text = stamp if isinstance(stamp, str) else stamp.isoformat(timespec="minutes") if stamp else ""
    return text[:16].replace("T", " ")


def _paragraphs(note: str) -> list[str]:
    return [plain(p) for p in note.replace("{benchmark}", BENCHMARK).split("<br>")]


def _ranked(items: list) -> list[dict]:
    return [{"ticker": s.ticker, "name": _name(s.ticker), "quadrant": s.rrg_quadrant,
             "ratio": report.rs_ratio_text(s.rs_ratio_z), "differs": report.differs_from_quadrant(s)} for s in items]


def _rows(snapshots: list, early: set[str], etfs: list[dict]) -> list[dict]:
    """The fund table: v1's values, and its words for the cells that are more than one number."""
    from revenuechaser.module_watchlists.board import class_labels

    ordered = report.table_order(snapshots)
    labels = class_labels([s.ticker for s in ordered if s.ticker not in MACRO_SERIES])
    path = {e["ticker"]: e for e in etfs}
    out = []
    for s in ordered:
        t = s.ticker
        on_map = path.get(t, {})
        out.append({
            "ticker": t, "name": _name(t) or t, "group": s.group_name, "by_data": labels.get(t) or "",
            "quadrant": s.rrg_quadrant, "early": t in early, "watch": t not in MACRO_SERIES,
            "holds": s.group_name in ("sector", "theme"),
            "rs_1w": _finite(s.rs_1w), "rs_1m": _finite(s.rs_1m), "rs_3m": _finite(s.rs_3m),
            "ratio": None if _finite(s.rs_ratio_z) is None else 100 + s.rs_ratio_z,
            "momentum": None if _finite(s.rs_momentum_z) is None else 100 + s.rs_momentum_z,
            "close": _finite(s.close_price), "price": report._format_close(t, _finite(s.close_price)),
            # None: not a dot on the map (a macro series, or no position this week).
            "points": on_map.get("points"), "weeks_in_quadrant": on_map.get("weeks_in_quadrant"),
            "weeks_at_least": on_map.get("weeks_at_least", False), "differs": on_map.get("differs", ""),
        })
    return out


def _macro(as_of: date) -> dict | None:
    from .engine import macro_table
    try:
        rows = macro_table(as_of)
    except Exception:                                   # noqa: BLE001 - no market store: no section, as in v1
        rows = []
    if not rows:
        return None
    return {"note": report.MACRO_NOTE,
            "rows": [{"ticker": r["ticker"], "block": r["block"], "name": r["name"], "last": report.macro_last(r), "last_date": r["last_date"],
                      **{k: {"n": r[k], "text": report.macro_change(r[k], r["unit"])} for k in ("chg_1w", "chg_4w", "chg_13w")},
                      "pct_1y": r["pct_1y"], "spark": r["spark"]} for r in rows]}


def _newest() -> list:
    """The newest stored snapshot, as v1's Refresh reads it."""
    dates = store.list_snapshot_dates()
    stored = (store.load_snapshot(date.fromisoformat(dates[-1])) or {}) if dates else {}
    return report._rows_to_snapshots(stored.get("etfs") or [])


def answer() -> dict:
    """The page as it opens; ``as_of`` is None while no snapshot is stored. The slow parts stand in :func:`extras`."""
    help_words = [plain(report.HELP), REFRESH_WORDS]
    snapshots = _newest()
    if not snapshots:
        return {"ok": True, "as_of": None, "message": EMPTY, "help": help_words}
    as_of = max(s.as_of_date for s in snapshots)
    counts, breakdowns, early = report.sector_cards(snapshots, as_of)
    strongest, weakest = report.strongest_weakest(snapshots)
    on_map = report._rrg_payload(snapshots, as_of)
    out = {
        "ok": True, "as_of": as_of.isoformat(), "fetched": _fetched(report._snapshot_fetched_at(as_of)), "count": len(snapshots),
        "sub": f"{len(snapshots)} ETFs | vs {BENCHMARK}, total return, completed weeks", "help": help_words,
        "notes": [*_paragraphs(report.MAP_NOTE), *_paragraphs(report.METHOD_NOTE)],
        "counts": counts, "early": [{"ticker": t, "name": _name(t)} for t in sorted(early)],
        "breakdowns": [{"ticker": t, "name": _name(t)} for t in breakdowns],
        "strongest": _ranked(strongest), "weakest": _ranked(weakest),
        "groups": report.map_groups(snapshots), "industry": sorted(rotation_reference.industry_map_etfs()),
        "themes": report.coarse_theme_catalog(),
        "rows": _rows(snapshots, early, on_map["etfs"]), "trail_note": on_map["note"], "macro": _macro(as_of),
    }
    # v1's page script takes a NaN; a JSON answer that holds one cannot be read at all.
    return json.loads(json.dumps(out), parse_constant=lambda _: None)


def extras() -> dict:
    """What the page fills in after it stands: the money of each fund (net creations, the 13F holders) and how the
    early-turn rule has done. Together they take longer than the rest of the page (measured on the live store, 24 Dec 2026)."""
    from .etf_flow import read_fund_flows
    snapshots = _newest()
    if not snapshots:
        return {"ok": True, "early_note": "", "funds": {}}
    owners = report._etf_owners([s.ticker for s in snapshots if s.ticker not in MACRO_SERIES])
    flows = read_fund_flows([s.ticker for s in snapshots], {s.ticker: s.group_name for s in snapshots})
    funds = {}
    for t in (s.ticker for s in snapshots):
        own = owners.get(t) or {}
        holders, money = etf_13f_text(owners.get(t))
        funds[t] = {
            **{f"flow_{key}": dict(zip(("pct", "text", "title"), report.flow_words(flows.get(t), key))) for key in ("1w", "4w")},
            "holders": {"n": own.get("holders"), "text": holders}, "held": {"n": own.get("value"), "text": money},
            "owners_title": f"13F, quarter ending {own['period']}" if own.get("period") else "",
        }
    out = {"ok": True, "early_note": report.early_turn_caption(max(s.as_of_date for s in snapshots)), "funds": funds}
    return json.loads(json.dumps(out), parse_constant=lambda _: None)


def extras_whole(body: dict) -> bool:
    """False when one of the reads came back with nothing, which is also how v1's readers report a failed one."""
    funds = body["funds"].values()
    return any(f["holders"]["n"] is not None for f in funds) and any(f["flow_1w"]["title"] for f in funds)


def up_volume(board: dict) -> dict:
    """v1's up-volume panel from the board its job keeps (``/api/moneyflow``): the two lists by the sign rule of the page
    (DF70), and its three states in words."""
    ups, downs = board.get("inflows") or [], board.get("outflows") or []

    def side(rows: list[dict], sign: int, none: str) -> dict:
        kept = [r for r in rows if r.get("flow_score") is not None and r["flow_score"] * sign > 0]
        return {"rows": [{"ticker": r["ticker"], "name": r.get("name") or "", "score": r["flow_score"]} for r in kept],
                "empty": "" if kept else none if ups or downs else "No data yet."}

    missing = board.get("missing") or []
    stamp = str(board.get("generated_at") or "").replace("T", " ")[:16]
    return {
        "asof": f"as of {stamp}" if stamp else "not fetched yet — refreshed after each Rotation Fetch",
        "up": side(ups, 1, "No ETF with a positive score."), "down": side(downs, -1, "No ETF with a negative score."),
        "partial": (f"Partial leaderboard: {len(missing)} ETF(s) have too few stored daily bars for the window"
                    + (f" ({', '.join(missing)})" if missing else "") + ", so the ranking may be incomplete.") if board.get("partial") else "",
        "about": _paragraphs(report.SCORE_NOTE),
    }


def holdings(ticker: str, listed) -> dict:
    """What v1 opens under a fund's row: a sector's industries, else the fund's top holdings with their strength from the
    last Fetch, else ``listed(ticker)``, the spine's own list. Its source is always named: v1 leaves the line out on a list
    from the Fetch, and a list of TickerInside may not be shown without it (CC BY 4.0)."""
    from .engine import sector_etf_trees
    from .etf_holdings import stored_holdings
    try:
        tree = sector_etf_trees().get(ticker)
    except Exception:                                   # noqa: BLE001 - the universe cannot be read: the fund's own list
        tree = None
    if tree is not None:
        rows = [{"industry": g.get("industry") or report.UNCLASSIFIED, "ticker": h.get("ticker") or "", "name": h.get("name") or "",
                 "weight": h.get("weight", 0)} for g in tree for h in g.get("holdings") or []]
        return {"ok": True, "ticker": ticker, "kind": "industries", "title": "Industry holdings — cap-weighted", "rows": rows,
                "source": "", "link": None, "empty": "" if rows else NO_INDUSTRIES}
    rows = store.load_holdings_cache(ticker, any_age=True) or listed(ticker) or []
    origin = rows if any(r.get("provider") for r in rows) else stored_holdings(ticker) if rows else []
    first = next((r for r in origin if r.get("provider")), {})
    link = report.ATTRIBUTION.get(str(first.get("provider")))
    return {
        "ok": True, "ticker": ticker, "kind": "holdings", "title": f"Top holdings — RS vs {BENCHMARK}",
        "rows": [{"ticker": str(r.get("ticker") or ""), "name": str(r.get("name") or ""), "weight": r.get("weight") or 0,
                  **{k: _finite(r.get(k)) for k in ("rs_1w", "rs_1m", "rs_3m", "close")}} for r in rows],
        "source": report.holdings_source_note(origin),
        "link": None if link is None else {"label": report.PROVIDER_LABELS.get(str(first["provider"])), "url": link[0], "licence": link[1]},
        "empty": "" if rows else NO_HOLDINGS,
    }


#: v1's week picker goes back this far; a longer range keeps its newest weeks.
TRAIL_WEEKS = 26


def trail(start: date | None, end: date | None) -> dict:
    """Every fund's path over the stored weeks between two of ``weeks``, the last eight without them. A point is a completed week, as on
    the map (``early_turn.completed_week``), and stands on its scale around 100; v1's trail page samples calendar weeks and
    still draws the older scale around 0."""
    from .early_turn import completed_week
    last: dict[str, str] = {}                           # completed week: its last stored session
    for day in store.list_snapshot_dates():
        last[completed_week(date.fromisoformat(day))] = day
    weeks = [{"week": wk, "day": day, "label": report._week_label(wk)} for wk, day in sorted(last.items())]
    if not weeks:
        return {"ok": True, "weeks": [], "start": None, "end": None, "etfs": []}
    since = weeks[-8:][0]["week"] if start is None else start.isoformat()
    until = weeks[-1]["week"] if end is None else end.isoformat()
    picked = [w for w in weeks if since <= w["week"] <= until][-TRAIL_WEEKS:]
    since = max(since, picked[0]["week"]) if picked else since
    stored = store.load_range(date.fromisoformat(picked[0]["day"]), date.fromisoformat(picked[-1]["day"])) if picked else {}
    paths: dict[str, list] = {}
    for i, w in enumerate(picked):
        for r in stored.get(w["day"], []):
            rz, mz = _finite(r.get("rs_ratio_z")), _finite(r.get("rs_momentum_z"))
            if rz is None or mz is None or r["ticker"] in MACRO_SERIES:
                continue
            paths.setdefault(r["ticker"], [None] * len(picked))[i] = {
                "ratio": round(100 + rz, 3), "momentum": round(100 + mz, 3), "quadrant": r.get("quadrant") or "",
                **{k: _finite(r.get(k)) for k in ("rs_1w", "rs_1m", "rs_3m")}}
    funds = rotation_reference.rotation_etfs()
    etfs = [{"ticker": t, "name": funds.get(t, {}).get("name", ""), "group": funds.get(t, {}).get("group", ""), "points": p}
            for t, p in sorted(paths.items())]
    return {"ok": True, "weeks": weeks, "start": since, "end": until, "etfs": etfs}
