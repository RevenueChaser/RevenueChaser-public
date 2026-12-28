"""``thetadata/far_contracts``: every evening, the far-dated contracts of the whole market from ThetaData, typed into
``option_far_contract`` by the rule ``ibkr/far_contracts`` uses (#746; avo 10 Dec 2026 17:35 Amsterdam,
"far_contracts'ı ThetaData'ya taşı").

**Why.** Measured on session 2026-12-09 (claude-coordinator
``repos/revenuechaser/store_options/logs/2026-12-10_1620_claude-a_far-contracts-thetadata-probe.md``): IBKR's evening
snapshot took 5 h 50 min for 85,500 contracts; ThetaData answered the same 135 classes in 85 s, 100 % of the
contracts matched, open interest equal on 98.8 %, and IBKR's evening volume was 0 on 22,113 contracts ThetaData's
end-of-day row traded (sums 109,799 against 1,632,066).

**The evening of session D**, from ``READ_FROM`` (17:20 New York, after the 17:15 report) on, any pass:

- ``option/list/contracts/quote`` of D (one call): every root it lists, about 6,400. No universe filter (avo's "A: Tum
  piyasa", 12 Nov 2026), and none on the expiry: ``thetadata/option_chain`` reads these answers for the whole market, so
  a root left out for having no contract ``MIN_DTE`` days out lost its chain and its IV (#3161: about 1,600 at once on
  17 Dec 2026, when 17 June 2027 came nearer than that). The far-contract rows keep ``MIN_DTE`` (``snapshot``).
- per root, ``option/history/open_interest`` of D (stamped D 06:30: the close of the session before D, the figure
  IBKR's snapshot read as "the start of D") and ``option/history/eod`` of D (the day's volume and close), every
  expiration at once, ``WORKERS`` in flight (the account's four slots).

Every answer is appended to one gzip file per endpoint under ``raw/thetadata/far_contracts/<D>/`` (``list``, ``oi``,
``eod``); ``done.json.gz`` is written only when the list and every root answered (200, or 472 for a root with no
data), and each endpoint gave at least one row: every root answering 472 is an evening ThetaData has not written yet,
not a market with no far contract (#2273 item 25). A pass that stops before that leaves the session open and the next
pass asks the whole evening again; once the evening is over, only a Fetch with a date range (``backfill``) asks a past
session that is not done, the same way (#2573), and ``thetadata/option_chain`` keeps the session open until then.
A root that errors on every pass must not cost the other 6,400 their session: once the evening is over, a pass in which at
most ``UNANSWERED_MAX`` roots failed twice ends it, those roots named in ``done`` (``unanswered``) and each an open
build issue until its late answers are there.

**Late answers** (#3161): ``raw/thetadata/far_contracts_missing/<D>/{oi,eod}/<ROOT>.csv.gz``, the roots a done session was
never asked, fetched by hand afterwards, one file per answer. Every reader takes them beside the session's own files.

**The rows of D** are ``ibkr_far_contracts.contract_rows`` over D's end-of-day rows with volume and an expiry at least
``MIN_DTE`` days after D: ``open_interest`` from D's file, ``oi_next`` from the next session's, the same statuses,
roll flag and OCC symbol. Source ``thetadata``; the table's owner order is thetadata, then ibkr, then uw
(``tables.OPTION_FAR_CONTRACT.owner``), so a session ThetaData holds is served from it alone. ``ticker`` is the
ThetaData root (``SPXW`` stays ``SPXW``).

Terms: individual use (F38); no ThetaData row in this public repository.
"""
from __future__ import annotations

import csv
import gzip
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import duckdb

from ....core import calendar
from ... import ops
from .. import base, thetadata
from . import KIND, ibkr_far_contracts, tables

NAME = "thetadata/far_contracts"
SOURCE = tables.THETADATA_FAR_CONTRACT_SOURCE
OWNED = ("option_far_contract",)
PROVIDER = thetadata.PROVIDER
ROW_SOURCE = "thetadata"
MIN_DTE = ibkr_far_contracts.MIN_DTE
READ_FROM = dtime(17, 20)       # New York on D: after the 17:15 end-of-day report
READ_UNTIL = dtime(23, 45)      # New York on D: a session not done by then is the next one's "stale" neighbour
WORKERS = thetadata.SLOTS
RETYPE_SESSIONS = 2
STEMS = ("oi", "eod")
#: At most this many failed roots end a session after its evening; more reads as a Terminal that is not well (as
#: ``thetadata_option_chain.GREEKS_NO_DATA_MAX``).
UNANSWERED_MAX = 10
ISSUE = "root_unanswered"
QUERY = {"oi": ("option/history/open_interest", lambda d: {"date": d}),
         "eod": ("option/history/eod", lambda d: {"start_date": d, "end_date": d})}


