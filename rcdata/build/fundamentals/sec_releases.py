"""``sec/earnings_releases``: when every company released its results, the ones that left the market included (#3449).

An 8-K with item 2.02 ("Results of Operations and Financial Condition") is a results release, and EDGAR's acceptance time
is the second it was public there. ``sec/filings`` reads one filing list per company of ours; the SEC also publishes all
of them in one file, ``submissions.zip``, for every filer it ever had (measured 31 Dec 2026: 1.58 GB). This dataset
keeps the item 2.02 rows of that file. Item 2.02 exists since 23 August 2004; an older release has none.

**Not the same as the release's own second.** A company often sends its press release to the wire some minutes before
the 8-K, and may file the 8-K hours later: ``accepted_at`` is the latest moment the results were public.

The zip holds ``CIK<10 digits>.json`` (a company, its newest filings) and ``CIK<10 digits>-submissions-<n>.json`` (the
older ones, columns only). It is streamed to a temporary file beside the raw folder, read once and deleted; the kept rows
are the raw file. A list shorter than ``MIN_SHARE`` of the last stored one is refused. **One download a New York day**, also
after a failure: a failed check is due on every pass, and the file is 1.58 GB. ``<as-of>.asked`` says it was asked.

Raw: ``raw/sec/earnings_releases/<as-of>.json.gz``. Parquet: ``parquet/sec/earnings_releases/date=<as-of>/part-0.parquet``,
the whole list of that day; a build reads the newest. Staging: ``stg_sec_releases``. Served: ``earnings_release``
(``tables.py``), with the releases ``sec/filings`` has read since.
"""
from __future__ import annotations

import json
import re
import time
import zipfile
import zlib
from datetime import date, datetime
from pathlib import Path

import duckdb

from ....core import calendar
from ... import serving
from .. import base
from .. import dirty as dirty_set
from ..ownership.common import stream_zip
from . import KIND, common, filings

