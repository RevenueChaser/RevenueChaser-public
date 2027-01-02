"""``finra/short_volume``: FINRA's daily short sale volume per symbol, one keyless file a session (#3448).

``GET <RC_FINRA_CDN_BASE>/equity/regsho/daily/CNMSshvol<YYYYMMDD>.txt``, the consolidated file of every National Market
System stock. Header ``Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market``, one row a symbol, and a last line
with the number of rows (read 31 Dec 2026: 12,350 on 30 Dec 2026, 7,676 on 1 Aug 2018, both equal to the rows above it).
**Its symbols** (:func:`symbol_of`): a class after a slash (``BRK/B``), a preferred after a small ``p`` (``TpC``, AT&T's
series C, beside ``TPC``, Tutor Perini), a warrant ``/WS``, a unit ``/U``, a right ``r``, when-issued ``w``. Each is
turned into the spine's own form before the case is dropped. Two rows that still read the same are both left out, named
in an issue.

Volumes carry decimals since fractional shares, so they are stored as numbers with decimals. ``market`` lists the FINRA
facilities the trades were reported to (``B``, ``Q``, ``N``).

**What a figure is.** The volume reported to FINRA (off-exchange: wholesalers, dark pools), not the exchanges' own. So
``short_volume / total_volume`` is the short share of that part of the day only, and it is no short interest: much of it is
a market maker's sale that is bought back the same day (``finra_short_interest`` holds the positions).

A file is parsed by its header and refused when the header differs, when a row carries another day, or when the last line
is missing or counts other rows (a cut download): that day is an issue and is asked again, the other days go on. A day
without a file answers a 403 with a bucket's ``AccessDenied`` (25 Dec 2026): one of the last ``RECENT_SESSIONS`` sessions
is asked again on the next run, an older one is marked absent (``<day>.none``) and not asked again, but only once the host
hands over a later file: ``base.MISSING_RUN`` absent sessions in a row end the run with none marked. Any other 403 is a
refusal and ends the run.

The file of day D is published that evening in New York, so a run's day is the session before today. A daily run asks the
newest ``DAILY_LOOKBACK`` sessions that have no file yet, never before the first day stored; a backfill every session of
its range, from ``FIRST_DAY`` on (31 Jul 2018 answers 403).

**Parquet keeps every session, the served table the newest ``SERVED_SESSIONS``**: the whole history is some 20 million rows
and every ownership build copies the file and names every row again from the spine. A backtest reads the Parquet.

Raw: ``raw/finra/short_volume/<day>.txt.gz`` (as answered) with a ``.meta.json`` sidecar. Parquet:
``parquet/finra/short_volume/date=<day>/part-0.parquet``. Served: ``finra_short_volume``, the symbol named by the spine as
of its day (``common``).
"""
from __future__ import annotations

import math
import os
import re
import time
from datetime import date
from pathlib import Path

import duckdb

from ....core import calendar
from ... import retried_issues, serving
from .. import base
from ..spine.stage import partitions
from . import KIND, common

NAME = "finra/short_volume"
TABLE = "finra_short_volume"
PROVIDER = "finra"
BASE_ENV, BASE_DEFAULT = "RC_FINRA_CDN_BASE", "https://cdn.finra.org"
PATH = "/equity/regsho/daily/CNMSshvol{day:%Y%m%d}.txt"
HEADER = ["Date", "Symbol", "ShortVolume", "ShortExemptVolume", "TotalVolume", "Market"]
FIRST_DAY = date(2018, 8, 1)
RECENT_SESSIONS = 2
DAILY_LOOKBACK = 10
SERVED_SESSIONS = 504                # two years of sessions
PER_MINUTE = 60                      # politeness, not a provider limit: FINRA publishes none for its file host
SCHEMA = [("session_date", "DATE"), ("symbol", "TEXT"), ("source_symbol", "TEXT"), ("short_volume", "DOUBLE"),
          ("short_exempt_volume", "DOUBLE"), ("total_volume", "DOUBLE"), ("market", "TEXT"), ("fetched_at", "DOUBLE"),
          ("run_id", "TEXT")]
SERVED = SCHEMA[:2] + [("ticker", "TEXT"), ("ticker_source", "TEXT")] + SCHEMA[2:] + [("source", "TEXT")]
#: A symbol: its letters, a small letter (``p`` preferred with its series, ``r`` right, ``w`` when issued), slash parts.
_SYMBOL = re.compile(r"([A-Z0-9]+)(?:([prw])([A-Z]?))?((?:/[A-Z0-9]+)*)")
#: The kinds a later run that asks the same day again closes (``retried_issues``).
RETRIED_KINDS = ("bad_file",)
BAD_RUN = 10                         # bad files in a row that end a run: the host hands out something else


