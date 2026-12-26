"""``sec/13f_list``: the SEC's Official List of Section 13(f) Securities, one text file per quarter (#926).

The list names the securities a 13F filer reports for a quarter; a CUSIP a filer reports that is not on it is a typo,
a stale CUSIP or a security that does not belong in a 13F. Nothing is dropped for it (avo, 16 Nov 2026: the plan's
"mark first"): ``ownership/serve`` counts, per 13F period, the CUSIPs and dollars not on that quarter's list as a
``cusip_not_listed`` build issue, the Data/Health card's.

The page (``PAGE_PATH``) links a PDF for every quarter since 1996 and a text file since 2020q1 (some named
``-txt.txt``); only the text files are read. Each held quarter is not asked again, so a run after the first asks the
page and the new quarter only. It asks weekly: ``serve`` needs a quarter's list to tell a share that became reportable
from a buy (#2664), and the SEC has no fixed day for it. A list equal to an earlier quarter's is not that quarter's
(2025q3 was held as a copy of 2025q1, found 23 Dec 2026): it is not kept, and a held one is asked again each run and
replaced once the answer differs. Fixed width: the CUSIP in columns 1-9, ``*`` in column 10 when options on it are
listed too, the issuer in 11-40, the class in 41-60; a row marked ``*D*`` was deleted from the list and is not on it.

Raw: ``raw/sec/13f_list/<yyyy>q<n>.txt``. Parquet: ``parquet/sec/13f_list/part-0.parquet`` (``quarter``, ``cusip``,
``has_options``, ``issuer``, ``description``), every held quarter, written again whole. No served table: ``serve``
reads the Parquet, so the list costs no serving schema bump.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base, dirty
from . import KIND, sec

NAME = "sec/13f_list"
PAGE_PATH = "/rules-regulations/staff-guidance/official-list-section-13f-securities"
PAGE_ENV = "RC_SEC_13F_LIST_URL"
LINK = re.compile(r'href="([^"]*/13flist(\d{4}q[1-4])(?:-txt)?\.txt)"', re.I)
HELD = re.compile(r"\d{4}q[1-4]")
ROW = re.compile(rb"^[0-9A-Z]{9}[ *]")
SCHEMA = [("quarter", "TEXT"), ("cusip", "TEXT"), ("has_options", "BOOLEAN"), ("issuer", "TEXT"),
          ("description", "TEXT")]


def page_url() -> str:
    return os.getenv(PAGE_ENV) or sec.www_base() + PAGE_PATH


def raw_dir() -> Path:
    return base.raw_root() / "sec" / "13f_list"


def parquet_path() -> Path:
    return base.parquet_root() / "sec" / "13f_list" / "part-0.parquet"


def held() -> list[Path]:
    """The raw lists held, oldest quarter first; a file whose name is no quarter is none of them."""
    return sorted(p for p in raw_dir().glob("*.txt") if HELD.fullmatch(p.stem))


def arrived_after(mtime: float) -> list[date]:
    """The quarter ends of the held lists whose raw file is newer than ``mtime``."""
    out = []
    for path in held():
        if path.stat().st_mtime > mtime:
            year, q = int(path.stem[:4]), int(path.stem[5])
            out.append(date(year + q // 4, 3 * q % 12 + 1, 1) - timedelta(days=1))
    return out


def links(html: str, page: str) -> dict[str, str]:
    """``{quarter: absolute URL}`` of the text files the page links (the first link of a quarter wins)."""
    return sec.links(html, page, LINK, lambda m: m[2].lower())


def parse(quarter: str, body: bytes) -> list[dict]:
    """The rows of one quarter's list still on it (a ``*D*`` row was deleted)."""
    rows = []
    for line in body.splitlines():
        if not ROW.match(line) or b"*D*" in line:
            continue
        text = line.decode("latin-1")
        rows.append({"quarter": quarter, "cusip": text[:9], "has_options": text[9] == "*",
                     "issuer": text[10:40].strip() or None, "description": text[40:60].strip() or None})
    return rows


