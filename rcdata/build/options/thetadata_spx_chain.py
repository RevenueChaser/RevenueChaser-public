"""``thetadata/spx_chain``: every evening, the whole SPX and SPXW option chain from ThetaData, with the 16:15 New York
quote, the open interest with its date, our IV, delta and gamma, and the per-expiry, per-strike exposure the SPX Gamma
board reads (ThetaData plan v3.2 step 1, claude-coordinator
``repos/revenuechaser/store_options/plans/2026-12-09_2117_claude-a_thetadata-adaptation-plan.md``; F36).

**Measured before it was built** (measurement 1, 9 Dec 2026, M50): ``at_time/quote`` takes ``expiration=*`` (SPXW
20,372 contracts in one call, 5.6 s; 95.6 % with a bid and an ask at 16:15); ``greeks/eod`` sends ``gamma``,
``implied_vol`` and ``underlying_price`` (the 17:15 report; its underlying is the index's 16:04 last); the intraday
index (``index/at_time/price``) answers 403 on the FREE index tier, so **the spot is the index's end-of-day close**
(``index/history/eod``, the 17:15 report); the EOD row's bid and ask are the last quote of the day (about 17:00), not
the 16:15 one. ``right`` comes as ``CALL`` / ``PUT`` and is mapped by the client.

**The evening of session D**, from ``READ_FROM`` (17:20 New York, after the 17:15 report) on, any hourly pass, until
the session is done. Per class (``SPX``, ``SPXW``) four calls, every expiration at once: ``at_time/quote`` at 16:15,
``open_interest`` (stamped D 06:30: **the close of the session before D**, M47, so ``oi_date`` is that session),
``eod`` (the day's volume, close and last quote) and ``greeks/eod`` (ThetaData's greeks, kept for comparison and as the
fallback); and the SPX index's ``eod`` for the spot. Every answer is a raw file; ``done.json.gz`` is written only when
**every** answer is a 200 with rows (step 0's done rule: a 472 on a required root leaves the session open for the next
pass, SPX with SPXW missing is not a session).

**The rows of D** (Parquet ``thetadata_spx_chain``, one per contract; ``spx_chain_expiry_strike`` through
``ibkr_spx_chain.strike_rows``, the IBKR evening's own aggregation, imported):

- IV, delta and gamma are **ours** (``alpaca_chain.ours``: Black-76 on the 16:15 mid, ``F = S e^{RT}``, ``R`` 0.04, no
  dividend, expiry 16:00 New York), gamma unsigned (``strike_rows`` gives puts their sign). Where a contract has no
  mid, ThetaData's ``implied_vol``, ``delta`` and ``gamma`` are used (``greek_source`` says which), none of them with a
  volatility above ``IV_MAX``.
- A contract that expires on D has expired at the 16:15 quote (SPXW at 16:00; a monthly SPX settled at the open): it
  is stored with its open interest and volume and **NULL greeks**. The board reading this chain is the next
  morning's, whose front expiry is the next one.
- ``oi_date`` rides on every row (options 7).

The owner of ``spx_chain_expiry_strike`` is this dataset (``tables.SPX_CHAIN_EXPIRY_STRIKE.owner``): a session it
holds serves from it alone; a session typed only when done, so no half session ever wins.

Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import csv
import io
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base, thetadata
from . import KIND, alpaca_chain, ibkr_spx_chain, tables

NAME = "thetadata/spx_chain"
SOURCE = NAME
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = "thetadata"
CLASSES = ("SPX", "SPXW")
CHAIN_TABLE = "thetadata_spx_chain"
STRIKE_TABLE = "spx_chain_expiry_strike"
READ_FROM = dtime(17, 20)       # New York on D: after the 17:15 report (index close, greeks/eod)
QUOTE_AT = dtime(16, 15)        # the board's rule: the 16:15 quote
IV_MAX = 5.0                    # 500 %, the upper bound of our own solver (``opd_math.implied_vol_black76``)
#: ``(file stem, path, params)`` per class; ``{c}`` is the class and ``{d}`` the session as YYYYMMDD.
ENDPOINTS = (
    ("quote", "option/at_time/quote", {"symbol": "{c}", "expiration": "*", "start_date": "{d}", "end_date": "{d}",
                                       "time_of_day": f"{QUOTE_AT:%H:%M:%S}.000"}),
    ("oi", "option/history/open_interest", {"symbol": "{c}", "expiration": "*", "date": "{d}"}),
    ("eod", "option/history/eod", {"symbol": "{c}", "expiration": "*", "start_date": "{d}", "end_date": "{d}"}),
    ("greeks", "option/history/greeks/eod", {"symbol": "{c}", "expiration": "*", "start_date": "{d}",
                                             "end_date": "{d}"}),
)
SPOT = ("index/history/eod", {"symbol": "SPX", "start_date": "{d}", "end_date": "{d}"})
#: The history (``backfill``): ThetaData's option EOD reaches back to 2016 (measured 17 Dec 2026: 2016-01-04 answers
#: 200; greeks/eod answers none for 2016, so that year has OI and volume and no gamma). History asks no 16:15 quote
#: (the pull of 11 Dec 2026 took none), so its greeks are ThetaData's 17:15 ones (``greek_source`` 'thetadata'), not
#: ours on the mid: a method break at ``LIVE_FROM``. It ends the day before ``LIVE_FROM``, so a missed evening is
#: never typed without its quote: ``fetch`` with that date asks it whole.
HISTORY_FROM = date(2016, 1, 1)
LIVE_FROM = date(2026, 12, 9)    # the first evening this dataset fetched
HISTORY_STEMS = ("oi", "eod", "greeks")

THETADATA_SPX_CHAIN = tables.Table(
    CHAIN_TABLE,
    [("session_date", "DATE"), ("contract", "TEXT"), ("trading_class", "TEXT"), ("expiry", "DATE"),
     ("right", "TEXT"), ("strike", "DOUBLE"), ("spot", "DOUBLE"),
     ("bid", "DOUBLE"), ("ask", "DOUBLE"), ("mid", "DOUBLE"), ("quote_at", "TEXT"),
     ("eod_bid", "DOUBLE"), ("eod_ask", "DOUBLE"), ("close", "DOUBLE"), ("volume", "BIGINT"),
     ("open_interest", "BIGINT"), ("oi_date", "DATE"),
     ("iv", "DOUBLE"), ("delta", "DOUBLE"), ("gamma", "DOUBLE"), ("greek_source", "TEXT"), ("greek_why", "TEXT"),
     ("td_iv", "DOUBLE"), ("td_delta", "DOUBLE"), ("td_gamma", "DOUBLE"), ("td_underlying", "DOUBLE")]
    + tables.PROVENANCE,
    ("session_date", "contract"), (SOURCE,))
SPX_CHAIN_EXPIRY_STRIKE = tables.SPX_CHAIN_EXPIRY_STRIKE
OWNED = (STRIKE_TABLE,)


# ── where things are ──

def session_root(session: date) -> Path:
    return base.raw_root() / "thetadata" / "spx_chain" / session.isoformat()


def answer_path(session: date, cls: str, stem: str) -> Path:
    return session_root(session) / f"{cls}_{stem}.csv.gz"


def spot_path(session: date) -> Path:
    return session_root(session) / "spot.csv.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def oi_date_of(session: date) -> date:
    """The session whose close ThetaData's open interest of ``session`` is: the trading day before it (M47)."""
    return calendar.previous_trading_day(session - timedelta(days=1))