def _name(con: duckdb.DuckDBPyConnection, symbols_sql: str, notes: list[str], label: str) -> None:
    """``common.symbol_map`` without its guess by the letters alone: FINRA writes a class and a series out, so ``T-PC`` is
    never ``TPC`` because the spine no longer holds that preferred."""
    common.symbol_map(con, symbols_sql, notes, label)
    con.execute(f"UPDATE _symbol_map SET ticker = NULL, ticker_source = NULL WHERE ticker_source = '{common.SQUASHED}'")


NAMING = common.BY_SYMBOL._replace(make=_name, date="session_date")   # a row is named by the symbol of its day


def raw_dir() -> Path:
    return base.raw_root() / "finra" / "short_volume"


def parquet_dir() -> Path:
    return base.parquet_root() / "finra" / "short_volume"


def raw_path(day: date) -> Path:
    return raw_dir() / f"{day.isoformat()}.txt.gz"


def none_path(day: date) -> Path:
    return raw_dir() / f"{day.isoformat()}.none"


def url(day: date) -> str:
    return (os.getenv(BASE_ENV) or BASE_DEFAULT).rstrip("/") + PATH.format(day=day)


def symbol_of(raw: str) -> str:
    """FINRA's symbol in the spine's form: ``BRK/B`` -> ``BRK-B``, ``TpC`` -> ``T-PC``, ``BESS/WS/A`` -> ``BESS-WTA``,
    ``BCSS/U`` -> ``BCSS-UN``, ``CELGr`` -> ``CELG-RI``. A small letter means something here, so it is read before
    ``common.norm_symbol`` drops the case."""
    m = _SYMBOL.fullmatch(raw.strip())
    if not m:
        return common.norm_symbol(raw)
    root, small, series, rest = m.groups()
    kind = {"p": f"-P{series}", "r": "-RI", "w": "-WI"}[small] if small else ""
    rest = re.sub(r"^/WS(?:/([A-Z]))?(?=/|$)", lambda w: f"-WT{w[1] or ''}", rest)
    return common.norm_symbol(root + kind + re.sub(r"^/U(?=/|$)", "-UN", rest))


class BadFile(base.SourceError):
    """An answer that is not the day's whole file."""