class Sec13fList:
    name = NAME
    kind = KIND
    providers = (sec.PROVIDER,)
    tables: tuple[str, ...] = ()
    # ``ownership/serve`` reads the Parquet itself (the ``cusip_not_listed`` issue and ``_reportable``, #2664).
    feeds: tuple[str, ...] = ()
    cadence = "weekly"            # a late list leaves false buys on screen (#2664)
    backfill_needs_from = False
    starts_by_hand = True             # the first run asks 27 files: the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        pacer = sec.Pacer(ctx)
        page = page_url()
        listed = links(sec.get(ctx, pacer, page).text, page)
        if not listed:
            raise base.SourceError(f"13(f) list: {page} links no 13flist<yyyy>q<n>.txt (its shape changed?)")
        out, earlier = [], {}                       # earlier: the hash of each list before this one, and its quarter
        for quarter, url in sorted(listed.items()):
            path = raw_dir() / f"{quarter}.txt"
            copy = hashlib.sha256(base.read_raw(path)).digest() if path.exists() else None
            if copy and earlier.setdefault(copy, quarter) == quarter:
                continue
            try:
                body = sec.get(ctx, pacer, url).content
                if not any(ROW.match(line) for line in body.splitlines()[:20]):
                    raise base.SourceError(f"13(f) list {quarter}: {url} is not the fixed-width list, not kept")
            except base.SourceError as e:
                # A dead link of a held copy or of an older quarter does not keep the newer lists out; one of the
                # newest quarter, a refusal or an outage stops the run.
                if (copy is None and quarter == max(listed)) or isinstance(e, base.CapReached) or e.transport \
                        or e.status not in (None, 404):
                    raise
                what = "the held copy stays" if copy else f"{quarter} is missing"
                ctx.notes.append(f"{what}, asked again next run: {e}")
                continue
            same = earlier.setdefault(hashlib.sha256(body).digest(), quarter)
            if same != quarter:
                ctx.notes.append(f"13(f) list {quarter}: {url} is the list of {same}, not kept; asked again next run")
                continue
            out.append(base.write_raw(path, body))
        ctx.pending[NAME] = out
        ctx.notes.append(f"13(f) list: {len(listed)} quarter(s) listed, {len(out)} new")
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The page lists every quarter: a backfill is one run. It types the held lists again too (a new ``parse``).
        self.to_parquet_all(ctx, self.fetch(ctx, end), again=True)

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path], again: bool = False) -> list[Path]:
        """One file of every held quarter, written again whole (some 25,000 rows a quarter); left alone when no quarter
        is newer than it (but for ``again``), because a rewritten file makes ``serve`` derive the newest quarter
        again."""
        paths = held()
        if not paths:
            return []
        if not again and parquet_path().exists() and (
                max(p.stat().st_mtime_ns for p in paths) < parquet_path().stat().st_mtime_ns):
            return []
        rows = [r for path in paths for r in parse(path.stem, base.read_raw(path))]
        con = base.scratch_con()
        try:
            base.rows_table(con, "rows", SCHEMA, rows)
            return [base.write_parquet(con, "SELECT * FROM rows ORDER BY quarter, cusip", parquet_path())]
        finally:
            con.close()

    def dirty(self, ctx: base.RunContext):
        return dirty.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        rows = quarters = 0
        if parquet_path().exists():
            rows, quarters = base.scratch_con().execute(
                f"SELECT count(*), count(DISTINCT quarter) FROM read_parquet({base.sql_path(parquet_path())})"
            ).fetchone()
        return {"dataset": NAME, "result": "changed" if ctx.pending.get(NAME) else "unchanged",
                "source_as_of": (ctx.as_of or self.default_as_of()).isoformat(), "rows": rows,
                "note": f"{quarters} quarter(s) held"}


DATASET = Sec13fList()
