"""``thetadata/iv_history``: the 30-day implied volatility from ``FIRST`` up to ``thetadata/option_chain``'s first session,
from ThetaData's own end-of-day history, so IV rank reads ThetaData alone (#2019; avo 13 Dec 2026 00:33 Amsterdam:
"Direk thetadata yi cek, ibkr ile karsilastirma").

**The names**: every root any ``thetadata/option_chain`` session served (its plans' ``quote_roots``: the Option watch +
earnings names). A root served later is fetched on the next pass.

**The answers**, per root and calendar month from ``FIRST`` to ``LAST``: ``option/history/eod`` over the month with
``expiration=*`` in one call (the day's bar and the closing bid and ask of every contract), and
``stock/history/eod`` over the same month (the close: the spot). Measured 13 Dec 2026: AAPL's November eod in 11.6 s,
a stock month in 0.1 s; ``greeks/eod`` refuses a range with ``expiration=*`` and takes 12-47 s an expiration, so it is
not used. Raw ``raw/thetadata/iv_history/<ROOT>/<YYYY-MM>_{eod,stock}.csv.gz`` (empty for a 472; no ``stock`` before
``STOCK_FROM``, whose spot is our price store's close); a month is held
when its answers exist, so a pass stopped by ``RUN_BUDGET_S`` goes on where it stopped.

**The rows**: per root and session, our IV (``alpaca_chain.ours``, Black-76 on the closing mid at the 16:00 close)
of the strikes nearest the close, in the expiries 2 to ``REACH`` days out, then the 30-day IV by the evening chain's
own rule (``thetadata_option_chain.iv30``). ``iv_daily`` rows of source ``thetadata``, the evening chain's: one series.
The evening rows of the same session win (the newest ``fetched_at``); ``LAST`` is the day before the chain's first.
Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import csv
import io
import functools
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base, thetadata
from . import KIND, alpaca_chain, tables
from . import thetadata_option_chain as chain

NAME = "thetadata/iv_history"
SOURCE = tables.THETADATA_IV_SOURCE
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = chain.ROW_SOURCE                # one ThetaData series with the evening chain's rows
OWNED = ("iv_daily",)                        # option_daily is served as option_chain's: uw/option_list builds it
LAST = date(2026, 12, 10)                    # the day before thetadata/option_chain's first session (11 Dec 2026)
# avo, 17 Dec 2026 02:16 Amsterdam ("A"): as deep as the plan reaches, option EOD from 2016-01-01 (was 2025-11-01).
FIRST = date(2016, 1, 1)
#: Measured 17 Dec 2026: our ThetaData plan answers ``stock/history/eod`` from 2023-06-01 on (403 before). An earlier
#: month asks only the option eod; its spot is the close of our own price store (``read.ticker_bars``, nominal).
STOCK_FROM = date(2023, 6, 1)
#: ``option_daily`` rows (call and put volume, open interest, the close) end the day before UW's list rows begin (9 Nov
#: 2026), so a session is never served from two sources (``tables.OPTION_DAILY.owner``).
DAILY_TO = date(2026, 11, 8)
#: Open interest is the ``<YYYY-MM>_oi.csv.gz`` a root holds: ThetaData answers it one day per call, so this dataset
#: does not ask it; the pull of 11 Dec 2026 (181 roots, 2018-04 on) was copied in (avo 18 Dec 2026, "A").
REACH = 70                                   # the expiries that can be one side of a 30-day tenor
NEAREST = 2                                  # strikes on each side of the close whose IV is taken
WORKERS = thetadata.SLOTS
RUN_BUDGET_S = 45 * 60


def months() -> list[date]:
    out, m = [], FIRST.replace(day=1)
    while m <= LAST:
        out.append(m)
        m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def month_end(m: date) -> date:
    return min((m.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), LAST)


def answer_path(root: str, m: date, stem: str) -> Path:
    return base.raw_root() / "thetadata" / "iv_history" / root.replace("/", "_") / f"{m:%Y-%m}_{stem}.csv.gz"


def roots() -> list[str]:
    """Every root an evening chain session served."""
    folder = base.raw_root() / "thetadata" / "option_chain"
    out: set[str] = set()
    for p in sorted(folder.glob("*/plan.json.gz")) if folder.exists() else []:
        out |= set(base.read_raw_json(p).get("quote_roots") or ())
    return sorted(out)


def stems(m: date) -> tuple[str, ...]:
    return ("eod", "stock") if m >= STOCK_FROM else ("eod",)


def held(root: str) -> bool:
    return all(answer_path(root, m, s).exists() for m in months() for s in stems(m))


def missing(names: list[str]) -> list[tuple[str, date, str]]:
    return [(r, m, stem) for r in names for m in months() for stem in stems(m)
            if not answer_path(r, m, stem).exists()]


@functools.lru_cache(maxsize=None)
def store_closes(ticker: str) -> dict[str, float]:
    """``{YYYY-MM-DD: close}`` of ``ticker`` from ``FIRST`` to the day before ``STOCK_FROM`` in our price store,
    unadjusted, as the strikes of that day were; one read a root (``to_parquet_all`` clears it each run)."""
    from ... import read
    bars = read.ticker_bars([ticker], start=FIRST, end=min(STOCK_FROM - timedelta(days=1), LAST), basis="nominal")
    return {f"{d:%Y-%m-%d}": x for d, c in zip(bars["session_date"], bars["close"]) if (x := _num(c))}


def _rows(path: Path) -> list[dict[str, str]]:
    text = base.read_raw(path).decode("utf-8") if path.exists() else ""
    return list(csv.DictReader(io.StringIO(text))) if text.strip() else []


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def day_ivs(day: date, spot: float, contracts: list[dict]) -> float | None:
    """The 30-day IV of one root's session from its end-of-day contracts (``expiration``, ``strike``, ``right``,
    ``bid``, ``ask``): our IV of the ``NEAREST`` strikes on each side of ``spot`` in the expiries ``chain.iv30`` can
    pick, then ``chain.iv30``."""
    by: dict[date, dict[float, list[dict]]] = {}
    for c in contracts:
        exp, k = date.fromisoformat(c["expiration"]), _num(c.get("strike"))
        if k is not None and chain.IV_MIN_DTE <= (exp - day).days <= REACH:
            by.setdefault(exp, {}).setdefault(k, []).append(c)
    rows = []
    at = alpaca_chain.close_of(day, False)
    dte = {e: (e - day).days for e in by}
    # shortcut: only the expiries iv30 can pick (the last at or under 30 days, the first at or over, the nearest),
    # so a year of a few hundred roots stays minutes of Black-76; a bracket with no IV does not fall back further out
    pick = {max((e for e in by if dte[e] <= chain.IV_DAYS), key=dte.get, default=None),
            min((e for e in by if dte[e] >= chain.IV_DAYS), key=dte.get, default=None),
            min(by, key=lambda e: abs(dte[e] - chain.IV_DAYS), default=None)} - {None}
    for exp, strikes in ((e, by[e]) for e in pick):
        below = sorted((k for k in strikes if k <= spot), reverse=True)[:NEAREST]
        above = sorted(k for k in strikes if k > spot)[:NEAREST]
        for k in below + above:
            for c in strikes[k]:
                right = "C" if str(c.get("right", "")).upper().startswith("C") else "P"
                m = alpaca_chain.mid(_num(c.get("bid")), _num(c.get("ask")))
                got, _ = alpaca_chain.ours(spot, k, exp, right, m, at)
                rows.append({"expiry": exp, "strike": k, "right": right, "spot": spot, "iv": got and got["iv"]})
    return chain.iv30(day, rows)


def root_rows(root: str, ticker: str, m: date, prov: dict) -> list[dict]:
    """``iv_daily`` rows of one root's month; ``ticker`` is the root's name in the spine (``chain.far.spine_names``)."""
    closes = ({r["created"][:10]: c for r in _rows(answer_path(root, m, "stock")) if (c := _num(r.get("close")))}
              if m >= STOCK_FROM else store_closes(ticker))
    by_day: dict[str, list[dict]] = {}
    for r in _rows(answer_path(root, m, "eod")):
        by_day.setdefault(str(r.get("created") or "")[:10], []).append(r)
    out = []
    for d, contracts in sorted(by_day.items()):
        if d not in closes:
            continue
        day = date.fromisoformat(d)
        v = day_ivs(day, closes[d], contracts)
        if v is not None:
            out.append({"session_date": day, "ticker": ticker, "days": chain.IV_DAYS, "volatility": v,
                        "implied_move_perc": None, "percentile": None, **prov, "source_as_of": day})
    return out


def daily_rows(root: str, ticker: str, m: date, prov: dict) -> list[dict]:
    """``option_daily`` rows of one root's month up to ``DAILY_TO``: contracts, expiries, call and put volume from the
    eod, call and put open interest from the oi file where the root holds one (stamped D, the close before D, as the
    evening chain's), and the close. The exposure and premium fields stay NULL: no greeks or quotes here."""
    closes = ({r["created"][:10]: c for r in _rows(answer_path(root, m, "stock")) if (c := _num(r.get("close")))}
              if m >= STOCK_FROM else store_closes(ticker))
    def put(r) -> bool:
        return str(r.get("right", "")).upper().startswith("P")
    oi: dict[str, list[int]] = {}
    for r in _rows(answer_path(root, m, "oi")):
        x = _num(r.get("open_interest"))
        if x:
            oi.setdefault(str(r.get("timestamp") or "")[:10], [0, 0])[put(r)] += int(x)
    by_day: dict[str, list[dict]] = {}
    for r in _rows(answer_path(root, m, "eod")):
        by_day.setdefault(str(r.get("created") or "")[:10], []).append(r)
    out = []
    for d, contracts in sorted(by_day.items()):
        try:
            day = date.fromisoformat(d)
        except ValueError:                           # a row with no date is no session
            continue
        if day > DAILY_TO:
            continue
        vol = [0, 0]
        for c in contracts:
            vol[put(c)] += int(_num(c.get("volume")) or 0)
        call_oi, put_oi = oi.get(d, (None, None))
        out.append({"session_date": day, "ticker": ticker, "contracts": len(contracts),
                    "expiries": len({c["expiration"] for c in contracts}),
                    "call_volume": vol[0], "put_volume": vol[1], "call_open_interest": call_oi,
                    "put_open_interest": put_oi, "close": closes.get(d), **prov, "source_as_of": day})
    return out


def typed_path(root: str) -> Path:
    return base.raw_root() / "thetadata" / "iv_history" / "typed" / root.replace("/", "_")


def typed(root: str) -> bool:
    """Typed from ``FIRST`` on with its ``option_daily`` rows and every oi file it holds now: a root typed before
    any of them is typed again (an oi pull copied in later reaches its rows). It is a count: a file replaced under
    its own name does not type the root again."""
    p = typed_path(root)
    got = (base.read_raw_json(p) or {}) if p.exists() else {}
    return got.get("first") == FIRST.isoformat() and got.get("daily") is True and got.get("oi") == oi_files(root)


def oi_files(root: str) -> int:
    return len(list(answer_path(root, FIRST, "oi").parent.glob("*_oi.csv.gz")))


class ThetaDataIvHistory:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED
    starts_by_hand = True
    long_read = True

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "calls": 0, "roots": 0, "written": set()})
        names = roots()
        state["roots"] = len(names)
        jobs = missing(names)
        ticker_of = chain.far.spine_names(names)
        start, lock = ctx.clock(), threading.Lock()
        count = ctx.count
        ctx.count = lambda *a, **k: _locked(lock, count, *a, **k)
        ctx.http

        def one(job: tuple[str, date, str]) -> str | None:
            root, m, stem = job
            if ctx.clock() - start >= RUN_BUDGET_S:
                return "budget"
            span = {"start_date": f"{m:%Y%m%d}", "end_date": f"{month_end(m):%Y%m%d}"}
            path, params = (("option/history/eod", {"symbol": root, "expiration": "*", **span}) if stem == "eod"
                            else ("stock/history/eod", {"symbol": chain.far.stock_symbol(ticker_of[root]), **span}))
            try:
                got = thetadata.get(ctx, path, params)
            except base.SourceError as e:            # ProviderStop is no SourceError: it stops the pass
                return f"{stem} {root} {m:%Y-%m}: {e}"
            base.write_raw(answer_path(root, m, stem), b"" if got.status_code == thetadata.NO_DATA else got.content)
            with lock:
                state["calls"] += 1
                state["written"].add(root)
            return None

        try:
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                results = list(pool.map(one, jobs))
        finally:
            ctx.count = count
        failed = [e for e in results if e and e != "budget"]
        left = missing(names)
        if left:
            state["stopped"] = f"{len(left)} answers left for the next pass" + (
                f"; {len(failed)} failed (first: {failed[0]})" if failed else "")
            ctx.next_check_due = as_of.isoformat()
        done = {r for r in names if held(r)}
        return [answer_path(r, months()[-1], "eod") for r in sorted(done) if not typed(r)]

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        store_closes.cache_clear()                   # the store may hold new bars since the last run
        out: list[Path] = []
        rows: list[dict] = []
        daily: list[dict] = []
        done: dict[str, int] = {}
        ticker_of = chain.far.spine_names({raw.parent.name for raw in raws})
        for raw in raws:
            root = raw.parent.name
            done[root] = oi_files(root)              # before its rows: a file copied in meanwhile types it again
            prov = {"source": ROW_SOURCE, "fetched_at": 0.0, "run_id": ctx.run_id, "observed": True}
            for m in months():                       # fetched_at 0: the evening chain's own rows of a day win
                rows += root_rows(root, ticker_of[root], m, prov)
                daily += daily_rows(root, ticker_of[root], m, {**prov, "fetched_at": time.time()})   # a re-type's row wins
        if rows:
            out += tables.upsert(SOURCE, tables.IV_DAILY, rows)
        if daily:
            out += tables.upsert(SOURCE, tables.OPTION_DAILY, daily)
        for root, n_oi in done.items():
            base.write_raw_json(typed_path(root), {"typed_at": time.time(), "run_id": ctx.run_id,
                                                   "first": FIRST.isoformat(), "daily": True,
                                                   "oi": n_oi})
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.notes.append("no backfill: the fetch itself is the history before the evening chain")

    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}               # iv_daily and option_daily are built by uw/option_list from every source folder

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        names = roots()
        n_held = sum(held(r) for r in names)
        row = con.execute("SELECT count(*), count(DISTINCT ticker) FROM iv_daily WHERE source = ? AND session_date <= ?",
                          [ROW_SOURCE, LAST]).fetchone()
        note = [f"{n_held} of {len(names)} roots held {FIRST}..{LAST}; {row[0]} rows of {row[1]} names served"]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": int(row[0]), "added": state.get("calls", 0),
                "removed": 0, "coverage": round(n_held / len(names), 4) if names else None,
                "next_check_due": as_of.isoformat() if n_held < len(names) else base.next_due(as_of),
                "note": "; ".join(note)}


def _locked(lock: threading.Lock, fn, *a, **k):
    with lock:
        return fn(*a, **k)


DATASET = ThetaDataIvHistory()