def parse(day: date, body: bytes) -> tuple[list[dict], list[str]]:
    """The rows of ``day``'s file, and the symbols more than one of its rows read as (none of those is kept);
    ``BadFile`` when the answer is not that day's whole file."""
    lines = [ln.strip() for ln in body.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    if not lines or lines[0].split("|") != HEADER:
        raise BadFile(f"finra short volume {day}: the answer is not the file ({(lines or [''])[0][:60]!r})")
    data, last = lines[1:-1], lines[-1]
    if not last.isdigit() or int(last) != len(data):
        raise BadFile(f"finra short volume {day}: {len(data)} rows, the last line says {last[:40]!r}")
    if not data:
        raise BadFile(f"finra short volume {day}: a file with no rows")
    stamp = f"{day:%Y%m%d}"
    out: dict[str, dict] = {}
    repeated: set[str] = set()
    for ln in data:
        rec = ln.split("|")
        if len(rec) != len(HEADER) or rec[0] != stamp:
            raise BadFile(f"finra short volume {day}: a row of another day or shape ({ln[:60]!r})")
        symbol = symbol_of(rec[1])
        if not symbol:
            continue
        if symbol in out:
            repeated.add(symbol)
            continue
        try:
            short, exempt, total = (float(v) for v in rec[2:5])
        except ValueError as e:
            raise BadFile(f"finra short volume {day}: a volume is not a number ({ln[:60]!r})") from e
        if not all(math.isfinite(v) and v >= 0 for v in (short, exempt, total)):
            raise BadFile(f"finra short volume {day}: a volume that cannot be one ({ln[:60]!r})")
        out[symbol] = {"session_date": day, "symbol": symbol, "source_symbol": rec[1], "short_volume": short,
                       "short_exempt_volume": exempt, "total_volume": total, "market": rec[5] or None}
    return [r for s, r in out.items() if s not in repeated], sorted(repeated)


def typed(day: date) -> bool:
    return (parquet_dir() / f"date={day.isoformat()}" / "part-0.parquet").exists()


def first_day() -> date | None:
    days = [p.name[:10] for p in raw_dir().iterdir() if p.name.endswith((".txt.gz", ".none"))] if raw_dir().is_dir() else []
    return date.fromisoformat(min(days)) if days else None


def served_parts() -> list[tuple[str, Path]]:
    """The partitions the served table holds: the newest ``SERVED_SESSIONS``."""
    return partitions(parquet_dir(), "date")[-SERVED_SESSIONS:]


class FinraShortVolume:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()       # it serves its own table; no 13F table is built from its rows
    cadence = "daily"
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return common.session_before(calendar.today_ny())

    def _fetch_one(self, ctx: base.RunContext, day: date, pacer: base.Pacer) -> Path | None:
        """The day's raw file, or None when the host holds none; ``BadFile`` for an answer that is not it."""
        r = base.http_get(ctx, PROVIDER, url(day), accept=(403, 404), pacer=pacer)
        if base.is_missing(r):
            return None
        if r.status_code >= 400:
            raise base.SourceError(f"finra short volume {day}: HTTP {r.status_code}", status=r.status_code)
        parse(day, r.content)                        # an answer that is not the whole file is not kept
        raw = raw_path(day)
        base.write_raw_json(base.meta_path(raw), {"day": day.isoformat(), "fetched_at": time.time(),
                                                  "run_id": ctx.run_id, "url": url(day),
                                                  "last_modified": r.headers.get("last-modified")})
        return base.write_raw(raw, r.content)

    def _walk(self, ctx: base.RunContext, days: list[date], as_of: date) -> list[Path]:
        pacer = base.Pacer(PER_MINUTE, clock=ctx.clock, sleep=ctx.sleep)
        old = common.session_before(as_of, RECENT_SESSIONS)
        out, bad, bad_run, absent = [], [], 0, []    # absent: old days without a file, marked at the next file only
        for day in days:
            if raw_path(day).exists():
                if not typed(day):                   # a run that stopped before its Parquet step (#347)
                    out.append(raw_path(day))
                continue
            if none_path(day).exists():
                continue
            retried_issues.tried(ctx, day.isoformat())
            try:
                raw = self._fetch_one(ctx, day, pacer)
            except BadFile as e:
                bad.append(str(e))
                retried_issues.issue(ctx, "bad_file", day.isoformat(), str(e))
                bad_run += 1
                if bad_run >= BAD_RUN:
                    raise
                continue
            bad_run = 0
            if raw is not None:
                out.append(raw)
                self._mark(ctx, absent)
                absent = []
            elif day <= old:
                absent.append(day)
                if len(absent) >= base.MISSING_RUN:
                    raise base.SourceError(f"finra short volume: no file for {len(absent)} sessions in a row from {absent[0]}; "
                                           "the host may be refusing every request, so none is marked absent")
        if bad and not out:
            raise base.SourceError(bad[-1])
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        return out

    @staticmethod
    def _mark(ctx: base.RunContext, days: list[date]) -> None:
        for day in days:
            base.write_raw_json(none_path(day), {"url": url(day), "run_id": ctx.run_id})
        if days:
            ctx.notes.append(f"FINRA has no file for {', '.join(str(d) for d in days)}")

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        first = first_day()
        if first is None:
            days = [as_of] if common.is_session(as_of) else []
        else:
            days = common.sessions(max(first, common.session_before(as_of, DAILY_LOOKBACK)), as_of)
        return self._walk(ctx, days, as_of)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        end = min(end, self.default_as_of())         # a day that is not over is not an absent one
        days = common.sessions(max(start or end, FIRST_DAY), end)
        ctx.notes.append(f"{len(days)} sessions to walk")
        self.to_parquet_all(ctx, self._walk(ctx, days, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in sorted(raws):
            day = date.fromisoformat(raw.name[:10])
            meta = base.read_raw_json(base.meta_path(raw))
            rows, repeated = parse(day, base.read_raw(raw))
            if repeated:
                ctx.issue("symbol_repeated", day.isoformat(), f"more than one row reads as {', '.join(repeated[:20])}: "
                                                              "none of them is kept")
            stamps = {"fetched_at": meta["fetched_at"], "run_id": meta["run_id"]}
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, [{**r, **stamps} for r in rows])
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY symbol",
                                              parquet_dir() / f"date={day.isoformat()}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        return common.keyed_dirty(ctx, self, "date")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = served_parts()
        if parts:
            serving.declare_window(con, TABLE, "session_date", parts[0][0])
        return {TABLE: common.build_keyed(ctx, con, NAME, TABLE, SERVED, parts, "session_date", "session_date, symbol",
                                          NAMING)}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE, ["session_date", "symbol", "ticker"])
        newest = con.execute(f"SELECT max(session_date) FROM {TABLE}").fetchone()[0]
        held = [date.fromisoformat(d) for d, _ in partitions(parquet_dir(), "date")]
        gaps = [d for d in common.sessions(held[0], held[-1]) if d not in set(held) and not none_path(d).exists()] if held else []
        if held:
            ctx.notes.append(f"{len(held)} sessions in Parquet, {held[0]} to {held[-1]}"
                             + (f"; {len(gaps)} between them neither held nor absent, first {gaps[0]}: a backfill asks them"
                                if gaps else ""))
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, TABLE), "added": added, "removed": removed}


DATASET = FinraShortVolume()
