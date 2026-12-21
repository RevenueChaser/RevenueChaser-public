"""``tickerinside/archive`` (#1945): a daily internal archive of TickerInside's fund holdings and flows.

**Why.** TickerInside serves each fund's holdings and each security's flows as of the newest night only, and its own
history stops where its archive began (2026-09-02). Keeping each night's copy here builds our own daily history from
the day this runs: the fund weights for a daily-weight retest of the fund-level flow tests (#1675, #1909) and the
flows for the forward check of the stock-level test (#1926, DFSS row 2).

**What a run keeps**, under ``raw/tickerinside/archive/<as_of>/``, after reading the night's ``manifest.json`` and
``sha256sums.txt.gz`` (the same check ``funds/etf_holdings`` makes):

- ``funds.jsonl.gz``: every ``fund/<ticker>.json`` whose sha256 differs from the copy the archive kept last, one line
  ``{ticker, sha256, fetched_at, run_id, body}`` each, appended as it is read, so a stopped run resumes where it
  stopped. The first run keeps every fund file once; after that a night asks only the files that changed.
- ``flows.csv.gz`` and ``etf-flows-series.json.gz``: ``flows.csv`` (every security moved on the latest close) and
  ``etf-flows/series.json`` (every ETF on the last 20 closes), each only when the manifest's hash of its family
  differs from the copy kept last. A flows file that stopped moving costs the manifest read and nothing else.

``kept.json`` beside the day folders holds the sha256 of each fund file and family as last kept.

**Once, by hand** (``backfill``): ``history/<ticker>.json`` of every fund ``history.json`` lists, the daily changes
since TickerInside's archive began, into ``raw/tickerinside/archive/history/``; a fund already kept is not asked again.

**Parquet:** the fund holdings only, ``parquet/tickerinside/archive/fund_holdings/date=<as_of>/part.parquet``, one row
per fund and holding line of the files kept that day (``tickerinside.parse_fund``); a fund's weights on a day are
those of its newest file kept on or before it. The flows stay raw until a method names the columns it reads.
**Not served** (``tables = ()``): no serving table, no schema change, no DuckDB build.

**Licence and the owner's rule.** ``fund/`` is a snapshot file under CC BY 4.0, whose terms allow fetching it each
night and keeping each copy. ``flows*``, ``etf-flows*`` and ``history*`` are under TickerInside's history terms; the
owner's rule F34 (7 Dec 2026) lets this project collect and keep them for internal use only. Nothing read from
TickerInside goes into this public repository: code only, and the tests use invented data.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import time
import zlib
from datetime import date
from pathlib import Path

import duckdb

from ...core import calendar
from ...core.providers import tickerinside as ti
from . import base
from . import dirty as dirty_set

NAME = "tickerinside/archive"
#: The manifest family whose hash says the file changed, the file's address under the API root, and its raw name.
FLOWS = (("flows.csv", "/flows.csv", "flows.csv.gz"),
         ("etf-flows/", "/etf-flows/series.json", "etf-flows-series.json.gz"))
FUNDS_RAW = "funds.jsonl.gz"
#: The politeness of ``funds/etf_holdings`` (two requests a second): no published limit, no key, no quota.
PACE = (2, 1.0)
SCHEMA = [("date", "DATE"), ("fund", "TEXT"), ("holdings_as_of", "TEXT"), ("layer", "TEXT"), ("ticker_raw", "TEXT"),
          ("ticker", "TEXT"), ("weight", "DOUBLE"), ("sha256", "TEXT"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def root() -> Path:
    return base.raw_root() / "tickerinside" / "archive"


def day_dir(day: date) -> Path:
    return root() / day.isoformat()


def kept_path() -> Path:
    return root() / "kept.json"


def history_dir() -> Path:
    return root() / "history"


def partition(day: date) -> Path:
    return base.parquet_root() / "tickerinside" / "archive" / "fund_holdings" / f"date={day.isoformat()}" / "part.parquet"


def read_kept() -> dict:
    p = kept_path()
    kept = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return {"fund": dict(kept.get("fund") or {}), "family": dict(kept.get("family") or {})}


def read_funds(path: Path) -> dict[str, dict]:
    """The day's fund lines by ticker; a line cut off by a kill is skipped, so its fund is asked again."""
    return _read_funds(path)[0]