def evening_open(session: date, now: datetime | None = None) -> bool:
    now = now or calendar.now_ny()
    return calendar.is_trading_day(session) and now >= datetime.combine(session, READ_FROM, tzinfo=calendar.NY)


def _params(params: dict, cls: str, session: date) -> dict:
    d = session.strftime("%Y%m%d")
    return {k: v.format(c=cls, d=d) for k, v in params.items()}


def _csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    return [r for r in csv.DictReader(io.StringIO(base.read_raw(path).decode("utf-8"))) if any(r.values())]


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x


def _pos(v) -> float | None:
    x = _num(v)
    return x if x is not None and x > 0 else None


def td_greeks(r: dict) -> dict:
    """ThetaData's own ``{iv, delta, gamma}`` of a greeks row. No volatility above ``IV_MAX``: it sends 214748.365,
    21474.84 or 10738.x for a contract it cannot solve (#2993), so such a row has none of the three."""
    iv = _pos(r.get("implied_vol"))
    if iv is not None and iv > IV_MAX:
        return {"iv": None, "delta": None, "gamma": None}
    return {"iv": iv, "delta": _num(r.get("delta")), "gamma": _num(r.get("gamma"))}


# ── rows ──

def contract_rows(session: date, spot: float, answers: dict[str, dict[str, list[dict]]], prov: dict,
                  classes: tuple[str, ...] = CLASSES) -> list[dict]:
    """One row per contract of ``classes``, keyed on the quote and EOD files' contracts (the whole listed chain)."""
    oi_date = oi_date_of(session)
    quote_at = datetime.combine(session, QUOTE_AT, tzinfo=calendar.NY)
    rows = []
    for cls in classes:
        def by_key(stem: str) -> dict[tuple, dict]:
            return {(r["expiration"], r["strike"], thetadata.right(r["right"])): r
                    for r in answers[cls].get(stem, [])}
        quotes, ois, eods, greeks = (by_key(s) for s in ("quote", "oi", "eod", "greeks"))
        for key in sorted(quotes.keys() | eods.keys()):
            exp, strike_s, right = key
            q, o, e, g = quotes.get(key, {}), ois.get(key, {}), eods.get(key, {}), greeks.get(key, {})
            expiry, strike = date.fromisoformat(exp[:10]), float(strike_s)
            bid, ask = _pos(q.get("bid")), _pos(q.get("ask"))
            mid = alpaca_chain.mid(bid, ask)
            got, why = alpaca_chain.ours(spot, strike, expiry, right, mid, quote_at)
            src = "ours" if got else None
            td = td_greeks(g)
            if got is None and mid is None and expiry > session and td["iv"] is not None:
                got, src = td, "thetadata"
            oi = _num(o.get("open_interest"))
            vol = _num(e.get("volume"))
            rows.append({
                "session_date": session,
                "contract": ibkr_spx_chain.occ_symbol(cls, expiry.strftime("%Y%m%d"), right, strike),
                "trading_class": cls, "expiry": expiry, "right": right, "strike": strike, "spot": spot,
                "bid": bid, "ask": ask, "mid": mid, "quote_at": q.get("timestamp"),
                "eod_bid": _pos(e.get("bid")), "eod_ask": _pos(e.get("ask")), "close": _pos(e.get("close")),
                "volume": None if vol is None else int(vol),
                "open_interest": None if oi is None else int(oi), "oi_date": oi_date,
                "iv": got and got["iv"], "delta": got and got["delta"], "gamma": got and got["gamma"],
                "greek_source": src, "greek_why": None if got else why,
                "td_iv": td["iv"], "td_delta": td["delta"], "td_gamma": td["gamma"],
                "td_underlying": _pos(g.get("underlying_price")), **prov})
    return rows


