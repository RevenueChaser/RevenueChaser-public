"""``ibkr/iv_history``: the IBKR year of 30-day implied volatility per name, kept growing every session.

The names are the Option watch + earnings list (``names.watch_earnings_names``: SPX, the option watch list, and the names reporting in the next 28 days,
read at each run; #1640). A name without its raw file gets one request: daily ``OPTION_IMPLIED_VOLATILITY`` bars over
``1 Y``, regular hours (``core/providers/ibkr_tws.py``, the minimal TWS client: market data only, no positions
request). A name whose raw file is older than the latest complete session gets ``1 M`` (``CATCH_UP``) and its rows are
upserted, so the year grows daily and nothing older is dropped (#1415 G-3: before, a name was asked once and never
again, and the served table stopped on 13 Nov). A run with every name current opens no connection.

IBKR's 60 historical requests in any 10 minutes binds only bars of 30 s or less, so not these 1-day bars; the gateway's
other rules (no identical request within 15 s, at most 6 for one contract, exchange and tick type within 2 s, 50
open at once) are kept by one request at a time, one per name. ``PER_MINUTE`` (``base.Pacer``) is politeness, not a
provider limit: about 1.5 hours for 500 names, so a run stops starting requests after ``uw.RUN_BUDGET_S`` and the
next one goes on.
The gateway on homesrv is logged in by a person (``core/ibkr_login.py`` shows whether it is up): a run with names
to ask and no gateway is a ``skipped`` check (``base.SourceDown``) that stays due, so the next pass retries it without
failing the hourly pass; the freshness check still says when the served days fall behind.

Raw: ``raw/ibkr/iv_history/<TICKER>.json.gz`` (the bars as the gateway sent them, with the contract and the request),
the name's resume marker. An answer of "no data" or "no such contract" (``NO_DATA_CODES``) is kept as a raw file
without bars and a ``no_history`` issue, so the name is not asked every day (nor caught up). Parquet:
``parquet/ibkr/iv_history/iv_daily/ticker=<TICKER>/part-0.parquet``. The rows go to ``iv_daily`` (built by
``uw/option_list``) as source ``ibkr``, ``days`` 30, ``observed`` false: a backfilled history, never the daily
observation. A bar dated after the latest complete session (an unfinished day) is left out.
"""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar, ibkr_login
from ....core.providers import ibkr_tws, spend
from ... import serving
from .. import base
from . import KIND, names, tables, uw

NAME = "ibkr/iv_history"
SOURCE = tables.IBKR_SOURCE
PER_MINUTE = 6                       # politeness, not a provider limit (see the docstring)
IV_DAYS = 30                         # IBKR's option implied volatility is a 30-day measure
DURATION, BAR_SIZE, WHAT = "1 Y", "1 day", "OPTION_IMPLIED_VOLATILITY"
CATCH_UP = "1 M"                     # a known name's request: covers a month of missed sessions, rows are upserted
# "Historical market data service: query returned no data" and "no security definition": nothing to retry for.
NO_DATA_CODES = (162, 200)
# The need whose ``max_lag`` this dataset's check measures its newest day against (#1335 draft G-3). The catalog
# is freshness's single owner, so the check and the boards cannot disagree about what "behind" means.
IV_NEED = "options.iv"
# The value the ``source`` column of an ``iv_daily`` row carries for this dataset's rows. It is **not**
# :data:`SOURCE`, which names the Parquet folder (``parquet/ibkr/iv_history/``): the rows ``to_parquet`` writes
# carry the short provider name, and the table holds UW's rows beside them.
ROW_SOURCE = "ibkr"
# Raised when the newest served IBKR day is further behind than that lag, or when there is none at all. After
# Unusual Whales ends on 6 Dec 2026 this is the only implied-volatility source, so a silent stop costs the LEAPS,
# SPX Gamma and Earnings Radar boards their IV.
STALE_ISSUE = "iv_history_stale"


