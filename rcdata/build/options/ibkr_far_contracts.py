"""``ibkr/far_contracts``: an evening snapshot of every far-dated listed option from the IBKR gateway, and the
``option_far_contract`` rows it makes: what share of a session's volume became open interest (#746 step 6; avo
5 Dec 2026 15:02 Amsterdam, "Tamam, hepsi ibkr den olsun"). It replaces ``uw/far_contracts`` as the table's builder;
UW's stored sessions stay in the table (source ``uw``) but the LEAPS board counts only this source's sessions
toward its 20.

**The snapshot of session D**, on D's evening after the close (``SNAP_FROM`` to ``SNAP_UNTIL`` New York): for every
contract of the IBKR contract list (``contracts_file``, the CSV the contract build writes: conId, symbol, expiry,
right, strike, tradingClass, multiplier) with an expiry at least ``MIN_DTE`` days after D, ``reqMktData`` with generic
tick 101, ``BATCH`` contracts at a time, read for ``WAIT_S`` seconds and cancelled (``ibkr_tws.option_quotes``). Per
contract: the open interest (the figure at the start of D: IBKR moves it once a day, before the open) and D's volume
(0 on a weekend, and no option daily bars exist, so only the evening can read it; trial of 6 Dec 2026,
claude-coordinator ``repos/revenuechaser/store_options/logs/2026-12-06_1223_ibkr-far-trial.md``). Read-only, its own
client id. No universe filter: the list is whatever the contract build has grown to (avo's "A: Tum piyasa", 12 Nov).

It reads after ``ibkr/spx_chain`` on the same evening (the two share the gateway's market-data lines): while that
chain is being read (``ibkr_spx_chain.holds_gateway``, at most until its ``READ_UNTIL``, 18:00 New York) a pass
leaves the snapshot for the next one.

Raw: ``raw/ibkr/far_contracts/<D>/snapshot.jsonl.gz``, one record per contract, appended a batch at a time (gzip
members), so a run stopped by its budget or the gateway goes on where it stopped; ``done.json.gz`` once every
contract of the list is read. guess: ``SNAP_UNTIL`` is before IBKR resets the day's volume; not measured yet.

**The rows of session D** (#746's rule, unchanged; ``contract_rows``), one per contract with volume on D:
``open_interest`` is D's snapshot, ``oi_next`` the next session's, ``oi_change = oi_next - open_interest``,
``opened_share = oi_change / volume``, ``out_of_range`` when ``|oi_change| > volume``, and the roll flag of
``uw_far_contracts`` (same rule, same thresholds). ``oi_status``: ``matched`` once the next session's snapshot holds
the contract's open interest; ``missing`` when that snapshot is done without it; ``stale`` when the next session's
evening passed without reading it; ``pending`` before. Every row is stamped with D and source ``ibkr``. IBKR gives no
premium, side or multi-leg split, so those columns stay NULL.
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import time
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar, config, ibkr_login
from ....core.identity.sources import norm_ticker
from ....core.providers import ibkr_tws, spend
from .. import base
from . import KIND, ibkr_spx_chain, tables, uw
from .uw_far_contracts import _rolls

NAME = "ibkr/far_contracts"
SOURCE = tables.IBKR_FAR_CONTRACT_SOURCE
OWNED = ("option_far_contract",)
ROW_SOURCE = "ibkr"
MIN_DTE = 183                   # the LEAPS floor, counted from D (#746)
BATCH, WAIT_S = 90, 12.0        # the trial's: ~27,000 contracts an hour, no pacing error
# Not 73 (iv_history), 74-76 (news), 81-87 (Test 8), 91 (#1640 probe) or 92 (the 6 Dec trial).
CLIENT_ID = 93
SNAP_FROM = dtime(16, 15)       # New York, D's close plus a margin
SNAP_UNTIL = dtime(23, 45)      # New York, same evening
CONTRACTS_ENV = "RC_IBKR_CONTRACTS"
RETYPE_SESSIONS = 2             # the newest sessions typed again every run (a pending row can turn stale)
STATUSES = ("pending", "matched", "stale", "missing")
#: Refusals that are about one contract: the record is written (the contract was read, the gateway does not know it),
#: so the list can still end ``done``. Any other refusal with no value beside it (10197 while avo's live user is
#: logged in, 354 not subscribed, ...) is the gateway's, not the contract's: the record is not written and the
#: contract stays due for the next run (#1778 review note 1).
CONTRACT_ERRORS = frozenset({200})


def refused(quote: dict) -> bool:
    """A quote that is only a gateway-side refusal: an error that is not about the contract, and no value."""
    return (quote.get("error") is not None and quote["error"] not in CONTRACT_ERRORS
            and all(quote.get(k) is None for k in ("volume", "oi", "close")))


def contracts_file() -> Path:
    """The IBKR contract list: ``RC_IBKR_CONTRACTS``, else ``options_contracts/contracts_all.csv`` beside the market
    raw root (on homesrv ``/mnt/data/apps/revenuechaser/data/``)."""
    env = (os.getenv(CONTRACTS_ENV) or "").strip()
    return Path(env) if env else Path(config.MARKET_RAW_DIR).parent / "options_contracts" / "contracts_all.csv"


def session_root(session: date) -> Path:
    return base.dataset_dir("ibkr/far_contracts", "raw") / session.isoformat()


def snapshot_path(session: date) -> Path:
    return session_root(session) / "snapshot.jsonl.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def evening(session: date) -> tuple[datetime, datetime]:
    return (datetime.combine(session, SNAP_FROM, tzinfo=calendar.NY),
            datetime.combine(session, SNAP_UNTIL, tzinfo=calendar.NY))


def snapshot_open(session: date) -> bool:
    start, end = evening(session)
    return calendar.is_trading_day(session) and start <= calendar.now_ny() < end


def wanted(session: date) -> list[ibkr_tws.OptionContract]:
    """The contracts of the list with an expiry at least ``MIN_DTE`` days after ``session``."""
    cut = (session + timedelta(days=MIN_DTE)).strftime("%Y%m%d")
    with open(contracts_file(), newline="") as f:
        return [ibkr_tws.OptionContract(int(r["conId"]), r["symbol"], r["expiry"], float(r["strike"]), r["right"],
                                        r.get("tradingClass") or "", r.get("multiplier") or "100")
                for r in csv.DictReader(f) if r["expiry"] >= cut]


def read_snapshot(session: date) -> dict[int, dict]:
    """``{conId: record}`` of ``session``'s snapshot (empty without one)."""
    path = snapshot_path(session)
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as f:
        return {int(r["conId"]): r for r in map(json.loads, f) if r}


