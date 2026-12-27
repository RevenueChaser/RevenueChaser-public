"""``thetadata/vix_chain``: every evening, the whole VIX and VIXW option chain from ThetaData, with the open interest,
the day's volume and ThetaData's greeks, and its history from 2016 (avo 18 Dec 2026, "A ve b" and "B": the VIX chain
into the store, for a v2 VIX board; plan: claude-coordinator
``repos/revenuechaser/store_options/plans/2026-12-18_1614_claude-a_vix-chain-and-board.md``).

**Built like** ``thetadata/spx_chain`` and typed by its ``contract_rows`` and ``ibkr_spx_chain.strike_rows``, with
these differences, measured on 18 and 27 Dec 2026:

- **The quote is the one a minute before the options close**, 16:14 New York and 13:14 on a half day
  (:data:`QUOTE_AFTER_CLOSE`; #3002). The EOD row's bid and ask are the day's last quote, about 17:00: on 30 sessions of
  the last year they left the front expiry without a usable price on 20, the 16:14 quote on 5 (both legs within half
  their mid); at 16:15 the widest quotes are already wider than at 16:14. The history asks no quote, like the SPX
  chain's: such a session, and one typed before this change, has the EOD quote only.
- **No greeks of ours.** A VIX option is priced off the VIX future of its own expiry, not off the
  index; Black-76 on the index level (``F = S e^{RT}``) is wrong for it. The greeks are ThetaData's 17:15 ones
  (``greek_source`` 'thetadata'). ThetaData computes them on the index level too (``underlying_price`` 23.25 for all
  six expiries of 11 Dec 2026), so **the exposures are indicative**: the board says so. Its at-the-money volatility
  is its own, from those quotes (:func:`closing_quotes`, #3002).
- **The spot** is our store's Cboe VIX close (``market_series`` ``VIX``, the ``cboe`` source, from 1990), else the
  median ``underlying_price`` of ThetaData's greeks (the same level). ThetaData's ``index/history/eod`` for VIX is
  not asked: it answers only the last year on the FREE index tier.
- **Evening and history are the same calls** (``oi``, ``eod``, ``greeks`` per class; the evening also ``quote``), so
  ``backfill`` and ``fetch`` share ``_session``. In the evening a 472 or an empty answer leaves the session open for
  the next pass; in the history it is kept as no data (a past day does not change; 2016 has no greeks, so no gamma).

The history pull of 14 Dec 2026 (staging ``2026-12-14_VIX_history``, 2016-01-04 to 2026-12-11) has the raw layout and
names of this dataset: a seed copies its non-empty files in before the first ``backfill``, which then asks only what
is missing.

**Rows:** Parquet ``thetadata_vix_chain`` (one per contract) and ``vix_chain_expiry_strike`` (per session, expiry and
strike; ``spx_chain_expiry_strike``'s columns). The second is served since ``options`` 8
(``tables.VIX_CHAIN_EXPIRY_STRIKE``).

Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base, thetadata
from . import KIND, alpaca_chain, ibkr_spx_chain, tables
from . import thetadata_spx_chain as spx

NAME = "thetadata/vix_chain"
SOURCE = NAME
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = "thetadata"
CLASSES = ("VIX", "VIXW")
CHAIN_TABLE = "thetadata_vix_chain"
STRIKE_TABLE = "vix_chain_expiry_strike"
ENDPOINTS = spx.ENDPOINTS                    # quote, oi, eod, greeks
QUOTE_AFTER_CLOSE = timedelta(minutes=14)    # VIX options trade until 15 minutes after the stock market's close
HISTORY_FROM = spx.HISTORY_FROM

THETADATA_VIX_CHAIN = tables.Table(CHAIN_TABLE, spx.THETADATA_SPX_CHAIN.schema, spx.THETADATA_SPX_CHAIN.key, (SOURCE,))
VIX_CHAIN_EXPIRY_STRIKE = tables.VIX_CHAIN_EXPIRY_STRIKE      # served since options 8
OWNED = (STRIKE_TABLE,)


def session_root(session: date) -> Path:
    return base.raw_root() / "thetadata" / "vix_chain" / session.isoformat()


def answer_path(session: date, cls: str, stem: str) -> Path:
    return session_root(session) / f"{cls}_{stem}.csv.gz"


def spot_path(session: date) -> Path:
    return session_root(session) / "spot.csv.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def _params(stem: str, params: dict, cls: str, day: date) -> dict:
    out = spx._params(params, cls, day)
    if stem == "quote":
        # The half-day table starts in 2025: an older session is asked as a full day.
        close = calendar.market_close(day) if day.year in calendar.EARLY_CLOSES else calendar.session_close(day)
        out["time_of_day"] = f"{close + QUOTE_AFTER_CLOSE:%H:%M:%S}.000"
    return out


def _add_quotes(session: date, rows: list[dict]) -> None:
    """Put the quote before the close on the contract rows. After ``spx.contract_rows``, which would solve greeks of
    ours on the index level from a mid. A contract not quoted that day can answer with an older quote: not taken."""
    quotes = {(cls, q["expiration"][:10], float(q["strike"]), thetadata.right(q["right"])): q
              for cls in CLASSES for q in spx._csv(answer_path(session, cls, "quote"))
              if (q.get("timestamp") or "").startswith(session.isoformat())}
    for row in rows:
        q = quotes.get((row["trading_class"], row["expiry"].isoformat(), row["strike"], row["right"]))
        if q:
            bid, ask = spx._pos(q.get("bid")), spx._pos(q.get("ask"))
            row.update(bid=bid, ask=ask, mid=alpaca_chain.mid(bid, ask), quote_at=q.get("timestamp"))


def closing_quotes(session: date) -> list[dict]:
    """``session``'s contracts (``expiry``, ``strike``, ``right``) with their ``bid`` and ``ask`` a minute before the
    options close, from the contract Parquet; no rows when that session has no file. A session typed without that
    quote gives the day's last bid and ask instead, for all its contracts."""
    part = tables.partition_path(SOURCE, CHAIN_TABLE, session)
    if not part.exists():
        return []
    con = base.scratch_con()
    try:
        rows = con.execute('SELECT expiry, strike, "right", bid, ask, eod_bid, eod_ask '
                           f"FROM read_parquet({base.sql_path(part)}) ORDER BY expiry, strike, \"right\"").fetchall()
    finally:
        con.close()
    at = 3 if any(row[3] is not None for row in rows) else 5
    return [dict(zip(("expiry", "strike", "right", "bid", "ask"), (*row[:3], *row[at:at + 2]))) for row in rows]


