"""``ibkr/earnings_straddle``: the at-the-money straddle of each name reporting in the next two sessions, read from the
IBKR gateway while the market is open, and the expected move it implies (#1640 part 2; avo 1 Dec 2026 14:56
Amsterdam, "Tamam ibkr o zaman": Earnings Radar's expected move from IBKR instead of Unusual Whales).

**The names** of session D: every coming report (``earnings_event``, not yet confirmed) on the next ``REPORT_DAYS``
trading sessions after D, as the earnings set takes them (``names.REPORT_DAYS``). So a name is read on the two
sessions before its report.

**The read**, on D from an hour to ten minutes before the close (:func:`window`; the quotes are live; 15:00 to 15:50
New York, 21:00 to 21:50 Amsterdam, and 12:00 to 12:50 New York on a half day, #2867): per name, the stock's quote (``ibkr_tws.stock_quote``: the bid/ask mid, else the last trade,
else the close is the spot), then the call and the put at the strike nearest the spot in the first expiry that
holds the report's move (``straddle_contracts``), both quoted at once (``option_quotes`` with ``bid_ask``) and
cancelled. The contracts come from the IBKR contract list (``ibkr_far_contracts.contracts_file()``), so no chain
lookup is made. Read-only, its own client id.

**The expected move** = (call mid + put mid) / spot, a ratio like UW's ``expected_move_perc`` (0.05 = 5 %). A leg
without both a bid and an ask above zero has no mid, and the name has no move that session (``reason`` says why).

Raw: ``raw/ibkr/earnings_straddle/<D>/straddles.jsonl.gz``, one record per name, appended as each name is read, so a
run stopped by its budget, its window or the gateway goes on where it stopped; ``done.json.gz`` once every name is
read. Parquet: ``parquet/ibkr/earnings_straddle/er_straddle/date=<D>/``, one row per name and session, source
``ibkr``. **Not served yet** (``tables = ()``): the served table and Earnings Radar's read of it are #1640 part 3b,
a schema change in its own PR once real rows exist. The dataset ``starts_by_hand``; no timer starts it.
"""
from __future__ import annotations

import csv
import gzip
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from ....core import calendar, ibkr_login
from ....core.identity.sources import norm_ticker
from ....core.providers import ibkr_tws, spend
from .. import base
from . import KIND, names, tables, uw
from .ibkr_far_contracts import contracts_file

NAME = "ibkr/earnings_straddle"
SOURCE = NAME
ROW_SOURCE = "ibkr"
REPORT_DAYS = names.REPORT_DAYS
# Not 73 (iv_history), 74-76 (news), 81-87 (Test 8), 91 (the #1640 probe), 92 (the 6 Dec trial) or 93 (far contracts).
CLIENT_ID = 94
READ_FROM = timedelta(minutes=60)     # before the day's close: live quotes
READ_UNTIL = timedelta(minutes=10)
STOCK_WAIT_S, OPTION_WAIT_S = 3.0, 4.0
# ``report_time`` words that mean before the open: the report day's own expiry still holds the move.
BEFORE_OPEN = ("bmo", "pre", "before")

ER_STRADDLE = tables.Table(
    "er_straddle",
    [("session_date", "DATE"), ("ticker", "TEXT"), ("report_date", "DATE"), ("report_time", "TEXT"),
     ("spot", "DOUBLE"), ("spot_from", "TEXT"), ("expiry", "DATE"), ("strike", "DOUBLE"),
     ("call_bid", "DOUBLE"), ("call_ask", "DOUBLE"), ("put_bid", "DOUBLE"), ("put_ask", "DOUBLE"),
     ("straddle", "DOUBLE"), ("expected_move", "DOUBLE"), ("reason", "TEXT"), ("read_at", "TEXT")]
    + tables.PROVENANCE,
    ("session_date", "ticker"), (SOURCE,))


def session_root(session: date) -> Path:
    return base.raw_root() / "ibkr" / "earnings_straddle" / session.isoformat()


def records_path(session: date) -> Path:
    return session_root(session) / "straddles.jsonl.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def window(session: date) -> tuple[datetime, datetime]:
    close = calendar.day_close(session)
    return close - READ_FROM, close - READ_UNTIL


def window_open(session: date) -> bool:
    start, end = window(session)
    return calendar.is_trading_day(session) and start <= calendar.now_ny() < end


def reporters(session: date) -> list[dict]:
    """``[{ticker, report_date, report_time}]``: the coming reports of the next ``REPORT_DAYS`` sessions after
    ``session``, one per ticker (the earliest), by ticker."""
    from ... import read
    days, d = set(), session
    for _ in range(REPORT_DAYS):
        days.add(d := calendar.next_trading_day(d))
    out: dict[str, dict] = {}
    for r in read.earnings_events(start=min(days), end=max(days)):
        t = norm_ticker(r.get("ticker") or "")
        rd = r.get("report_date")
        if not t or r.get("confirmed") or rd not in days:
            continue
        if t not in out or rd < out[t]["report_date"]:
            out[t] = {"ticker": t, "report_date": rd, "report_time": r.get("report_time")}
    return [out[t] for t in sorted(out)]


