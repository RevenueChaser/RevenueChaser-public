"""``thetadata/option_trades``: every morning, the last session's every option trade of SPX and the served names with
the bid and ask at the trade, from the local ThetaData Terminal (ThetaData plan v3.2 step 4b, #2018).

**Names** (avo's D3a, "A"): SPX (roots SPX and SPXW), the option watch list, and the names with a report from the
session to 28 days after it; the first pass writes them down, and later passes of the session ask those. The 30 days
after a report belong to the evening chain only (avo's A1, 18 Dec 2026). The roots are those ``thetadata/option_chain``
planned for the session, so this dataset waits for that plan.

**Calls**: one ``option/history/trade_quote`` a root, every expiration at once, from midnight to 17:15 New York, the
time of the end-of-day report: the default window ends at 16:00 and leaves out trades the day's volume counts, and an
index option's evening session, from 20:15, counts for the next day (so SPX lacks the evening before: 1.2 % of SPXW's
volume on 23 Dec 2026). An answer refused as too large (570) is asked again in halves of the window. A 472 is a name
that did not trade only where the evening chain's end-of-day report shows no volume either; else, and always for SPX, it
is no answer yet. Asked from 06:00 New York the day after: for the current day the Terminal ignores ``exclusive`` and
gives a quote of the trade's own millisecond, which may be from after the trade (28 Dec 2026, the first five minutes of
KO, AMD, AAPL, SPY and SPXW: asked again the next morning, 3 to 12 % of the trades changed side), and just after
midnight it may answer 472 for the day before. A session is typed once every root answered; from the next session's
evening on, a few that fail once more are given up and named in a build issue, but only when the Terminal answers for
another root of that session. A name with a root given up gets no rows for the session, not a part of them.

**Raw** is the only copy of every trade asked: ``raw/thetadata/option_trades/<D>/<ROOT>.csv.gz``. Parquet, both served:

- ``option_print``: per name the last ``KEPT`` trades (set ``list`` or ``earnings``) and the ``KEPT`` largest by premium
  (set ``big``). ``upstream_condition_detail`` is ThetaData's condition number.
- ``option_flow_daily``: per name the day's volume, premium and trades, calls and puts apart: at the ask, at the bid,
  at the midpoint and without a side; packages (multi-leg, stock-tied) in a sum of their own, since the side of one
  leg says nothing; and the premium of trades under ``SMALL_SIZE`` contracts.

**Side**: the side of the midpoint the price is on, ``core.option_prints.print_side``'s rule. It is not Unusual Whales'
label: on three report days the two gave the same Earnings Radar lean in 125 of 164 reports (#2319).
**Cancelled**: a cancel record (conditions 40 to 44) names no trade, so it takes out the latest earlier trade of its
contract, price and size that no cancel has taken yet; one without such a trade takes out nothing. The end-of-day report's volume keeps such trades in, so a name with many cancels (SPX: 2.4 %
of the root's volume on 23 Dec 2026) stands under it. **Sweeps are not marked**: condition 95 alone does not give Unusual Whales' sweep volume (SD06).

Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.config import to_float
from ....core.option_prints import THETADATA_CANCEL_CODES, THETADATA_PACKAGE_CODES
from ... import ops
from .. import base, thetadata
from . import KIND, ibkr_spx_chain, names, tables
from . import thetadata_far_contracts as far
from . import thetadata_option_chain as chain
from . import thetadata_spx_chain as spx

NAME = "thetadata/option_trades"
SOURCE = tables.THETADATA_OPTION_TRADES_SOURCE
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = "thetadata"
OWNED = ("option_flow_daily",)          # option_print is built by uw/option_list, from every source's Parquet
PATH = "option/history/trade_quote"
INDEX_ROOTS = {"SPX": "SPX", "SPXW": "SPX"}
KEPT = 50                               # as UW's flow-recent kept
SMALL_SIZE = 10                         # contracts: the small-lot cut of Earnings Radar's R8 and R5
ASK_FROM = dtime(6, 0)                  # New York, the day after
DAY_END_MS = (17 * 60 + 15) * 60_000        # 17:15 New York; an index option's evening session counts for the next day
SPLIT_MIN_MS = 15 * 60 * 1000           # a window this short that is still too large fails
#: At most this many roots that never answered are given up (``given_up_from``); more keep the session open.
UNANSWERED_MAX = chain.GREEKS_NO_DATA_MAX
UNANSWERED = far.ISSUE
LOOK_BACK = 5                           # sessions
VOLUME_SHARE_MIN = 0.99


# ── where things are ──

def session_root(session: date) -> Path:
    return base.raw_root() / "thetadata" / "option_trades" / session.isoformat()


def plan_path(session: date) -> Path:
    return session_root(session) / "plan.json.gz"


def answer_path(session: date, root: str) -> Path:
    return session_root(session) / f"{root.replace('/', '_')}.csv.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def typed_path(session: date) -> Path:
    return session_root(session) / "typed.json.gz"


def may_ask(session: date) -> bool:
    return calendar.now_ny() >= datetime.combine(session + timedelta(days=1), ASK_FROM, tzinfo=calendar.NY)


def given_up_from(session: date) -> datetime:
    """The next session's evening: until then a missing root is only asked again."""
    return datetime.combine(calendar.next_trading_day(session), chain.READ_FROM, tzinfo=calendar.NY)