# ── the dataset ──

class ThetaDataSPXChain:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED                    # the contracts stay Parquet only; the per-strike rows are served
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0})
        if done_path(as_of).exists():
            return [done_path(as_of)]
        if not evening_open(as_of):
            state["stopped"] = f"before {READ_FROM:%H:%M} New York on {as_of}: nothing asked"
            ctx.next_check_due = as_of.isoformat()   # still due tonight: the evening opens at READ_FROM
            return []
        session_root(as_of).mkdir(parents=True, exist_ok=True)
        open_ = []
        todo = [(cls, stem, path, params) for cls in CLASSES for stem, path, params in ENDPOINTS]
        for cls, stem, path, params in [(None, "spot", *SPOT)] + todo:
            target = spot_path(as_of) if cls is None else answer_path(as_of, cls, stem)
            if target.exists():
                continue
            r = thetadata.get(ctx, path, _params(params, cls or "SPX", as_of))
            state["calls"] += 1
            if r.status_code == thetadata.NO_DATA or not thetadata.rows(r):
                open_.append(f"{cls or 'SPX index'} {stem}")
                continue
            base.write_raw(target, r.content)
            state["written"] = True
        if open_:
            state["stopped"] = f"open, no data yet: {', '.join(open_)}"
            ctx.next_check_due = as_of.isoformat()
            return []
        base.write_raw_json(done_path(as_of), {"session_date": as_of.isoformat(), "done_at": time.time(),
                                               "run_id": ctx.run_id})
        return [done_path(as_of)]

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            if not done_path(session).exists():
                continue
            spot_rows = _csv(spot_path(session))
            spot = _pos(spot_rows[0].get("close")) if spot_rows else None
            if spot is None:
                raise base.SourceError(f"{NAME} {session}: the index answer has no close; no chain without a spot")
            answers = {cls: {stem: _csv(answer_path(session, cls, stem)) for stem, _, _ in ENDPOINTS}
                       for cls in CLASSES}
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(), "run_id": ctx.run_id,
                    "observed": True}
            rows = contract_rows(session, spot, answers, prov)
            out += tables.upsert(SOURCE, THETADATA_SPX_CHAIN, rows)
            strike_prov = {**prov, "oi_date": oi_date_of(session)}
            out += tables.upsert(SOURCE, SPX_CHAIN_EXPIRY_STRIKE,
                                 ibkr_spx_chain.strike_rows(session, rows, spot, strike_prov))
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The chain's history from ``HISTORY_FROM`` to the day before ``LIVE_FROM`` (avo 17 Dec 2026, "A": SPX and
        SPXW history into SPX Gamma). Each session with no done marker gets its missing ``oi``, ``eod`` and ``greeks``
        answers, no quote; a 472 there is kept as no data, because a past day does not change. The spot is our
        store's SPX close of the session, else ThetaData's ``underlying_price``. A session is typed as soon as it is
        done, and one that is done with no strike partition (a run stopped in between) is typed again."""
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0})
        first = max(start or HISTORY_FROM, HISTORY_FROM)
        last = min(end, LIVE_FROM - timedelta(days=1))
        closes = spx_closes(first)
        day, typed = first, 0
        while day <= last:
            if calendar.is_trading_day(day) and not tables.partition_path(SOURCE, STRIKE_TABLE, day).exists():
                ctx.check_pause()
                if done_path(day).exists() or self._history(ctx, day, closes.get(day.isoformat()), state):
                    self.to_parquet_all(ctx, [done_path(day)])
                    typed += 1
            day += timedelta(days=1)
        ctx.notes.append(f"history {first}..{last}: {typed} session(s) typed, {state['calls']} call(s)")

    def _history(self, ctx: base.RunContext, day: date, close: float | None, state: dict) -> bool:
        no_data = []
        for cls in CLASSES:
            for stem, path, params in ENDPOINTS:
                if stem not in HISTORY_STEMS or answer_path(day, cls, stem).exists():
                    continue
                r = thetadata.get(ctx, path, _params(params, cls, day))
                state["calls"] += 1
                if r.status_code == thetadata.NO_DATA or not thetadata.rows(r):
                    no_data.append(f"{cls}_{stem}")
                    continue
                base.write_raw(answer_path(day, cls, stem), r.content)
                state["written"] = True
        if not any(answer_path(day, cls, "eod").exists() for cls in CLASSES):
            ctx.notes.append(f"{day}: no eod for either class; left open")
            return False
        if not spot_path(day).exists():
            under = sorted(x for cls in CLASSES for r in _csv(answer_path(day, cls, "greeks"))
                           if (x := _pos(r.get("underlying_price"))))
            if close:
                spot, src = close, "store index:SPX"
            elif under:
                spot, src = under[len(under) // 2], "thetadata underlying_price"
            else:
                ctx.notes.append(f"{day}: no SPX close stored and no underlying_price; left open")
                return False
            base.write_raw(spot_path(day), f"close,from\n{spot},{src}\n".encode())
        base.write_raw_json(done_path(day), {"session_date": day.isoformat(), "done_at": time.time(),
                                             "run_id": ctx.run_id, "history": True, "quote": False,
                                             "no_data": no_data})
        return True

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # ibkr/spx_chain builds the shared table from both Parquet folders (as uw/far_contracts beside ibkr's)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        note = [evening_report(as_of)]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        done = done_path(as_of).exists()
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": None, "added": state.get("calls", 0), "removed": 0,
                "coverage": 1.0 if done else None,
                "next_check_due": base.next_due(as_of) if done else as_of.isoformat(), "note": "; ".join(note)}


def spx_closes(start: date) -> dict[str, float]:
    """``{YYYY-MM-DD: close}`` of the stored Cboe SPX level from ``start`` on, the spot of a past session."""
    from ... import read
    return {r["session_date"]: x for r in read.index_bars("SPX", start=start) if (x := _pos(r["close"]))}


def evening_report(session: date) -> str:
    """Contracts within +-10 % of the spot expiring after the session, and the shares with a 16:15 mid and with open
    interest: two of the DFSS bars of step 1 (90 %, 95 %); greek coverage is read from the Parquet."""
    if not done_path(session).exists():
        return f"{session}: not done"
    spot_rows = _csv(spot_path(session))
    spot = _pos(spot_rows[0].get("close")) if spot_rows else None
    if not spot:
        return f"{session}: no spot"
    near = quoted = oi = 0
    for cls in CLASSES:
        q = {(r["expiration"], r["strike"], r["right"]): r for r in _csv(answer_path(session, cls, "quote"))}
        o = {(r["expiration"], r["strike"], r["right"]) for r in _csv(answer_path(session, cls, "oi"))}
        for k, r in q.items():
            if not ibkr_spx_chain.in_window(float(r["strike"]), spot) or date.fromisoformat(k[0][:10]) <= session:
                continue
            near += 1
            quoted += alpaca_chain.mid(_pos(r.get("bid")), _pos(r.get("ask"))) is not None
            oi += k in o
    def share(k: int) -> str:
        return f"{100 * k / near:.1f} %" if near else "-"
    return (f"{session}: spot {spot:,.2f}, contracts within 10 % after the session {near:,}, quoted {share(quoted)}, "
            f"OI {share(oi)}")


DATASET = ThetaDataSPXChain()