def read_records(session: date) -> dict[str, dict]:
    """``{ticker: record}`` of ``session``'s raw file (empty without one)."""
    path = records_path(session)
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as f:
        return {r["ticker"]: r for r in map(json.loads, f) if r}


def contract_list(tickers: set[str]) -> dict[str, list[ibkr_tws.OptionContract]]:
    """The IBKR contract list's options of ``tickers``, by ticker."""
    out: dict[str, list[ibkr_tws.OptionContract]] = {}
    with open(contracts_file(), newline="") as f:
        for r in csv.DictReader(f):
            t = norm_ticker(r["symbol"])
            if t in tickers:
                out.setdefault(t, []).append(ibkr_tws.OptionContract(
                    int(r["conId"]), r["symbol"], r["expiry"], float(r["strike"]), r["right"],
                    r.get("tradingClass") or "", r.get("multiplier") or "100"))
    return out


def first_expiry(report_date: date, report_time, expiries) -> str | None:
    """The first expiry (``YYYYMMDD``) that holds the report's move: the report day itself when it reports before
    the open, else the first after it (an expiry on the report day closes before an after-close report moves)."""
    before = any(w in str(report_time or "").lower() for w in BEFORE_OPEN)
    cut = report_date.strftime("%Y%m%d")
    after = sorted(e for e in set(expiries) if (e >= cut if before else e > cut))
    return after[0] if after else None


def straddle_contracts(contracts, report_date: date, report_time, spot: float):
    """``(call, put)`` at the strike nearest ``spot`` (a strike with both sides) in :func:`first_expiry`, or None."""
    expiry = first_expiry(report_date, report_time, (c.expiry[:8] for c in contracts))
    if expiry is None:
        return None
    by: dict[float, dict[str, ibkr_tws.OptionContract]] = {}
    for c in contracts:
        if c.expiry[:8] == expiry:
            by.setdefault(c.strike, {})[c.right] = c
    both = [k for k, v in by.items() if "C" in v and "P" in v]
    if not both:
        return None
    k = min(both, key=lambda s: (abs(s - spot), s))
    return by[k]["C"], by[k]["P"]


def mid(bid, ask) -> float | None:
    return (bid + ask) / 2 if bid and ask and bid > 0 and ask > 0 and ask >= bid else None


def spot_of(q: dict) -> tuple[float | None, str | None]:
    """The stock's spot: the bid/ask mid, else the last trade, else the close."""
    m = mid(q.get("bid"), q.get("ask"))
    if m is not None:
        return m, "mid"
    for key in ("last", "close"):
        if q.get(key):
            return float(q[key]), key
    return None, None


def row_of(session: date, rec: dict, prov: dict) -> dict:
    """One ``er_straddle`` row from one raw record."""
    call, put = rec.get("call") or {}, rec.get("put") or {}
    cm, pm = mid(call.get("bid"), call.get("ask")), mid(put.get("bid"), put.get("ask"))
    spot, reason = rec.get("spot"), rec.get("reason")
    straddle = cm + pm if cm is not None and pm is not None else None
    if straddle is None and reason is None:
        reason = "no bid and ask on a leg"
    exp = rec.get("expiry")
    return {"session_date": session, "ticker": rec["ticker"], "report_date": date.fromisoformat(rec["report_date"]),
            "report_time": rec.get("report_time"), "spot": spot, "spot_from": rec.get("spot_from"),
            "expiry": datetime.strptime(exp, "%Y%m%d").date() if exp else None, "strike": rec.get("strike"),
            "call_bid": call.get("bid"), "call_ask": call.get("ask"), "put_bid": put.get("bid"),
            "put_ask": put.get("ask"), "straddle": straddle,
            "expected_move": straddle / spot if straddle is not None and spot else None,
            "reason": None if straddle is not None and spot else reason, "read_at": rec.get("at"), **prov}