def session_root(session: date) -> Path:
    return base.raw_root() / "thetadata" / "far_contracts" / session.isoformat()


def answer_path(session: date, stem: str) -> Path:
    return session_root(session) / f"{stem}.csv.gz"


def done_path(session: date) -> Path:
    return session_root(session) / "done.json.gz"


def evening_open(session: date, now: datetime | None = None) -> bool:
    now = now or calendar.now_ny()
    return calendar.is_trading_day(session) and now >= datetime.combine(session, READ_FROM, tzinfo=calendar.NY)


def evening_over(session: date, now: datetime | None = None) -> bool:
    return (now or calendar.now_ny()) >= datetime.combine(session, READ_UNTIL, tzinfo=calendar.NY)


def listed_roots(list_rows: list[dict[str, str]]) -> list[str]:
    return sorted({r["symbol"] for r in list_rows if r.get("symbol")})


def late_files(session: date, stem: str) -> list[Path]:
    """The late answers of ``session`` (module doc), one file per root."""
    folder = base.raw_root() / "thetadata" / "far_contracts_missing" / session.isoformat() / stem
    return sorted(folder.glob("*.csv.gz"))


def unanswered() -> list[tuple[str, str, str]]:
    """``(kind, key, detail)`` per root a done session ended without, until both its late answers are there."""
    found = []
    for path in sorted((base.raw_root() / "thetadata" / "far_contracts").glob("*/done.json.gz")):
        lost, day = base.read_raw_json(path).get("unanswered") or {}, path.parent.name
        late = {(stem, p.name) for stem in STEMS if lost for p in late_files(date.fromisoformat(day), stem)}
        found += [(ISSUE, f"{day} {root}", f"{day}: {root} did not answer ({why}); the session ended without it")
                  for root, why in lost.items()
                  if not all((stem, f"{root.replace('/', '_')}.csv.gz") in late for stem in STEMS)]
    return found


def _rows(session: date, stem: str):
    """The CSV rows of a session's answer file (one header per gzip member is skipped by the writer) and of its late
    answers."""
    for path in (answer_path(session, stem), *late_files(session, stem)):
        if path.exists():
            with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
                yield from (r for r in csv.DictReader(f) if r.get("symbol"))


def _late_since_typed(session: date) -> bool:
    """A late answer of ``session`` or of the next one (its open interest is this session's ``oi_next``) is newer than
    the session's typed rows."""
    part = tables.partition_path(SOURCE, OWNED[0], session)
    late = [p for d in (session, calendar.next_trading_day(session)) for p in late_files(d, "oi")]
    return bool(late) and part.exists() and max(p.stat().st_mtime for p in late) > part.stat().st_mtime


def _key(r: dict[str, str]) -> tuple[str, str, str, float]:
    return r["symbol"], r["expiration"][:10].replace("-", ""), thetadata.right(r["right"]), float(r["strike"])


def _oi(session: date, keys=None) -> dict[tuple, dict]:
    """``{contract key: {"oi": n}}`` of the session's open-interest file (only ``keys`` when given)."""
    out = {}
    for r in _rows(session, "oi"):
        k = _key(r)
        if keys is None or k in keys:
            try:
                out[k] = {"oi": int(float(r["open_interest"]))}
            except (TypeError, ValueError):
                continue
    return out


def spine_names(roots) -> dict[str, str]:
    """``{root: ticker}`` as the spine writes it: ThetaData drops the dash of a share class (``BRKB``, ``HEIA``). The root
    itself when the spine holds it, else the one ticker that equals it without its dash; the root with no such ticker, with
    two, or with no spine (#2824)."""
    from ..ownership import common
    from ..prices import sec_ticker
    spelled = {r: sec_ticker(r) for r in roots}
    named = common.symbol_tickers(set(spelled.values()), common.spine_tickers())
    return {r: named[s][0] or s for r, s in spelled.items()}


def stock_symbol(ticker: str) -> str:
    """The spine's ticker as ThetaData's stock side writes it: a share class with a dot (``BRK-B`` -> ``BRK.B``), where
    its option side writes none (``BRKB``). Measured 24 Dec 2026: ``BRK.B`` one row, ``BRKB`` 472 "Unknown symbol"."""
    from ..prices import alpaca_symbol
    return alpaca_symbol(ticker)