NAME = "sec/earnings_releases"
PROVIDER = "sec"
STAGING = "stg_sec_releases"
PATH = "/Archives/edgar/daily-index/bulkdata/submissions.zip"
FORMS = ("8-K", "8-K/A")
MIN_SHARE = 1 - serving.MAX_SHRINK      # a shorter list would be stored, then hold the swap of the whole file
#: The fields of a kept row, in the raw file's order.
FIELDS = ("cik", "accession", "form", "filing_date", "report_date", "accepted_at")
SCHEMA = [("cik", "TEXT"), ("company_name", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("filing_date", "DATE"),
          ("report_date", "DATE"), ("accepted_at", "TIMESTAMP"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
          ("run_id", "TEXT")]
_MEMBER = re.compile(r"CIK(\d{10})(-submissions-\d+)?\.json")


def raw_path(as_of: date | str) -> Path:
    return common.raw_dir(NAME) / f"{as_of}.json.gz"


def _iso(value) -> str | None:
    return None if value is None else value.isoformat()


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def releases(cik: str, body: dict) -> list[list]:
    """The item 2.02 rows of one member of the zip, each in ``FIELDS``' order."""
    if "filings" not in body:
        body = {"filings": {"recent": body}}            # an older page holds the columns only
    return [[f["cik"], f["accession"], f["form"], _iso(f["filing_date"]), _iso(_date(f["report_date"])),
             _iso(f["accepted_at"])]
            for f in filings.parse(cik, body)
            if f["form"] in FORMS and filings._ITEM_2_02.search(f["items"] or "")]


def read_zip(path: Path) -> dict:
    """``{rows, names, companies}`` of the bulk file: its releases, their companies' names, and how many filers it has.
    A member is parsed only when it names the item: most of the 1.58 GB are people and funds."""
    rows, names, companies = {}, {}, 0
    with zipfile.ZipFile(path) as z:
        mains = {}
        for info in z.infolist():
            m = _MEMBER.fullmatch(info.filename)
            if not m:
                continue
            cik = str(int(m[1]))
            if not m[2]:
                companies += 1
                mains[cik] = info.filename
            data = z.read(info)
            if b"2.02" not in data:
                continue
            body = json.loads(data)
            for row in releases(cik, body):
                rows[row[0], row[1]] = row              # a filing on two pages is one row
            if body.get("name"):
                names[cik] = str(body["name"])
        for cik in {cik for cik, _ in rows} - set(names):
            if cik in mains:
                names[cik] = json.loads(z.read(mains[cik])).get("name")
    kept = {cik for cik, _ in rows}
    return {"rows": [rows[k] for k in sorted(rows)], "names": {c: n for c, n in names.items() if c in kept},
            "companies": companies}


def _partitions() -> list[Path]:
    return sorted(common.parquet_dir(NAME).glob("date=*/part-0.parquet"))


class EarningsReleases:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_release",)
    cadence = "monthly"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        raw = raw_path(as_of)
        if raw.exists():
            return [raw]
        raw.parent.mkdir(parents=True, exist_ok=True)
        tmp, asked = raw.parent / f".{as_of}.zip.part", raw.parent / f"{as_of}.asked"
        if asked.exists():
            raise base.SourceError(f"sec submissions.zip was asked on {as_of} and failed: again on the next New York day "
                                   f"(to ask today, remove {asked.name} beside the raw files)")
        ctx.check_cap(PROVIDER)                      # a pause or a reached cap sends nothing, so it is not a try
        for left in raw.parent.glob(".*.zip.part"):  # a killed run's download, up to 1.58 GB
            left.unlink()
        base.write_raw_json(asked, {"run_id": ctx.run_id, "asked_at": time.time()})
        try:
            common.sec_spacing(ctx).wait()
            modified = stream_zip(ctx, PROVIDER, common.sec_www() + PATH, tmp, "sec submissions.zip")
            size = tmp.stat().st_size
            found = read_zip(tmp)
        except (zipfile.BadZipFile, zlib.error, ValueError, AttributeError, TypeError) as e:
            raise base.SourceError(f"sec submissions.zip: {type(e).__name__}: {e}") from e
        finally:
            tmp.unlink(missing_ok=True)
        ctx.notes.append(f"sec submissions.zip: {size / 1e9:.2f} GB, {found['companies']:,} filers, "
                         f"{len(found['rows']):,} releases of {len(found['names']):,} companies")
        out = base.write_raw_json(raw, {"as_of": as_of.isoformat(), "last_modified": modified, "fields": FIELDS,
                                        "fetched_at": time.time(), "run_id": ctx.run_id, **found})
        asked.unlink()
        return [out]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The file always holds every filing there is: a backfill is one read of it.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            doc = base.read_raw_json(raw)
            day = doc["as_of"]
            stamps = {"source_as_of": date.fromisoformat(day), "fetched_at": doc["fetched_at"], "run_id": doc["run_id"]}
            rows = [{**dict(zip(FIELDS, r)), "company_name": doc["names"].get(r[0]), "filing_date": _date(r[3]),
                     "report_date": _date(r[4]), "accepted_at": datetime.fromisoformat(r[5]) if r[5] else None, **stamps}
                    for r in doc["rows"]]
            con = base.scratch_con()
            try:
                last = [p for p in _partitions() if p.parent.name[len("date="):] < day][-1:]
                held = con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(last[0])})").fetchone()[0] if last else 0
                if not rows or len(rows) < MIN_SHARE * held:
                    raise base.SourceError(f"sec earnings releases {day}: {len(rows):,} rows against {held:,} of the last "
                                           "stored list: not stored")
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY cik, filing_date, accession",
                                              common.parquet_dir(NAME) / f"date={day}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Not partitioned by company: reloaded whole by every build, on the live copy too."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        newest = _partitions()[-1:]
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME),
                          f"{newest[0].parent.name}/part-0.parquet" if newest else "date=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "accession", "accepted_at", "source"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM earnings_release", "earnings_release",
                                             cols)
        rows, companies, left, no_time = con.execute("""
            SELECT count(*), count(DISTINCT cik), count(DISTINCT cik) FILTER (WHERE ticker IS NULL),
                   count(*) FILTER (WHERE accepted_at IS NULL) FROM earnings_release""").fetchone()
        ctx.notes.append(f"{rows:,} releases of {companies:,} companies, {left:,} of them not on our list; "
                         f"{no_time:,} without a time")
        as_of = con.execute(f"SELECT max(source_as_of) FROM {STAGING}").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(), "rows": rows,
                "added": added, "removed": removed}


DATASET = EarningsReleases()
