"""Pure projections of the typed ThetaData evening chain (``thetadata_option_chain``) into the frozen UW tables
``option_strike``, ``option_expiry``, ``option_daily``, ``option_eod`` and ``er_options`` (#2017/#2019).

The table schemas do not change: UW's rows remain the history, and ThetaData's derived rows carry the same columns
with ``source='thetadata'``. Every derived row copies the five provenance columns of its input row(s); fields a
projection does not fill stay absent so the table loader reads them as NULL.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from ....core import gex
from .. import base
from . import tables

CONTRACT_SIZE = 100
PROVENANCE = ("source", "source_as_of", "fetched_at", "run_id", "observed")


def _prov(row: dict) -> dict:
    """The five provenance columns of an input chain row."""
    return {k: row.get(k) for k in PROVENANCE}


def _side(row: dict) -> str | None:
    """``call`` or ``put`` from the chain's ``right`` (ThetaData spells it C/P)."""
    right = str(row.get("right") or "").strip().upper()
    if right in ("C", "CALL"):
        return "call"
    if right in ("P", "PUT"):
        return "put"
    return None


def _spot(rows: list[dict]):
    for row in rows:
        if row.get("spot") is not None:
            return row["spot"]
    return None


def _gex_rows(rows: list[dict]) -> list[dict]:
    """The contract rows reshaped for ``core.gex``'s strike/profile helpers."""
    return [{"strike": r.get("strike"), "option_type": _side(r), "gamma": r.get("gamma"),
             "open_interest": r.get("open_interest"), "iv": r.get("iv"), "years": _years(r)} for r in rows]


def _years(row: dict) -> float | None:
    """Years to expiry for the zero-gamma flip; None (out of the re-priced book, kept for the walls) for a contract
    that expires on the session, which an evening chain holds already expired."""
    expiry, session = row.get("expiry"), row.get("session_date")
    if expiry is None or session is None or expiry <= session:
        return None
    return (expiry - session).days / 365.0


def _flip(profile: dict) -> float | None:
    """The stored ``gamma_flip``: the re-priced zero-gamma level only, never the cumulative crossing (#2445)."""
    return profile.get("flip") if profile.get("flip_method") == "repriced" else None


def _premium(row: dict) -> float:
    """The contract's day premium: ``day_volume * day_close * CONTRACT_SIZE`` (no close -> 0)."""
    volume = row.get("day_volume") or 0
    close = row.get("day_close") or 0.0
    return volume * close * CONTRACT_SIZE


def _sum_count(rows: list[dict], key: str) -> int:
    return sum((r.get(key) or 0) for r in rows)


def _sum_oi(rows: list[dict]) -> int | None:
    values = [r["open_interest"] for r in rows if r.get("open_interest") is not None]
    return sum(values) if values else None


def strike_rows(rows: list[dict], set_name: str) -> list[dict]:
    """``option_strike`` rows of one name: one row per strike over all expiries, with the spot exposures and the
    dollar-gamma exposure in UW's signs (calls positive, puts negative); empty without a spot."""
    if not rows:
        return []
    spot = _spot(rows)
    if not spot:
        return []
    first = rows[0]
    snapshot = next((r.get("quote_cutoff") for r in rows if r.get("quote_cutoff") is not None), None)
    out = []
    for item in gex.strike_exposure(_gex_rows(rows), spot):
        out.append({
            "session_date": first.get("session_date"),
            "ticker": first.get("ticker"),
            "set_name": set_name,
            "strike": item["strike"],
            "price": spot,
            "call_gamma_oi": item["call"],
            "put_gamma_oi": item["put"],
            # UW's ``*_gex`` is another convention than gamma x OI x spot^2 (live 2026-12-04: ratio ~6e-4, not 1).
            "call_gex": None,
            "put_gex": None,
            "snapshot_time": snapshot,
            **_prov(first),
        })
    return out