def traded(session: date, root: str) -> bool:
    """Whether an answer without trades cannot be right for ``root``: the evening chain's report has volume, or has no
    rows (not there yet, or given up by that chain)."""
    report = chain.answer_path(session, "greeks", root)
    return root in INDEX_ROOTS or not chain._has_rows(report) or any(chain._pos(r.get("volume")) for r in chain._csv(report))


def missing(session: date) -> list[str]:
    return [r for r in base.read_raw_json(plan_path(session))["roots"] if not answer_path(session, r).exists()]


# ── the calls ──

def _clock(ms: int) -> str:
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def ask(ctx: base.RunContext, root: str, session: date, start: int = 0, end: int = DAY_END_MS) -> bytes:
    """The CSV of ``root``'s trades between two times of the day (milliseconds); empty when there were none."""
    try:
        r = thetadata.get(ctx, PATH, {"symbol": root, "expiration": "*", "date": session.strftime("%Y%m%d"),
                                      "start_time": _clock(start), "end_time": _clock(end)})
    except thetadata.TooLarge:
        if end - start < SPLIT_MIN_MS:
            raise
        middle = (start + end) // 2
        first, second = ask(ctx, root, session, start, middle), ask(ctx, root, session, middle + 1, end)
        return first.rstrip() + b"\n" + second.partition(b"\n")[2] if first and second else first or second
    return b"" if r.status_code == thetadata.NO_DATA else r.content


def _has_trades(body: bytes) -> bool:
    lines = io.BytesIO(body)                       # shares the bytes: SPY's answer is 264 MB
    return bool(lines.readline()) and any(line.strip() for line in lines)


def same_day_quotes(body: bytes) -> bool:
    """Whether the Terminal still took the session for its current day: quotes of the trade's own millisecond, which may
    be from after it. None of 7.7 million trades of 23 Dec 2026 asked later had one, 20 to 47 % of those asked the same
    day; 1 % is the line."""
    trades = same = 0
    lines = io.BytesIO(body)
    lines.readline()                               # the header
    for line in lines:
        r = line.split(b",", 6)
        if len(r) == 7:
            trades, same = trades + 1, same + (r[4] == r[5])
    return same > trades / 100


def answers(ctx: base.RunContext, session: date) -> bool:
    """Whether the Terminal answers now for ``session``: its smallest stored answer with trades, asked once more."""
    stored = [r for r in base.read_raw_json(plan_path(session))["roots"] if chain._has_rows(answer_path(session, r))]
    if not stored:
        return False
    try:
        return _has_trades(ask(ctx, min(stored, key=lambda r: answer_path(session, r).stat().st_size), session))
    except base.SourceError:
        return False


# ── the rows ──

SIDES = ("ask", "bid", "mid", "no_side")


