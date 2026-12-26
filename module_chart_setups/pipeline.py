"""One Chart Setups scan (#68): the stored stocks and their daily bars, to the companies that meet each rule.

Store only: no provider is asked. ``as_of`` is the newest session the prices store holds in full (SPY's), never later
than the latest complete one, as Lifecycle's.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pandas as pd

from revenuechaser.core import calendar, job_control, merger_filings
from revenuechaser.core import universe as _universe
from revenuechaser.core.config import to_float
from revenuechaser.core.gics_map import canonical_sector
from revenuechaser.core.index_registry import annotate_cards
from revenuechaser.core.taxonomy import assign_themes
from revenuechaser.module_chart_setups import setups, v2_layout
from revenuechaser.rcdata import read

HISTORY = timedelta(days=1450)       # about 1,000 sessions: the oldest close weighs under 0.01 % in a 200-day average
CHUNK = 50                           # names per price read: 50 add 470 MB at the peak, 100 add 571 and 500 add 1,254 (server, 25 Dec 2026)
OUTAGE_SHARE = 0.05                  # more names than this without the session's bar: a prices fault, not halts


def session(now=None) -> date | None:
    # Not ``screen_common.bars_reference_session``: the view it reads takes 1.4 GB for the same date (25 Dec 2026).
    stored = read.last_sessions(["SPY"]).get("SPY")
    return None if stored is None else min(stored, calendar.latest_complete_session(now))


def stocks() -> dict[str, dict]:
    """The live list's operating companies by ticker, ADRs included: no fund, SPAC, preferred, unit or warrant."""
    excluded = _universe.excluded_tickers()
    rows = {r["ticker"]: r for r in _universe.universe_with_stats()[0] if r["ticker"] not in excluded}
    return dict(sorted(rows.items()))


def days(tickers: list[str], as_of: date) -> Iterator[pd.DataFrame]:
    """``setups.columns`` of every stored session up to ``as_of``, with ``ticker``, ``session_date`` and ``price``, a
    frame a price read. On the newest stored session the price is the traded close."""
    for i in range(0, len(tickers), CHUNK):
        job_control.checkpoint()
        bars = read.ticker_bars(tickers[i:i + CHUNK], as_of - HISTORY, as_of, basis="total_return")
        parts = [pd.concat([one[["ticker", "session_date"]], one["close"].rename("price"), setups.columns(one)], axis=1)
                 for _, one in bars.groupby("ticker", sort=True)]
        if parts:
            yield pd.concat(parts, ignore_index=True)


def _company(row: dict) -> dict:
    """What the screen says and filters of a company, beside its figures."""
    return {"name": row.get("name") or "", "sector": canonical_sector(row.get("sector")) or "", "industry": row.get("industry") or "",
            "market_cap": to_float(row.get("market_cap")), "themes": assign_themes(row["ticker"])}


def _nothing_to_read(names: dict, as_of: date | None) -> str:
    if not names:
        return "No stored list of companies could be read. The nightly build brings it."
    return "" if as_of else "No stored daily prices yet. The nightly build brings them."


def run_scan(now=None) -> dict:
    """The board's payload: ``setups`` holds each shown setup's rows by ticker, ``data_as_of`` the day they are of and ``newest``
    the newest complete session. ``stale`` names the companies without a bar on the day; one of them is never listed
    with an older day's values."""
    as_of, names = session(now), stocks()
    reason = _nothing_to_read(names, as_of)
    found: dict[str, list[dict]] = {key: [] for key in v2_layout.SHOWN}
    seen: set[str] = set()
    for frame in days(list(names), as_of) if not reason else ():
        today = frame[frame["session_date"] == pd.Timestamp(as_of)]
        seen.update(today["ticker"])
        for key, rows in found.items():
            hits = today[setups.meets(key, today)].drop(columns="session_date")
            rows.extend({k: None if pd.isna(v) else v for k, v in r.items()} | _company(names[r["ticker"]])
                        for r in hits.to_dict("records"))
    mergers = merger_filings.newest({r["ticker"] for rows in found.values() for r in rows}, as_of) if not reason else {}
    for rows in found.values():
        annotate_cards(rows)
        for r in rows:
            r["merger_filed"] = mergers[r["ticker"]].isoformat() if r["ticker"] in mergers else None
    stale = [] if reason else [t for t in names if t not in seen]
    return {"data_as_of": as_of.isoformat() if as_of else None, "newest": calendar.latest_complete_session(now).isoformat(),
            "no_data": bool(reason), "no_data_message": reason, "checked": 0 if reason else len(names), "stale": stale,
            "prices_outage": len(stale) > OUTAGE_SHARE * len(names), "setups": found}