def expiry_rows(rows: list[dict], set_name: str) -> list[dict]:
    """``option_expiry`` rows of one name: one row per expiry with the chain size, exposure, flow and term fields."""
    if not rows:
        return []
    from . import thetadata_option_chain
    by_expiry: dict[date, list[dict]] = {}
    for row in rows:
        by_expiry.setdefault(row["expiry"], []).append(row)
    out = []
    for expiry in sorted(by_expiry):
        group = by_expiry[expiry]
        first = group[0]
        session = first.get("session_date")
        spot = _spot(group)
        calls = [r for r in group if _side(r) == "call"]
        puts = [r for r in group if _side(r) == "put"]
        mids: dict[float, dict[str, float]] = {}
        for row in group:
            side = _side(row)
            if (side is not None and row.get("mid") is not None and row.get("strike") is not None
                    and not row.get("quote_stale")):     # a stale quote is not the session's price
                mids.setdefault(row["strike"], {})[side] = row["mid"]
        both = [k for k, v in mids.items() if "call" in v and "put" in v]
        implied_move = implied_move_perc = None
        if spot and both:
            atm = min(both, key=lambda k: (abs(k - spot), k))
            implied_move = mids[atm]["call"] + mids[atm]["put"]
            implied_move_perc = implied_move / spot
        out.append({
            "session_date": session,
            "ticker": first.get("ticker"),
            "set_name": set_name,
            "expiry": expiry,
            "days_to_expiry": (expiry - session).days,
            "chains": len(group),
            "open_interest": _sum_oi(group),
            "volume": _sum_count(group, "day_volume"),
            "call_gex": None,             # UW's own convention; not derivable from the chain (see strike_rows)
            "put_gex": None,
            "call_premium": sum(_premium(r) for r in calls),
            "put_premium": sum(_premium(r) for r in puts),
            "call_volume": _sum_count(calls, "day_volume"),
            "put_volume": _sum_count(puts, "day_volume"),
            "call_trades": _sum_count(calls, "day_trades"),
            "put_trades": _sum_count(puts, "day_trades"),
            "volatility": thetadata_option_chain.atm_iv(group),
            "implied_move": implied_move,
            "implied_move_perc": implied_move_perc,
            **_prov(first),
        })
    return out


def daily_row(rows: list[dict]) -> dict | None:
    """The ``option_daily`` row of one list name; None without rows."""
    if not rows:
        return None
    first = rows[0]
    spot = _spot(rows)
    profile = gex.chain_profile(_gex_rows(rows), spot)
    calls = [r for r in rows if _side(r) == "call"]
    puts = [r for r in rows if _side(r) == "put"]
    return {
        "session_date": first.get("session_date"),
        "ticker": first.get("ticker"),
        "expiries": len({r["expiry"] for r in rows if r.get("expiry") is not None}),
        "contracts": len(rows),
        "call_wall": profile.get("call_wall"),
        "put_wall": profile.get("put_wall"),
        "gamma_flip": _flip(profile),
        "call_volume": _sum_count(calls, "day_volume"),
        "put_volume": _sum_count(puts, "day_volume"),
        "call_open_interest": _sum_oi(calls),
        "put_open_interest": _sum_oi(puts),
        "call_premium": sum(_premium(r) for r in calls),
        "put_premium": sum(_premium(r) for r in puts),
        "close": spot,
        **_prov(first),
    }


def eod_rows(rows: list[dict]) -> list[dict]:
    """``option_eod`` rows of one name, one per contract of the typed chain."""
    out = []
    for row in rows:
        session = row.get("session_date")
        expiry = row.get("expiry")
        out.append({
            "session_date": session,
            "ticker": row.get("ticker"),
            "option_symbol": row.get("contract"),
            "expiry": expiry,
            "strike": row.get("strike"),
            "option_type": _side(row),
            "days_to_expiry": (expiry - session).days if expiry is not None and session is not None else None,
            "nbbo_bid": None if row.get("quote_stale") else row.get("bid"),
            "nbbo_ask": None if row.get("quote_stale") else row.get("ask"),
            "last_price": row.get("day_close"),
            "high_price": row.get("day_high"),
            "low_price": row.get("day_low"),
            "total_premium": _premium(row),
            "implied_volatility": row.get("iv"),
            "delta": row.get("delta"),
            "gamma": row.get("gamma"),
            "open_interest": row.get("open_interest"),
            "volume": row.get("day_volume"),
            **_prov(row),
        })
    return out