def _load(con: duckdb.DuckDBPyConnection, paths: list[Path]) -> None:
    """Table ``t``: one name's trades, typed, without the cancel records and the trades they cancel."""
    cancels, packages = (", ".join(map(str, sorted(map(int, codes))))
                         for codes in (THETADATA_CANCEL_CODES, THETADATA_PACKAGE_CODES))
    files = ", ".join(base.sql_path(p) for p in paths)
    # Decimals, so a price on the midpoint is on it (``core.option_prints._decimal``).
    con.execute(f"""CREATE OR REPLACE TEMP TABLE t AS
        WITH p AS (
            SELECT symbol AS root, CAST(expiration AS DATE) AS expiry, CAST(strike AS DOUBLE) AS strike,
                   upper(left("right", 1)) AS cp, CAST(trade_timestamp AS TIMESTAMP) AS ts,
                   CAST(sequence AS BIGINT) AS seq, CAST(condition AS INTEGER) AS condition, exchange,
                   CAST(size AS BIGINT) AS size, CAST(price AS DECIMAL(18, 4)) AS price,
                   CAST(bid AS DECIMAL(18, 4)) AS bid, CAST(ask AS DECIMAL(18, 4)) AS ask
            FROM read_csv([{files}], header = true, all_varchar = true) WHERE symbol IS NOT NULL),
        cancelled AS (SELECT DISTINCT root, expiry, strike, cp, size, price FROM p WHERE condition IN ({cancels})),
        -- A stack: a trade puts one on it, a cancel takes the newest off (one that finds it empty takes nothing).
        -- ``height`` is the stack after each record; a trade is gone when a later record finds it lower than the trade left it.
        summed AS (
            SELECT p.*, sum(CASE WHEN condition IN ({cancels}) THEN -1 ELSE 1 END) OVER up_to AS total
            FROM p SEMI JOIN cancelled USING (root, expiry, strike, cp, size, price)
            WINDOW up_to AS (PARTITION BY root, expiry, strike, cp, size, price ORDER BY ts, seq, condition
                             ROWS UNBOUNDED PRECEDING)),
        stacked AS (
            SELECT *, total - least(0, min(total) OVER (PARTITION BY root, expiry, strike, cp, size, price
                                                        ORDER BY ts, seq, condition ROWS UNBOUNDED PRECEDING)) AS height
            FROM summed),
        survivors AS (
            SELECT * EXCLUDE (total, height) FROM stacked
            QUALIFY condition NOT IN ({cancels}) AND coalesce(min(height) OVER (
                PARTITION BY root, expiry, strike, cp, size, price ORDER BY ts, seq, condition
                ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) >= height, true)),
        kept AS (
            SELECT p.* FROM p ANTI JOIN cancelled USING (root, expiry, strike, cp, size, price)
            WHERE condition NOT IN ({cancels})
            UNION ALL BY NAME SELECT * FROM survivors)
        SELECT *, condition IN ({packages}) AS package, CAST(price * size * 100 AS DOUBLE) AS premium,
               CASE WHEN bid >= 0 AND bid < ask AND price IS NOT NULL THEN
                    CASE WHEN 2 * price > bid + ask THEN 'ask' WHEN 2 * price < bid + ask THEN 'bid' ELSE 'mid' END
               END AS side
        FROM kept""")


def flow_row(con: duckdb.DuckDBPyConnection) -> dict:
    """``option_flow_daily``'s figures of table ``t``; the four sides and the packages add up to the volume."""
    parts = []
    for option_type, cp in (("call", "C"), ("put", "P")):
        def add(name: str, value: str, where: str = "true") -> None:
            parts.append(f"coalesce(sum({value}) FILTER (cp = '{cp}' AND {where}), 0) AS {option_type}_{name}")
        for unit, value in (("volume", "size"), ("premium", "premium")):
            add(unit, value)
            for side in SIDES:
                add(f"{side}_{unit}", value,
                    "NOT package AND " + ("side IS NULL" if side == "no_side" else f"side = '{side}'"))
            add(f"package_{unit}", value, "package")
        add("small_premium", "premium", f"size < {SMALL_SIZE}")
        add("trades", "1")
    cur = con.execute(f"SELECT {', '.join(parts)} FROM t")
    return dict(zip([c[0] for c in cur.description], cur.fetchone()))