def raw_path(ticker: str) -> Path:
    return base.raw_root() / "ibkr" / "iv_history" / f"{ticker}.json.gz"


def _behind(raw: Path, as_of: date) -> bool:
    """True when ``raw`` was fetched for a session before ``as_of`` and was not a "no data" answer."""
    doc = base.read_raw_json(raw)
    return "error" not in doc and date.fromisoformat(doc["as_of"]) < as_of


def partition(ticker: str) -> Path:
    return tables.ticker_partition_path(SOURCE, "iv_daily", ticker)


class IBKRIVHistory:
    name = NAME
    kind = KIND
    providers = ("ibkr",)
    # iv_daily is built by uw/option_list, from both sources' Parquet; this dataset only adds its folder.
    tables = ()
    starts_by_hand = True
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        wanted = names.watch_earnings_names(as_of, after_days=0)
        untyped = [raw_path(t) for t in wanted if raw_path(t).exists() and not partition(t).exists()]
        missing = [t for t in wanted if not raw_path(t).exists() or _behind(raw_path(t), as_of)]
        state = ctx.pending.setdefault(NAME, {"names": wanted, "stopped": None})
        if not missing:
            return untyped
        host, port = ibkr_login.target()
        pacer = base.Pacer(PER_MINUTE, clock=ctx.clock, sleep=ctx.sleep)
        start, out, failed = ctx.clock(), [], 0
        try:
            # ctx.count below books these requests; the client must not write the row too.
            with ibkr_tws.TWSClient(host, port) as client, spend.owned_by_caller():
                for req_id, ticker in enumerate(missing, start=1):
                    if ctx.clock() - start >= uw.RUN_BUDGET_S:
                        state["stopped"] = f"the run's {uw.RUN_BUDGET_S // 60} min budget"
                        break
                    ctx.check_cap("ibkr")
                    pacer.wait()
                    ctx.count("ibkr", calls=1)
                    contract = ibkr_tws.contract_for(ticker)
                    duration = CATCH_UP if raw_path(ticker).exists() else DURATION
                    doc = {"ticker": ticker, "as_of": as_of.isoformat(), "contract": contract.fields(),
                           "request": {"duration": duration, "bar_size": BAR_SIZE, "what": WHAT, "use_rth": True},
                           "fetched_at": time.time(), "run_id": ctx.run_id}
                    try:
                        bars = client.history(req_id, contract, duration=duration, bar_size=BAR_SIZE, what=WHAT)
                    except ibkr_tws.HistoryError as e:
                        if e.code not in NO_DATA_CODES:
                            ctx.count("ibkr", failures=1)
                            ctx.issue("fetch_failed", ticker, str(e)[:300])
                            failed += 1
                            continue
                        ctx.issue("no_history", ticker, str(e)[:300])
                        bars, doc["error"] = [], {"code": e.code, "text": e.text}
                    out.append(base.write_raw_json(raw_path(ticker), {
                        **doc, "bars": [{**b, "date": b["date"].isoformat()} for b in bars]}))
        except base.CapReached as e:
            state["stopped"] = str(e)
        except ibkr_tws.TWSError as e:
            if not out:
                # The gateway is down (nightly restart, lapsed login): a skip that stays due, not a red pass.
                raise base.SourceDown(f"IBKR gateway {host}:{port}: {e}") from e
            state["stopped"] = f"the gateway went away: {e}"
        # Stopped with names not read in this session: the next hourly pass goes on, also with no check() (#2033).
        # A run that read nothing but refusals (10197, 354) does not: it would spend the budget again every hour.
        state["resume"] = bool(state["stopped"] and len(out) < len(missing) and (out or not failed))
        if state["resume"]:
            ctx.next_check_due = as_of.isoformat()
        return untyped + out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        ticker = doc["ticker"]
        as_of = date.fromisoformat(doc["as_of"])
        last = calendar.latest_complete_session()
        rows = []
        for bar in doc.get("bars") or []:
            day = tables.to_day(bar.get("date"))
            if day is None or day > min(as_of, last):
                continue
            rows.append({"session_date": day, "ticker": ticker, "days": IV_DAYS, "volatility": tables.to_float(
                bar.get("close")), "implied_move_perc": None, "percentile": None, "source": ROW_SOURCE,
                "source_as_of": as_of, "fetched_at": doc["fetched_at"], "run_id": doc["run_id"], "observed": False})
        t = tables.TABLES["iv_daily"]
        # A name without bars still gets its (empty) partition: the marker that its raw file is typed.
        return [base.upsert_partition(rows, t.schema, list(t.key), partition(ticker))]

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The same as the daily run: each name of the Option watch + earnings list's year, or its catch-up month."""
        ctx.as_of = end
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def dirty(self, ctx: base.RunContext):
        """Its names' year partitions that changed; ``iv_daily`` (``uw/option_list``'s) reloads whole on one."""
        from .. import dirty
        return dirty.keyed(ctx, self, "ticker")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        wanted = state.get("names") or names.watch_earnings_names(as_of, after_days=0)
        have = [t for t in wanted if partition(t).exists()]
        rows = int(con.execute("SELECT count(*) FROM iv_daily WHERE source = ?", [ROW_SOURCE]).fetchone()[0])
        live = 0
        if serving.live_path(KIND).exists():
            with serving.open_read(KIND) as old:
                if "iv_daily" in {r[0] for r in old.execute("SELECT table_name FROM duckdb_tables()").fetchall()}:
                    live = int(old.execute("SELECT count(*) FROM iv_daily WHERE source = ?",
                                                           [ROW_SOURCE]).fetchone()[0])
        added, removed = max(rows - live, 0), max(live - rows, 0)
        note = [f"{len(have)}/{len(wanted)} watch+earnings names have their IBKR year"]
        note.append(self._freshness(ctx, con, as_of))
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
                "coverage": round(len(have) / len(wanted), 4) if wanted else None,
                "next_check_due": as_of.isoformat() if state.get("resume") else base.next_due(as_of),
                "note": "; ".join(note)}


    @staticmethod
    def _freshness(ctx: base.RunContext, con: duckdb.DuckDBPyConnection, as_of: date) -> str:
        """The age of the newest served IBKR day, for the note, and :data:`STALE_ISSUE` when it is over the lag.

        #1335 draft G-3: the append stopped on 13 Nov 2026, no call was made after the 16th, and this check stayed
        green all the way to the 21st -- because it counted **names with a year**, and every one of those names
        still had its (five-session-old) year. Coverage of names and freshness of days are two questions; the
        check answered only the first.

        The lag and its unit come from the needs catalog's ``options.iv``, which is freshness's single owner
        (``rcdata/needs/__init__.py``, avo 29 Oct 2026), so this check cannot drift from what the boards show.
        Imported inside the function: the needs package reads the serving layer, and a build module is imported
        while that layer is still being set up.
        """
        from ...needs import catalog as needs_catalog, serve as needs_serve
        spec = needs_catalog.NEEDS[IV_NEED]
        newest = con.execute("SELECT max(session_date) FROM iv_daily WHERE source = ?",
                             [ROW_SOURCE]).fetchone()[0]
        if newest is None:
            ctx.issue(STALE_ISSUE, None, "no IBKR row in iv_daily at all, so no implied volatility is served")
            return "no IBKR day served"
        lag = needs_serve.lag_in(spec.max_lag_unit, newest, as_of)
        said = f"newest IBKR day {newest}, {lag} {spec.max_lag_unit} behind {as_of} (max {spec.max_lag})"
        if lag > spec.max_lag:
            ctx.issue(STALE_ISSUE, None, said + ": the daily append is not running")
        return said


DATASET = IBKRIVHistory()