def er_row(rows: list[dict], report_date, report_session) -> dict | None:
    """The ``er_options`` row of one reporting name; None without rows."""
    if not rows:
        return None
    first = rows[0]
    spot = _spot(rows)
    profile = gex.chain_profile(_gex_rows(rows), spot)
    calls = [r for r in rows if _side(r) == "call"]
    puts = [r for r in rows if _side(r) == "put"]
    return {
        "session_date": first.get("session_date"),
        "ticker": first.get("ticker"),
        "report_date": report_date,
        "report_session": report_session,
        "option_volume": _sum_count(rows, "day_volume"),
        "total_open_interest": _sum_oi(rows),
        "dollar_option_volume": sum(_premium(r) for r in rows),
        "strikes": len({r.get("strike") for r in rows if r.get("strike") is not None}),
        "expiries": len({r.get("expiry") for r in rows if r.get("expiry") is not None}),
        "call_wall": profile.get("call_wall"),
        "put_wall": profile.get("put_wall"),
        "gamma_flip": _flip(profile),
        "call_volume": _sum_count(calls, "day_volume"),
        "put_volume": _sum_count(puts, "day_volume"),
        "call_open_interest": _sum_oi(calls),
        "put_open_interest": _sum_oi(puts),
        "call_premium": sum(_premium(r) for r in calls),
        "put_premium": sum(_premium(r) for r in puts),
        **_prov(first),
    }


def derive_session(session: date, served_sets: dict, reports: dict) -> list[Path]:
    """Derive and upsert the five tables for one typed evening session from its chain Parquet.

    ``served_sets['list']`` names get the ``list`` strike, expiry and daily rows; ``reports`` maps a ticker to
    ``(report_date, report_time)`` and gets the ``earnings`` strike and expiry rows plus ``er_options``; every
    derived ticker gets its ``option_eod`` rows once. Empty results write no partition.
    """
    from . import thetadata_option_chain
    list_set = set(served_sets.get("list") or ())
    report_map = dict(reports or {})
    wanted = sorted(list_set | set(report_map))
    if not wanted:
        return []
    folder = thetadata_option_chain.parquet_path(session, "x").parent
    if not folder.exists() or not any(folder.glob("*.parquet")):
        return []
    marks = ", ".join("?" * len(wanted))
    con = base.scratch_con()
    try:   # one glob over the session's root files (about 6,400), not a list of paths
        cur = con.execute(
            f"SELECT * FROM read_parquet({base.sql_path(folder / '*.parquet')}, union_by_name = true, "
            "hive_partitioning = false) "
            f"WHERE ticker IN ({marks}) ORDER BY ticker, expiry, strike, \"right\", contract", wanted)
        cols = [d[0] for d in cur.description]
        groups: dict[str, list[dict]] = {}
        for values in cur.fetchall():
            row = dict(zip(cols, values))
            groups.setdefault(row.get("ticker"), []).append(row)
    finally:
        con.close()
    by_table: dict[str, list[dict]] = {
        "option_strike": [], "option_expiry": [], "option_daily": [], "option_eod": [], "er_options": [],
    }
    for ticker in sorted(groups):
        rows = groups[ticker]
        if ticker in list_set:
            by_table["option_strike"].extend(strike_rows(rows, tables.SET_LIST))
            by_table["option_expiry"].extend(expiry_rows(rows, tables.SET_LIST))
            if (daily := daily_row(rows)) is not None:
                by_table["option_daily"].append(daily)
        if ticker in report_map:
            report_date, report_session = report_map[ticker]
            by_table["option_strike"].extend(strike_rows(rows, tables.SET_EARNINGS))
            by_table["option_expiry"].extend(expiry_rows(rows, tables.SET_EARNINGS))
            if (er := er_row(rows, report_date, report_session)) is not None:
                by_table["er_options"].append(er)
        by_table["option_eod"].extend(eod_rows(rows))
    out: list[Path] = []
    for table_name, rows in by_table.items():
        if rows:
            out.extend(tables.upsert(thetadata_option_chain.SOURCE, tables.TABLES[table_name], rows))
    return out