def print_rows(con: duckdb.DuckDBPyConnection, recent_set: str) -> list[dict]:
    """``option_print``'s rows of table ``t``: the last ``KEPT`` trades and the ``KEPT`` largest by premium."""
    out = []
    for set_name, order in ((recent_set, "ts DESC, seq DESC"), (tables.SET_BIG, "premium DESC, ts DESC, seq DESC")):
        for (root, expiry, strike, cp, ts, seq, condition, exchange, size, price, bid, ask_, package, premium,
             side) in con.execute("SELECT root, expiry, strike, cp, ts, seq, condition, exchange, size, price, bid, ask, "
                                  f"package, premium, side FROM t ORDER BY {order} LIMIT {KEPT}").fetchall():
            symbol = ibkr_spx_chain.occ_symbol(root, expiry.strftime("%Y%m%d"), cp, strike)
            when = ts.replace(tzinfo=calendar.NY).astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            out.append({"set_name": set_name, "print_id": f"{symbol}-{ts:%H%M%S%f}-{seq}-{exchange}",
                        "executed_at": when, "option_symbol": symbol, "expiry": expiry, "strike": strike,
                        "option_type": "call" if cp == "C" else "put", "price": to_float(price), "premium": premium,
                        "nbbo_bid": to_float(bid), "nbbo_ask": to_float(ask_), "size": size, "exchange": exchange,
                        "upstream_condition_detail": str(condition), "canceled": False, "side": side,
                        "package": package})
    return out


def _write(table: tables.Table, session: date, rows: list[dict]) -> Path:
    """``session``'s partition with ``rows`` and nothing else: a session typed again keeps no print of the first time."""
    cols = ", ".join(f'"{c}"' for c in table.columns)
    con = base.scratch_con()
    try:
        base.rows_table(con, "new_rows", table.schema, rows)
        return base.write_parquet(con, f"SELECT {cols} FROM new_rows ORDER BY {', '.join(table.key)}",
                                  tables.partition_path(SOURCE, table.name, session))
    finally:
        con.close()


# ── the dataset ──