def occ_symbol(rec: dict) -> str:
    """The OCC symbol UW keyed the table by: the trading class (``SPXW``) or symbol, ``YYMMDD``, C/P, strike x 1000."""
    root = (rec.get("tradingClass") or rec["symbol"]).replace(" ", "").upper()
    return f"{root}{rec['expiry'][2:8]}{rec['right']}{int(round(float(rec['strike']) * 1000)):08d}"


def contract_rows(session: date, snap: dict[int, dict], nxt: dict[int, dict], nxt_done: bool, nxt_over: bool,
                  prov: dict) -> list[dict]:
    """``option_far_contract`` rows of ``session``: one per contract with volume (see the module doc). ``nxt`` is
    the next session's snapshot; ``nxt_done`` it read the whole list; ``nxt_over`` its evening has passed."""
    out = []
    for con_id, rec in sorted(snap.items()):
        volume = rec.get("volume")
        if not volume:
            continue
        expiry = datetime.strptime(rec["expiry"][:8], "%Y%m%d").date()
        oi = None if rec.get("oi") is None else int(rec["oi"])
        row = {c: None for c in tables.OPTION_FAR_CONTRACT.columns}
        row.update({"session_date": session, "option_symbol": occ_symbol(rec), "ticker": norm_ticker(rec["symbol"]),
                    "option_type": "call" if rec["right"] == "C" else "put", "expiry": expiry,
                    "strike": float(rec["strike"]), "days_to_expiry": (expiry - session).days,
                    "close": rec.get("close"), "volume": int(volume), "open_interest": oi, **prov})
        got = nxt.get(con_id)
        if oi is not None and got is not None and got.get("oi") is not None:
            row["oi_status"], row["oi_next"] = "matched", int(got["oi"])
            row["oi_fetched_at"] = prov["fetched_at"]
            row["oi_change"] = row["oi_next"] - oi
            row["opened_share"] = row["oi_change"] / row["volume"]
            row["out_of_range"] = abs(row["oi_change"]) > row["volume"]
        elif oi is not None and nxt_done:
            row["oi_status"] = "missing"
        elif oi is None or nxt_over:
            row["oi_status"] = "stale"
        else:
            row["oi_status"] = "pending"
        out.append(row)
    _rolls(out)
    return out