def _read_funds(path: Path) -> tuple[dict[str, dict], bool]:
    """``(the whole fund lines by ticker, whether the file is cut)``. A kill while a line is appended leaves a gzip
    member without its end: reading stops there, with the lines before it (#2273 item 24)."""
    out, cut = {}, False
    if not path.exists():
        return out, cut
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    cut = True
                    continue
                if isinstance(rec, dict) and rec.get("ticker"):
                    out[rec["ticker"]] = rec
    except (EOFError, gzip.BadGzipFile, zlib.error):     # not every OSError: a disk error must not shrink the file
        cut = True
    return out, cut


def family_hashes(manifest: bytes) -> dict[str, str]:
    """``manifest.json``'s ``families``: each family's sha256 by its name."""
    try:
        fams = json.loads(manifest)["families"]
        return {k: v["sha256"] for k, v in fams.items() if isinstance(v, dict) and v.get("sha256")}
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise base.SourceError(f"{NAME}: manifest.json has no families ({type(e).__name__})") from e


def history_tickers(data: bytes) -> list[str]:
    """``history.json``'s funds, by their ``t``; ``SourceError`` when the file lists none."""
    try:
        funds = json.loads(data)["funds"]
        out = sorted({str(f["t"]).strip().upper() for f in funds if isinstance(f, dict) and f.get("t")})
    except (ValueError, KeyError, TypeError) as e:
        raise base.SourceError(f"{NAME}: history.json is not a fund list ({type(e).__name__})") from e
    if not out:
        raise base.SourceError(f"{NAME}: history.json lists no fund")
    return out