class ThetaDataOptionTrades:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED
    starts_by_hand = True
    long_read = True                  # minutes of calls a session: a pass stages it under its own fetch lock
    due_from_ny = timedelta(days=1, hours=ASK_FROM.hour)     # Settings' and Grafana's next run, as ``default_as_of`` below

    def default_as_of(self) -> date:
        """The newest session that may be asked now (:func:`may_ask`)."""
        day = (calendar.now_ny() - timedelta(hours=ASK_FROM.hour)).date()
        return calendar.previous_trading_day(day - timedelta(days=1))

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state, left, stop = self._state(ctx), [], None
        for session in sorted({as_of, *self._days("plan"), *self._passed_over(as_of)}, reverse=True):     # a stop on an old one costs no new one
            if done_path(session).exists():
                continue
            state["stopped"] = None
            try:
                self._session(ctx, session)
            except base.ProviderStop as e:
                stop, state["stopped"] = e, f"{session}: {e}"
            if state["stopped"]:
                left.append(state["stopped"])
            if stop:
                break
        state["stopped"] = "; ".join(left) or None
        if left:                              # the run's row shows the notes, a staged pass's too
            ctx.notes.append(f"stopped: {state['stopped']}")
        if not done_path(as_of).exists():
            ctx.next_check_due = as_of.isoformat()
        ready = [done_path(d) for d in self._days("done") if not typed_path(d).exists()]
        if stop and not ready:
            raise stop
        return ready                          # what is complete is typed, also when the provider stopped the pass

    def _days(self, stem: str) -> list[date]:
        return sorted(date.fromisoformat(p.parent.name) for p in session_root(date.min).parent.glob(f"*/{stem}.json.gz"))

    def _passed_over(self, as_of: date) -> list[date]:
        """The ``LOOK_BACK`` sessions before ``as_of`` never asked although the evening chain has their list: its list came
        late, or this dataset did not run that day. Only after this dataset's first session."""
        own, out, day = self._days("plan"), [], as_of
        for _ in range(LOOK_BACK):
            day = calendar.previous_trading_day(day - timedelta(days=1))
            if own and own[0] < day and not plan_path(day).exists() and chain.plan_path(day).exists():
                out.append(day)
        return out

    def _state(self, ctx: base.RunContext) -> dict:
        return ctx.pending.setdefault(NAME, {"stopped": None, "written": False, "calls": 0})

    def _plan(self, session: date) -> bool:
        if plan_path(session).exists():
            return True
        if not chain.plan_path(session).exists():
            return False
        from ... import read
        listed = set(names.list_names())
        reports = read.earnings_events(start=session, end=session + timedelta(days=names.IV_REPORT_WINDOW))
        wanted = (listed | {str(r["ticker"]).strip().upper() for r in reports if r.get("ticker")}) - set(
            INDEX_ROOTS.values())
        roots = base.read_raw_json(chain.plan_path(session))["quote_roots"]
        ticker_of = {**INDEX_ROOTS, **{r: t for r, t in far.spine_names(roots).items() if t in wanted}}
        base.write_raw_json(plan_path(session), {"session_date": session.isoformat(), "roots": ticker_of,
                                                 "list": sorted(listed & set(ticker_of.values()))})
        return True

    def _session(self, ctx: base.RunContext, session: date) -> None:
        """Ask ``session``'s missing roots; done when every one answered (or few never did, see :func:`given_up_from`)."""
        state = self._state(ctx)
        if not may_ask(session):
            state["stopped"] = f"{session}: nothing asked before {ASK_FROM:%H:%M} New York the day after"
            return
        if not self._plan(session):
            state["stopped"] = f"{session}: waits for {chain.NAME}'s list of the session"
            return
        lock, count = threading.Lock(), ctx.count
        ctx.count = lambda *a, **k: chain._locked(lock, count, *a, **k)     # the workers share the run context
        ctx.http                                                            # made once, before the workers

        def one(root: str) -> str | None:
            try:
                body = ask(ctx, root, session)
            except base.SourceError as e:          # ProviderStop is no SourceError: it stops the pass
                return str(e)
            if not _has_trades(body) and traded(session, root):
                return chain.NO_ANSWER
            if same_day_quotes(body):
                return "the quotes are the same day's, not from before the trade"
            base.write_raw(answer_path(session, root), body)
            with lock:
                state["calls"] += 1
                state["written"] = True
            return None

        jobs = missing(session)
        try:
            with ThreadPoolExecutor(max_workers=thetadata.SLOTS) as pool:
                errors = {r: e for r, e in zip(jobs, pool.map(one, jobs)) if e}
            if 0 < len(errors) <= UNANSWERED_MAX:
                errors = thetadata.ask_again(ctx, one, errors)
            keep_open = errors and (len(errors) > UNANSWERED_MAX or calendar.now_ny() < given_up_from(session)
                                    or not answers(ctx, session))
        finally:
            ctx.count = count
        if keep_open:
            root, why = next(iter(errors.items()))
            state["stopped"] = f"{session}: {len(errors)} roots left for the next pass (first: {root}: {why})"
            return
        base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                 "unanswered": sorted(errors.items()), "run_id": ctx.run_id})

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """The past sessions of a range that ``thetadata/option_chain`` holds a plan of, each asked and typed."""
        day = start or end
        while day <= end:
            if calendar.is_trading_day(day) and not typed_path(day).exists():
                ctx.check_pause()
                if not done_path(day).exists():
                    self._session(ctx, day)
                if done_path(day).exists():
                    self.to_parquet_all(ctx, [done_path(day)])
                else:
                    ctx.notes.append(self._state(ctx)["stopped"])
            day += timedelta(days=1)

    # ── type ──
    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        if base.raw_only():                   # nothing is written, so nothing may be marked as typed
            return out
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            if not done_path(session).exists():
                continue
            plan = base.read_raw_json(plan_path(session))
            files: dict[str, list[Path]] = {}
            lost = {plan["roots"][root] for root, _ in base.read_raw_json(done_path(session))["unanswered"]
                    if not answer_path(session, root).exists()}
            for root, ticker in plan["roots"].items():
                if ticker not in lost and chain._has_rows(answer_path(session, root)):
                    files.setdefault(ticker, []).append(answer_path(session, root))
            prov = {"session_date": session, "source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(),
                    "run_id": ctx.run_id, "observed": True}
            prints, flows = [], []
            con = base.scratch_con()
            try:
                for ticker, paths in sorted(files.items()):
                    _load(con, paths)
                    flows.append({"ticker": ticker, **flow_row(con), **prov})
                    recent = tables.SET_LIST if ticker in plan["list"] else tables.SET_EARNINGS
                    prints += [{"ticker": ticker, **r, **prov} for r in print_rows(con, recent)]
            finally:
                con.close()
            out += [_write(tables.OPTION_PRINT, session, prints), _write(tables.OPTION_FLOW_DAILY, session, flows)]
            base.write_raw_json(typed_path(session), {"typed_at": time.time(), "names": len(flows),
                                                      "prints": len(prints), "run_id": ctx.run_id})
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
        lost = [(UNANSWERED, f"{d} {root} trades", f"{d}: {root} gave no trades answer ({why}); the session ended without it")
                for d in self._days("done") for root, why in base.read_raw_json(done_path(d))["unanswered"]
                if not answer_path(d, root).exists()]
        ops.sync_issues(NAME, [UNANSWERED], lost, run_id=ctx.run_id)
        held = max((d for d in self._days("done") if d <= as_of), default=as_of)     # an open session is not held yet (#3316)
        note = [f"{as_of}: {'done' if done else 'not done'}", volume_check(as_of), *(detail for _, _, detail in lost)]
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": held.isoformat(), "rows": None, "added": state.get("calls", 0), "removed": 0,
                "coverage": 1.0 if done else None,
                "next_check_due": base.next_due(as_of) if done else as_of.isoformat(), "note": "; ".join(note)}