class IBKREarningsStraddle:
    name = NAME
    kind = KIND
    providers = ("ibkr",)
    tables = ()                       # Parquet only until #1640 part 3b serves it
    starts_by_hand = True

    def default_as_of(self) -> date:
        today = calendar.now_ny().date()
        return today if calendar.is_trading_day(today) else calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "read": 0})
        if done_path(as_of).exists():
            pass
        elif window_open(as_of):
            self._read(ctx, as_of, state)
        else:
            start, end = window(as_of)
            state["stopped"] = f"outside the reading window ({start:%H:%M}-{end:%H:%M} New York): nothing read"
        return [records_path(as_of)] if records_path(as_of).exists() else []

    def _read(self, ctx: base.RunContext, session: date, state: dict) -> None:
        have = read_records(session)
        todo = [r for r in reporters(session) if r["ticker"] not in have]
        if not todo:
            base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time()})
            return
        listed = contract_list({r["ticker"] for r in todo})
        host, port = ibkr_login.target()
        start, req, refused = ctx.clock(), 1, 0
        records_path(session).parent.mkdir(parents=True, exist_ok=True)
        try:
            # ``ctx.count`` books the calls; the client's own per-contract count would book them twice (#2422).
            with ibkr_tws.TWSClient(host, port, client_id=CLIENT_ID) as client, spend.owned_by_caller():
                for i, r in enumerate(todo):
                    if ctx.clock() - start >= uw.RUN_BUDGET_S or calendar.now_ny() >= window(session)[1]:
                        state["stopped"] = f"{len(todo) - i} names left for the next run"
                        return
                    ctx.check_cap("ibkr")
                    rec = self._one(ctx, client, req, r, listed.get(r["ticker"], []))
                    req += 3
                    if rec is None:                     # the gateway's refusal, not the name's: stays due
                        refused += 1
                        continue
                    with gzip.open(records_path(session), "at") as f:
                        f.write(json.dumps(rec) + "\n")
                    state["read"] += 1
            if refused:
                state["stopped"] = f"{refused} names refused by the gateway stay due for the next run"
                return
            base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                     "run_id": ctx.run_id})
        except base.CapReached as e:
            state["stopped"] = str(e)
        except ibkr_tws.TWSError as e:
            if not state["read"]:
                raise base.SourceDown(f"IBKR gateway {host}:{port}: {e}") from e
            state["stopped"] = f"the gateway went away: {e}"

    def _one(self, ctx: base.RunContext, client: ibkr_tws.TWSClient, req: int, r: dict, contracts) -> dict | None:
        """One name's raw record; None when the gateway refused its stock quote for a reason not about the name."""
        rec = {"at": datetime.now(calendar.NY).isoformat(timespec="seconds"), "ticker": r["ticker"],
               "report_date": r["report_date"].isoformat(), "report_time": r.get("report_time"),
               "spot": None, "spot_from": None, "expiry": None, "strike": None, "call": None, "put": None,
               "reason": None}
        ctx.count("ibkr", calls=1)
        q = client.stock_quote(req, ibkr_tws.contract_for(r["ticker"]), STOCK_WAIT_S)
        rec["spot"], rec["spot_from"] = spot_of(q)
        if rec["spot"] is None:
            if q.get("error") is not None and q["error"] not in (200,):
                return None
            rec["reason"] = f"no stock quote (IBKR {q['error']})" if q.get("error") else "no stock quote"
            return rec
        pair = straddle_contracts(contracts, r["report_date"], r.get("report_time"), rec["spot"])
        if pair is None:
            rec["reason"] = "no expiry after the report with a call and a put in the contract list"
            return rec
        call, put = pair
        rec["expiry"], rec["strike"] = call.expiry[:8], call.strike
        ctx.count("ibkr", calls=2)
        got = client.option_quotes(req + 1, [call, put], OPTION_WAIT_S, bid_ask=True)
        rec["call"] = {"conId": call.con_id, **{k: got[call.con_id][k] for k in ("bid", "ask", "error")}}
        rec["put"] = {"conId": put.con_id, **{k: got[put.con_id][k] for k in ("bid", "ask", "error")}}
        return rec

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for path in raws:
            session = date.fromisoformat(path.parent.name)
            prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(), "run_id": ctx.run_id,
                    "observed": True}
            rows = [row_of(session, rec, prov) for rec in read_records(session).values()]
            if rows:
                out += tables.upsert(SOURCE, ER_STRADDLE, rows)
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.notes.append("no backfill: a straddle's quote is read only while its session is open")

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        recs = read_records(as_of)
        moves = sum(1 for r in recs.values() if row_of(as_of, r, {})["expected_move"] is not None)
        note = [f"{as_of}: {len(recs)} names read, {moves} with an expected move"
                + (" (done)" if done_path(as_of).exists() else "")]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        coverage = None
        try:
            want = len(reporters(as_of))
            coverage = round(len(recs) / want, 4) if want else None
        except Exception as e:  # noqa: BLE001 - the note says why, the run does not fail on its coverage
            note.append(f"no reporters: {e}")
        again = window_open(as_of) and not done_path(as_of).exists()
        return {"dataset": NAME, "result": "changed" if state.get("read") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": len(recs), "added": state.get("read", 0), "removed": 0,
                "coverage": coverage,
                "next_check_due": as_of.isoformat() if again else base.next_due(as_of), "note": "; ".join(note)}


DATASET = IBKREarningsStraddle()