def vix_closes(start: date) -> dict[str, float]:
    """``{YYYY-MM-DD: close}`` of the stored Cboe VIX from ``start`` on."""
    from ... import read
    return {str(r["obs_date"]): x for r in read.market_series(["VIX"], start=start)
            if r.get("source") == "cboe" and (x := spx._pos(r.get("close")))}


def spot_of(day: date, close: float | None) -> tuple[float, str] | None:
    """The session's VIX level: the stored Cboe close, else the median ``underlying_price`` of ThetaData's greeks."""
    if close:
        return close, "store market_series:VIX"
    under = sorted(x for cls in CLASSES for r in spx._csv(answer_path(day, cls, "greeks"))
                   if (x := spx._pos(r.get("underlying_price"))))
    return (under[len(under) // 2], "thetadata underlying_price") if under else None


class ThetaDataVIXChain:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED                    # the contracts stay Parquet only; the per-strike rows are served (options 8)
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    def _state(self, ctx: base.RunContext) -> dict:
        return ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0})

    def _session(self, ctx: base.RunContext, day: date, close: float | None, history: bool) -> bool:
        """Ask ``day``'s missing answers and mark it done; ``False`` leaves it open (see the module doc)."""
        state, no_data = self._state(ctx), []
        for cls in CLASSES:
            for stem, path, params in ENDPOINTS:
                if (history and stem not in spx.HISTORY_STEMS) or answer_path(day, cls, stem).exists():
                    continue
                r = thetadata.get(ctx, path, _params(stem, params, cls, day))
                state["calls"] += 1
                if r.status_code == thetadata.NO_DATA or not thetadata.rows(r):
                    no_data.append(f"{cls}_{stem}")
                    continue
                base.write_raw(answer_path(day, cls, stem), r.content)
                state["written"] = True
        if not history and no_data:
            state["stopped"] = f"open, no data yet: {', '.join(no_data)}"
            return False
        if not any(answer_path(day, cls, "eod").exists() for cls in CLASSES):
            ctx.notes.append(f"{day}: no eod for either class; left open")
            return False
        if not spot_path(day).exists():
            got = spot_of(day, close)
            if got is None:
                ctx.notes.append(f"{day}: no VIX close stored and no underlying_price; left open")
                return False
            base.write_raw(spot_path(day), f"close,from\n{got[0]},{got[1]}\n".encode())
        base.write_raw_json(done_path(day), {"session_date": day.isoformat(), "done_at": time.time(),
                                             "run_id": ctx.run_id, "history": history, "no_data": no_data})
        return True

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        if done_path(as_of).exists():
            return [done_path(as_of)]
        if not spx.evening_open(as_of):
            self._state(ctx)["stopped"] = f"before {spx.READ_FROM:%H:%M} New York on {as_of}: nothing asked"
            ctx.next_check_due = as_of.isoformat()
            return []
        if not self._session(ctx, as_of, vix_closes(as_of).get(as_of.isoformat()), history=False):
            ctx.next_check_due = as_of.isoformat()
            return []
        return [done_path(as_of)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Every trading day from ``HISTORY_FROM`` to ``end`` with no strike partition: asked what is missing, done,
        typed; one that is done with no partition (a run stopped in between) is typed again. It stops the session
        before the latest complete one: that session is the evening's (``fetch``), where an answer not there yet
        stays open instead of being kept as no data."""
        state = self._state(ctx)
        first = max(start or HISTORY_FROM, HISTORY_FROM)
        last = min(end, calendar.previous_trading_day(calendar.latest_complete_session() - timedelta(days=1)))
        closes = vix_closes(first)
        day, typed = first, 0
        while day <= last:
            if calendar.is_trading_day(day) and not tables.partition_path(SOURCE, STRIKE_TABLE, day).exists():
                ctx.check_pause()
                if done_path(day).exists() or self._session(ctx, day, closes.get(day.isoformat()), history=True):
                    self.to_parquet_all(ctx, [done_path(day)])
                    typed += 1
            day += timedelta(days=1)
        ctx.notes.append(f"history {first}..{last}: {typed} session(s) typed, {state['calls']} call(s)")

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            if not done_path(session).exists():
                continue
            spot_rows = spx._csv(spot_path(session))
            spot = spx._pos(spot_rows[0].get("close")) if spot_rows else None
            if spot is None:
                raise base.SourceError(f"{NAME} {session}: no spot file with a close; no chain without a spot")
            answers = {cls: {stem: spx._csv(answer_path(session, cls, stem)) for stem in spx.HISTORY_STEMS}
                       for cls in CLASSES}
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(), "run_id": ctx.run_id,
                    "observed": True}
            rows = spx.contract_rows(session, spot, answers, prov, classes=CLASSES)
            _add_quotes(session, rows)
            out += tables.upsert(SOURCE, THETADATA_VIX_CHAIN, rows)
            out += tables.upsert(SOURCE, VIX_CHAIN_EXPIRY_STRIKE,
                                 ibkr_spx_chain.strike_rows(session, rows, spot,
                                                            {**prov, "oi_date": spx.oi_date_of(session)}))
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return tables.build_tables(con, OWNED, ctx)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        done = done_path(as_of).exists()
        note = [f"{as_of}: {'done' if done else 'not done'}"] + ([f"stopped: {state['stopped']}"]
                                                              if state.get("stopped") else [])
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": None, "added": state.get("calls", 0), "removed": 0,
                "coverage": 1.0 if done else None,
                "next_check_due": base.next_due(as_of) if done else as_of.isoformat(), "note": "; ".join(note)}


DATASET = ThetaDataVIXChain()