def volume_check(session: date) -> str:
    """The planned names whose trades add up to under ``VOLUME_SHARE_MIN`` of the end-of-day volume the evening chain
    typed, a name without any trade included; SPX's share apart (the evening before and the cancels keep it under)."""
    flow = tables.partition_path(SOURCE, "option_flow_daily", session)
    quote = tables.partition_path(chain.SOURCE, "option_quote", session)
    index = tables.partition_path(spx.SOURCE, spx.THETADATA_SPX_CHAIN.name, session)
    if not flow.exists() or not quote.exists():
        return "volume not compared"
    planned = sorted(set(base.read_raw_json(plan_path(session))["roots"].values()))
    ours = f"(SELECT ticker, call_volume + put_volume AS v FROM read_parquet({base.sql_path(flow)}))"
    con = base.scratch_con()
    try:
        both, short = con.execute(
            f"SELECT count(*), list(ticker ORDER BY ticker) FILTER (coalesce(f.v, 0) < {VOLUME_SHARE_MIN} * q.v) FROM "
            f"(SELECT ticker, sum(volume) AS v FROM read_parquet({base.sql_path(quote)}) GROUP BY 1) q "
            f"LEFT JOIN {ours} f USING (ticker) WHERE q.v > 0 AND ticker IN (SELECT unnest(?::TEXT[]))",
            [planned]).fetchone()
        share = con.execute(
            f"SELECT coalesce((SELECT sum(v) FROM {ours} WHERE ticker = 'SPX'), 0) / sum(volume) "
            f"FROM read_parquet({base.sql_path(index)})").fetchone()[0] if index.exists() else None
    finally:
        con.close()
    return (f"volume within {1 - VOLUME_SHARE_MIN:.0%} of the end-of-day report on {both - len(short or ())} of {both} names"
            + (f" (short: {', '.join(short[:10])})" if short else "")
            + (f", SPX {share:.1%} of it" if share is not None else ""))


DATASET = ThetaDataOptionTrades()