def snapshot(session: date) -> dict[tuple, dict]:
    """The session's far contracts with volume, in the record shape ``ibkr_far_contracts.contract_rows`` reads."""
    cut = (session + timedelta(days=MIN_DTE)).strftime("%Y%m%d")
    snap = {}
    for r in _rows(session, "eod"):
        k = _key(r)
        try:
            volume = int(float(r.get("volume") or 0))
        except ValueError:
            volume = 0
        if not volume or k[1] < cut:
            continue
        close = r.get("close")
        snap[k] = {"symbol": k[0], "tradingClass": k[0], "expiry": k[1], "right": k[2], "strike": k[3],
                   "volume": volume, "close": float(close) if close not in (None, "") else None, "oi": None}
    for k, got in _oi(session, set(snap)).items():
        snap[k]["oi"] = got["oi"]
    return snap


class ThetaDataFarContracts:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = OWNED
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.latest_complete_session()

    # ── fetch ──
    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": set(), "calls": 0, "roots": 0})
        if not done_path(as_of).exists():
            if evening_open(as_of):
                self._evening(ctx, as_of, state)
            else:
                state["stopped"] = f"before {READ_FROM:%H:%M} New York on {as_of}: nothing asked"
                if not evening_over(as_of):           # still due tonight: the evening opens at READ_FROM
                    ctx.next_check_due = as_of.isoformat()
        return self._raws(state)

    def _evening(self, ctx: base.RunContext, session: date, state: dict) -> None:
        d = session.strftime("%Y%m%d")
        r = thetadata.get(ctx, "option/list/contracts/quote", {"date": d})
        state["calls"] += 1
        listed = thetadata.rows(r)
        roots = listed_roots(listed)
        if not roots:
            state["stopped"] = f"no contract list for {session} yet"
            ctx.next_check_due = session.isoformat()
            return
        state["roots"] = len(roots)
        session_root(session).mkdir(parents=True, exist_ok=True)
        base.write_raw(answer_path(session, "list"), r.content)
        lost: dict[str, str] = {}
        lock = threading.Lock()
        # The workers share the run context: its counter is guarded here (as uw/iv_history does).
        # shortcut: the client's circuit flag in ctx.pending is shared unguarded; a probe asked one call early or late
        # is the cost.
        count = ctx.count
        ctx.count = lambda *a, **k: _locked(lock, count, *a, **k)
        try:
            for stem in STEMS:
                path, params = QUERY[stem]
                # per run: a by-hand backfill and the evening pass may ask the same session at once (#2573)
                tmp = answer_path(session, stem).with_suffix(f".{ctx.run_id}.part")
                header: list[str] = []
                wrote: list[int] = []

                def one(root: str) -> str | None:
                    try:
                        got = thetadata.get(ctx, path, {"symbol": root, "expiration": "*", **params(d)})
                    except thetadata.TooLarge as e:
                        return f"{root}: {e}"
                    except base.SourceError as e:
                        if isinstance(e, base.ProviderStop):
                            raise
                        return f"{root}: {e}"
                    if got.status_code == thetadata.NO_DATA:
                        return None
                    lines = got.text.splitlines()
                    body = [x for x in lines[1:] if x.strip()]
                    with lock:
                        state["calls"] += 1
                        with gzip.open(tmp, "at", encoding="utf-8") as f:
                            if not header:
                                header.append(lines[0])
                                f.write(lines[0] + "\n")
                            elif lines[0] != header[0]:
                                return f"{root}: header changed"
                            if body:
                                f.write("\n".join(body) + "\n")
                                wrote.append(len(body))
                    return None

                tmp.unlink(missing_ok=True)       # a stopped pass's part file is asked again whole
                with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                    failed = {root: e for root, e in zip(roots, pool.map(one, roots)) if e}
                if 0 < len(failed) <= UNANSWERED_MAX:  # asked once more before the session may end without them
                    ctx.sleep(thetadata.RETRY_WAITS_S[-1])
                    for root in list(failed):
                        ctx.pending[thetadata._CIRCUIT] = False       # the others answered: the Terminal is up
                        if (e := one(root)) is None:
                            del failed[root]
                        else:
                            failed[root] = e
                lost.update((root, f"{stem} {e}") for root, e in failed.items())
                if failed and not (evening_over(session) and len(lost) <= UNANSWERED_MAX):
                    tmp.unlink(missing_ok=True)
                    first = next(iter(failed.values()))
                    state["stopped"] = f"{len(failed)} roots of {stem} did not answer (first: {first})"
                    ctx.next_check_due = session.isoformat()
                    return
                if not wrote:                       # every root answered 472 or a header alone (#2273 item 25)
                    tmp.unlink(missing_ok=True)
                    state["stopped"] = f"no {stem} row from any of {len(roots)} roots for {session} yet"
                    ctx.next_check_due = session.isoformat()
                    return
                tmp.replace(answer_path(session, stem))
        finally:
            ctx.count = count
        base.write_raw_json(done_path(session), {"session_date": session.isoformat(), "done_at": time.time(),
                                                 "roots": len(roots), "unanswered": lost, "run_id": ctx.run_id})
        if lost:
            ctx.notes.append(f"{NAME} {session}: ended after the evening without {', '.join(sorted(lost))}")
        state["written"].add(session)

    def _raws(self, state: dict) -> list[Path]:
        """Done sessions to type: the newest ``RETYPE_SESSIONS``, the ones written this run and the session before
        each (its rows read this one's open interest), any not typed yet, and any with a late answer since."""
        root = base.raw_root() / "thetadata" / "far_contracts"
        days = sorted(date.fromisoformat(p.parent.name) for p in root.glob("*/done.json.gz")) if root.exists() else []
        touched = set(state.get("written", ()))
        touched |= {d for d in days for w in touched if calendar.next_trading_day(d) == w}
        return [done_path(d) for d in days
                if d in touched or d in days[-RETYPE_SESSIONS:]
                or not tables.partition_path(SOURCE, OWNED[0], d).exists() or _late_since_typed(d)]

    # ── type ──
    def session_rows(self, ctx: base.RunContext, session: date) -> list[dict]:
        nxt_day = calendar.next_trading_day(session)
        snap = snapshot(session)
        ticker_of = spine_names({rec["symbol"] for rec in snap.values()})
        for rec in snap.values():
            rec["symbol"] = ticker_of[rec["symbol"]]          # the contract keeps ThetaData's root (``tradingClass``)
        nxt = _oi(nxt_day, set(snap)) if done_path(nxt_day).exists() else {}
        prov = {"source": ROW_SOURCE, "source_as_of": session, "fetched_at": time.time(),
                "run_id": ctx.run_id, "observed": True}
        return ibkr_far_contracts.contract_rows(session, snap, nxt, done_path(nxt_day).exists(),
                                                evening_over(nxt_day), prov)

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
        """A Fetch with a date range asks each past session of it that is not done, as its evening would (#2573:
        an ``thetadata/option_chain`` backfill waits for these sessions to close). An evening not over is left to
        its evening. The year before the first evening is the LEAPS6 history pull (staging, plan v3.2 step 3)."""
        state = ctx.pending.setdefault(NAME, {"stopped": None, "written": set(), "calls": 0, "roots": 0})
        day = start or end
        while day <= end:
            if calendar.is_trading_day(day) and not done_path(day).exists():
                if not evening_over(day):
                    ctx.notes.append(f"{NAME} {day}: its evening is not over; the evening pass asks it")
                else:
                    state["stopped"] = None
                    self._evening(ctx, day, state)
                    if state["stopped"]:
                        ctx.notes.append(f"{NAME} {day}: {state['stopped']}")
            day += timedelta(days=1)
        if state["written"]:
            self.to_parquet_all(ctx, self._raws(state))

    # ── build and check ──
    def dirty(self, ctx: base.RunContext):
        from .. import dirty
        return dirty.keyed(ctx, self, "date")

    def full_rebuild_reason(self, ctx: base.RunContext) -> str | None:
        return tables.full_rebuild_reason(ctx)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # ibkr/far_contracts builds the shared table from every source's Parquet (as uw/far_contracts beside it)
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        done = done_path(as_of).exists()
        note = [f"{as_of}: " + (f"done, {state.get('roots') or '?'} roots" if done else "not done")]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        lost = unanswered()
        ops.sync_issues(NAME, [ISSUE], lost, run_id=ctx.run_id)
        note += [detail for _, _, detail in lost]
        sessions = con.execute("SELECT count(DISTINCT session_date) FROM option_far_contract WHERE source = ? "
                               "AND oi_status = 'matched'", [ROW_SOURCE]).fetchone()[0]
        note.append(f"{sessions} ThetaData sessions with opened share")
        return {"dataset": NAME, "result": "changed" if state.get("written") else "unchanged",
                "source_as_of": as_of.isoformat(),
                "rows": int(con.execute("SELECT count(*) FROM option_far_contract WHERE source = ?",
                                        [ROW_SOURCE]).fetchone()[0]),
                "added": state.get("calls", 0), "removed": 0, "coverage": 1.0 if done else None,
                "next_check_due": base.next_due(as_of) if done else as_of.isoformat(), "note": "; ".join(note)}


def _locked(lock: threading.Lock, fn, *a, **k):
    with lock:
        return fn(*a, **k)


DATASET = ThetaDataFarContracts()