class IBKRFarContracts:
    name = NAME
    kind = KIND
    providers = ("ibkr",)
    tables = OWNED
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": set(), "read": 0})
        if done_path(as_of).exists():
            pass
        elif snapshot_open(as_of) and ibkr_spx_chain.holds_gateway(as_of):
            # The SPX chain reads first on the same gateway's market-data lines; it stops by its own READ_UNTIL,
            # so this evening's snapshot starts on the next pass after it (A5/M35)
            state["stopped"] = f"waits for {ibkr_spx_chain.NAME}, which reads first this evening"
        elif snapshot_open(as_of):
            self._snapshot(ctx, as_of, state)
        else:
            state["stopped"] = "outside the evening window: no snapshot"
        if snapshot_open(as_of) and not done_path(as_of).exists():
            # The evening is open and the list not done: the next hourly pass goes on, also when no check() runs (#1966)
            ctx.next_check_due = as_of.isoformat()
        return self._raws(state)

    def _snapshot(self, ctx: base.RunContext, session: date, state: dict) -> None:
        read = read_snapshot(session)       # once: in the condition it re-read the file per contract (#1966)
        todo = [c for c in wanted(session) if c.con_id not in read]
        if not todo:
            base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time()})
            state["written"].add(session)
            return
        host, port = ibkr_login.target()
        start, req = ctx.clock(), 1
        snapshot_path(session).parent.mkdir(parents=True, exist_ok=True)
        try:
            # ctx.count below books these requests; the client must not write the row too.
            with ibkr_tws.TWSClient(host, port, client_id=CLIENT_ID) as client, spend.owned_by_caller():
                for i in range(0, len(todo), BATCH):
                    if ctx.clock() - start >= uw.RUN_BUDGET_S or calendar.now_ny() >= evening(session)[1]:
                        state["stopped"] = f"{len(todo) - i} contracts left for the next run"
                        return
                    ctx.check_cap("ibkr")
                    part = todo[i:i + BATCH]
                    ctx.count("ibkr", calls=len(part))
                    quotes = client.option_quotes(req, part, WAIT_S)
                    req += len(part)
                    at = datetime.now(calendar.NY).isoformat(timespec="seconds")
                    kept = [c for c in part if not refused(quotes[c.con_id])]
                    if not kept:
                        # A whole batch refused by the gateway: nothing usable was read, so nothing is written and
                        # the run stops; the contracts stay due and the session cannot end ``done`` on refusals.
                        code = quotes[part[0].con_id]["error"]
                        if not state["read"]:
                            raise base.SourceDown(f"IBKR gateway {host}:{port} refused market data (IBKR {code})")
                        state["stopped"] = f"the gateway refused a whole batch (IBKR {code}): {len(todo) - i} left"
                        return
                    state["refused"] = state.get("refused", 0) + len(part) - len(kept)
                    with gzip.open(snapshot_path(session), "at") as f:
                        for c in kept:
                            q = quotes[c.con_id]
                            f.write(json.dumps({"at": at, "conId": c.con_id, "symbol": c.symbol,
                                                "tradingClass": c.trading_class, "expiry": c.expiry,
                                                "right": c.right, "strike": c.strike, **q}) + "\n")
                    state["read"] += len(kept)
                    state["written"].add(session)
            if state.get("refused"):
                state["stopped"] = f"{state['refused']} contracts refused by the gateway stay due for the next run"
                return
            base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                     "run_id": ctx.run_id})
        except base.CapReached as e:
            state["stopped"] = str(e)
        except ibkr_tws.TWSError as e:
            if not state["read"]:
                raise base.SourceDown(f"IBKR gateway {host}:{port}: {e}") from e
            state["stopped"] = f"the gateway went away: {e}"

    def _raws(self, state: dict) -> list[Path]:
        """The snapshots of the sessions to type: the newest ``RETYPE_SESSIONS``, the ones written this run and the
        session before each (its rows read this one's open interest), and any not typed yet."""
        root = base.dataset_dir("ibkr/far_contracts", "raw")
        days = sorted(date.fromisoformat(p.parent.name) for p in root.glob("*/snapshot.jsonl.gz")) \
            if root.exists() else []
        touched = set(state.get("written", ()))
        touched |= {d for d in days for w in touched if calendar.next_trading_day(d) == w}
        return [snapshot_path(d) for d in days
                if d in touched or d in days[-RETYPE_SESSIONS:]
                or not tables.partition_path(SOURCE, OWNED[0], d).exists()]

    # ── type ──
    def session_rows(self, ctx: base.RunContext, session: date) -> list[dict]:
        nxt_day = calendar.next_trading_day(session)
        # The time of the typing: a re-typed session (pending turned stale or matched) wins its keys in the Parquet.
        prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(),
                "run_id": ctx.run_id, "observed": True}
        return contract_rows(session, read_snapshot(session), read_snapshot(nxt_day), done_path(nxt_day).exists(),
                             calendar.now_ny() >= evening(nxt_day)[1], prov)

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out: list[Path] = []
        for session in sorted({date.fromisoformat(p.parent.name) for p in raws}):
            day_rows = self.session_rows(ctx, session)
            if day_rows:
                out += tables.upsert(SOURCE, tables.TABLES[OWNED[0]], day_rows)
        return out

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        ctx.notes.append("no backfill: a session's volume is read only on its own evening")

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
        added, removed = tables.compare_by_day(con, tables.TABLES[OWNED[0]])
        snap = read_snapshot(as_of)
        note = [f"{as_of}: {len(snap)} contracts in the snapshot"
                + (" (done)" if done_path(as_of).exists() else "")]
        sessions = con.execute("SELECT count(DISTINCT session_date) FROM option_far_contract WHERE source = ? "
                               "AND oi_status = 'matched'", [ROW_SOURCE]).fetchone()[0]
        note.append(f"{sessions} IBKR sessions with opened share")
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        coverage = None
        try:
            total = len(wanted(as_of))
            coverage = round(len(snap) / total, 4) if total else None
        except OSError as e:
            note.append(f"no contract list: {e}")
        again = snapshot_open(as_of) and not done_path(as_of).exists()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(),
                "rows": int(con.execute("SELECT count(*) FROM option_far_contract WHERE source = ?",
                                        [ROW_SOURCE]).fetchone()[0]),
                "added": added, "removed": removed, "coverage": coverage,
                "next_check_due": as_of.isoformat() if again else base.next_due(as_of), "note": "; ".join(note)}


DATASET = IBKRFarContracts()
