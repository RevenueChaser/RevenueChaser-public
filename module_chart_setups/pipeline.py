"""One Chart Setups scan (#68): the stored stocks and their daily bars, to the companies that meet each rule.

Store only: no provider is asked. ``as_of`` is the newest session the prices store holds in full (SPY's), never later
than the latest complete one, as Lifecycle's.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pandas as pd

from revenuechaser.core import calendar, job_control, screen_common
from revenuechaser.core import universe as _universe
from revenuechaser.module_chart_setups import setups
from revenuechaser.rcdata import read

HISTORY = timedelta(days=1450)       # about 1,000 sessions: the oldest close weighs under 0.01 % in a 200-day average
CHUNK = 500                          # names per price read, so a stopped job ends between two reads
OUTAGE_SHARE = 0.05                  # more names than this without the session's bar: a prices fault, not halts


def session(now=None) -> date | None:
    stored = screen_common.bars_reference_session()
    return None if stored is None else min(stored, calendar.latest_complete_session(now))


def stocks() -> list[str]:
    """The live list's operating companies, ADRs included: no fund, SPAC, preferred, unit or warrant."""
    excluded = _universe.excluded_tickers()
    return sorted(r["ticker"] for r in _universe.universe_with_stats()[0] if r["ticker"] not in excluded)


def days(tickers: list[str], as_of: date) -> Iterator[pd.DataFrame]:
    """``setups.columns`` of every stored session up to ``as_of``, with ``ticker`` and ``session_date``, a frame a
    price read."""
    for i in range(0, len(tickers), CHUNK):
        job_control.checkpoint()
        bars = read.ticker_bars(tickers[i:i + CHUNK], as_of - HISTORY, as_of, basis="total_return")
        parts = [pd.concat([one[["ticker", "session_date"]], setups.columns(one)], axis=1)
                 for _, one in bars.groupby("ticker", sort=True)]
        if parts:
            yield pd.concat(parts, ignore_index=True)


def run_scan(now=None) -> dict:
    """``{"data_as_of", "checked", "stale", "prices_outage", "setups": {setup: [row, ...]}}``. ``stale`` names the
    companies without a bar on the session; one of them is never listed with an older day's values."""
    as_of = session(now)
    names = stocks() if as_of else []
    found: dict[str, list[dict]] = {key: [] for key in setups.SETUPS}
    seen: set[str] = set()
    for frame in days(names, as_of):
        today = frame[frame["session_date"] == pd.Timestamp(as_of)]
        seen.update(today["ticker"])
        for key, rows in found.items():
            hits = today[setups.meets(key, today)].drop(columns="session_date")
            rows.extend({k: None if pd.isna(v) else v for k, v in r.items()} for r in hits.to_dict("records"))
    stale = [t for t in names if t not in seen]
    return {"data_as_of": as_of.isoformat() if as_of else None, "checked": len(names), "stale": stale,
            "prices_outage": len(stale) > OUTAGE_SHARE * len(names), "setups": found}