class TickerInsideArchive:
    name = NAME
    kind = "market"
    providers = (ti.PROVIDER,)
    tables = ()                          # raw and Parquet only: serving it is its own issue, a schema change
    cadence = "daily"                    # TickerInside builds its files on weekday nights
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _get(self, ctx: base.RunContext, url: str) -> bytes:
        key = "_pacer_tickerinside_polite"   # the run's one TickerInside pacer, shared with funds/etf_holdings
        if key not in ctx.pending:
            ctx.pending[key] = base.Pacer(*PACE, clock=ctx.clock, sleep=ctx.sleep)
        ctx.pending[key].wait()
        return base.http_get(ctx, ti.PROVIDER, url, headers={"Accept": "*/*"}).content

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        state = ctx.pending.setdefault(NAME, {"kept": 0, "families": 0, "failed": [], "stopped": None})
        manifest = self._get(ctx, ti.manifest_url())
        try:
            hashes = ti.fund_hashes(manifest, self._get(ctx, ti.sums_url()))
        except ValueError as e:
            raise base.SourceError(str(e)) from e
        families = family_hashes(manifest)
        day, kept = day_dir(as_of), read_kept()
        try:
            for family, path, raw_name in FLOWS:
                want = families.get(family)
                if want and kept["family"].get(family) != want and not (day / raw_name).exists():
                    base.write_raw(day / raw_name, self._get(ctx, ti.BASE + path))
                    state["families"] += 1
                if (day / raw_name).exists() and want:
                    kept["family"][family] = want
            funds = day / FUNDS_RAW
            held, cut = _read_funds(funds)
            if cut:
                # A line appended after the cut would never be read: keep the whole lines and append after them.
                base.write_raw(funds, "".join(json.dumps(r) + "\n" for r in held.values()).encode("utf-8"))
                ctx.issue("raw_unreadable", f"{as_of}/{FUNDS_RAW}", f"cut by a kill: {len(held)} whole fund lines "
                          "kept, the rest asked again")
            kept["fund"].update({t: r["sha256"] for t, r in held.items()})
            todo = sorted(t for t, sha in hashes.items() if kept["fund"].get(t) != sha)
            funds.parent.mkdir(parents=True, exist_ok=True)
            for t in todo:
                try:
                    data = self._get(ctx, ti.fund_url(t))
                    ti.parse_fund(data, t)       # a file of another shape or another fund is not kept
                except base.CapReached:
                    raise
                except (base.SourceError, ValueError) as e:
                    state["failed"].append(f"{t}: {e}"[:160])
                    continue
                sha = hashlib.sha256(data).hexdigest()
                with gzip.open(funds, "at", encoding="utf-8") as f:
                    f.write(json.dumps({"ticker": t, "sha256": sha, "fetched_at": time.time(), "run_id": ctx.run_id,
                                        "body": data.decode("utf-8")}) + "\n")
                kept["fund"][t] = sha
                state["kept"] += 1
        except base.CapReached as e:
            state["stopped"] = str(e)
        finally:
            kept_path().parent.mkdir(parents=True, exist_ok=True)
            base.write_raw(kept_path(), json.dumps(kept, sort_keys=True).encode("utf-8"))
        if state["failed"]:
            ctx.notes.append(f"{len(state['failed'])} fund files not kept: " + "; ".join(state["failed"][:5]))
        return sorted(p for p in day.iterdir() if p.suffix == ".gz") if day.exists() else []

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        if raw.name != FUNDS_RAW:
            return []                        # the flows stay raw (module docstring)
        day = date.fromisoformat(raw.parent.name)
        rows = []
        for t, rec in sorted(read_funds(raw).items()):
            got = ti.parse_fund(rec["body"].encode("utf-8"), t)
            rows += [{"date": day, "fund": t, "holdings_as_of": got["as_of"], "layer": got["layer"],
                      "ticker_raw": h["ticker_raw"], "ticker": h["ticker"], "weight": h["weight"],
                      "sha256": rec["sha256"], "fetched_at": rec["fetched_at"], "run_id": rec["run_id"]}
                     for h in got["holdings"]]
        con = base.scratch_con()
        try:
            base.rows_table(con, "part", SCHEMA, rows)
            return [base.write_parquet(con, "SELECT * FROM part ORDER BY fund, weight DESC NULLS LAST, ticker_raw",
                                       partition(day))]
        finally:
            con.close()

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in raws for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Once: each listed fund's ``history/<ticker>.json``, kept whole; a fund already kept is not asked."""
        tickers = history_tickers(self._get(ctx, ti.BASE + "/history.json"))
        asked = failed = 0
        try:
            for t in tickers:
                raw = history_dir() / f"{t}.json.gz"
                if raw.exists():
                    continue
                try:
                    url = ti.fund_url(t).replace("/fund/", "/history/")
                    base.write_raw(raw, self._get(ctx, url))
                    asked += 1
                except base.CapReached:
                    raise
                except (base.SourceError, ValueError):
                    failed += 1
        except base.CapReached as e:
            ctx.notes.append(f"stopped: {e}")
        ctx.notes.append(f"history: {len(tickers)} funds listed, {asked} kept now, {failed} failed")

    def dirty(self, ctx: base.RunContext):
        return dirty_set.CLEAN               # serves nothing, so it never makes the market file build whole

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        as_of = ctx.as_of or self.default_as_of()
        state = ctx.pending.get(NAME) or {}
        note = [f"{as_of}: {state.get('kept', 0)} fund files and {state.get('families', 0)} flows files kept"]
        if state.get("stopped"):
            note.append(f"stopped: {state['stopped']}")
        changed = state.get("kept", 0) + state.get("families", 0)
        return {"dataset": NAME, "result": "changed" if changed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": len(read_funds(day_dir(as_of) / FUNDS_RAW)),
                "added": changed, "removed": 0, "coverage": None,
                "next_check_due": as_of.isoformat() if state.get("stopped") else base.next_due(as_of),
                "note": "; ".join(note)}


DATASET = TickerInsideArchive()
