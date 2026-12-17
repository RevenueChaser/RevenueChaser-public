"""``gleif/lei``: the legal entity behind an ISIN, from GLEIF's free, keyless and CC0 files (#1596; avo 4 Dec 2026,
"K1 A").

Three files, all bulk, no per-row API call:

- the **ISIN-LEI map** (``GET MAPPING_URL`` answers JSON naming the newest ``isin-lei-<stamp>.zip``; about 33 MB,
  9.5M rows ``LEI,ISIN``), published daily;
- the **Level 1 golden copy** (``GET GOLDEN_URL`` names the newest ``...-lei2-golden-copy.csv.zip``; about 513 MB,
  3.5M LEIs, 5 GB unpacked), published three times a day;
- the **Relationship Record golden copy** (the same ``GOLDEN_URL`` answer names the newest
  ``...-rr-golden-copy.csv.zip``: each child LEI's parent LEI, relationship type and status, and first period's
  start date), published alongside Level 1.

A weekly run asks all and downloads a file it does not hold yet, streamed to raw (``raw/gleif/lei/<file name>``)
through ``.tmp`` and a rename. The Parquet keeps the ISIN map whole and, of Level 1, only the LEIs the map names
(every one of them has a Level 1 record, measured 4 Dec 2026), read from the zip as a stream so the 5 GB CSV is
never unpacked: ``parquet/gleif/lei/date=<golden copy day>/part-0.parquet``, one row per ISIN. The same partition
holds ``parent.parquet`` (#1925): every row of the Relationship Record kept as ``child_lei``, ``parent_lei``,
``relationship_type``, ``relationship_status``, ``registration_status`` and the first relationship period's
``start_date``, so a debt holding of a financing subsidiary can be named through its listed parent.

Served: ``gleif_isin_lei`` in ``ownership.duckdb``, the newest partition only (a snapshot, not a history). The
``parent.parquet`` side file is read by ``sec/nport``'s debt table (``Nport._debt_holding``).

**What it is for, and what it is not** (Spine's measure of 4 Dec 2026, #1596). The LEI is a grouping key: one
issuer across the filers' spellings. GLEIF names **today's** entity of an ISIN, so for a CUSIP that changed hands
it names the new holder (``29476L107``: Equity Residential in the 13F rows, VIVMARK RESIDENTIAL in GLEIF), and the
legal name is only safe where the CUSIP's period is current. A reader keeps the filing's own issuer name on screen
and never lets GLEIF's overwrite it. This dataset serves the map; using it in the 13F and N-PORT tables is its
own PR.
"""
from __future__ import annotations

import csv
import io
import os
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path

import duckdb
import httpx

from ....core import calendar
from .. import base
from ..spine.stage import partitions
from . import KIND, common

NAME = "gleif/lei"
TABLE = "gleif_isin_lei"
PROVIDER = "gleif"
MAPPING_URL = "https://mapping.gleif.org/api/v2/isin-lei"
GOLDEN_URL = "https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest"
CHUNK = 1 << 20
META_SUFFIX = ".meta.json"
# The Level 1 columns kept, CSV header to our name.
LEVEL1 = {"LEI": "lei", "Entity.LegalName": "legal_name", "Entity.EntityStatus": "entity_status",
          "Registration.RegistrationStatus": "registration_status", "Entity.LegalAddress.Country": "country",
          "Entity.EntityCategory": "category"}
SCHEMA = [("isin", "TEXT"), ("lei", "TEXT"), ("legal_name", "TEXT"), ("entity_status", "TEXT"),
          ("registration_status", "TEXT"), ("country", "TEXT"), ("category", "TEXT"), ("date", "DATE"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA + [("source", "TEXT")]
# The Relationship Record's periods (#1925): ``start_date`` is the first RELATIONSHIP_PERIOD's start among them.
RR_PERIODS = 5


def raw_dir() -> Path:
    return base.dataset_dir("gleif/lei", "raw")


def parquet_dir() -> Path:
    return base.dataset_dir("gleif/lei", "parquet")


def _meta(raw: Path) -> Path:
    return raw.with_name(raw.name + META_SUFFIX)


def isin_url(answer: dict) -> tuple[str, str]:
    """``(file name, url)`` of the newest ISIN-LEI file in the mapping API's answer."""
    newest = answer["data"][0]["attributes"]
    return newest["fileName"], newest["downloadLink"]


def golden_url(answer: dict) -> tuple[str, str, str]:
    """``(file name, url, publish day)`` of the newest Level 1 CSV in the golden-copy API's answer."""
    lei2 = answer["data"]["lei2"]
    url = lei2["full_file"]["csv"]["url"]
    return url.rsplit("/", 1)[1], url, str(lei2["publish_date"])[:10]


def rr_url(answer: dict) -> tuple[str, str]:
    """``(file name, url)`` of the newest Relationship Record CSV in the golden-copy API's answer (#1925)."""
    rr = answer["data"]["rr"]
    url = rr["full_file"]["csv"]["url"]
    return url.rsplit("/", 1)[1], url


def _rr_select(csv_path: Path) -> str:
    """The SELECT typing the unpacked Relationship Record CSV into ``parent.parquet``'s rows (#1925): every row, the
    LEIs and statuses upper-cased, ``start_date`` the first RELATIONSHIP_PERIOD's start date of the periods the
    header has (GLEIF stamps like ``2012-11-29T00:00:00.000Z``), else NULL."""
    with open(csv_path, newline="", encoding="utf-8") as f:
        head = set(next(csv.reader(f), []))
    need = {"Relationship.StartNode.NodeID", "Relationship.EndNode.NodeID", "Relationship.RelationshipType",
            "Relationship.RelationshipStatus", "Relationship.Period.1.startDate", "Relationship.Period.1.periodType"}
    if not need <= head:
        # a start date that fails open would let today's parents name every quarter (Fable r2 F6)
        raise base.SourceError(f"gleif rr: the CSV lacks {', '.join(sorted(need - head))} (its shape changed?)")
    starts = [f"WHEN \"Relationship.Period.{n}.periodType\" = 'RELATIONSHIP_PERIOD' "
              f"THEN try_cast(left(\"Relationship.Period.{n}.startDate\", 10) AS DATE)"
              for n in range(1, RR_PERIODS + 1)
              if {f"Relationship.Period.{n}.periodType", f"Relationship.Period.{n}.startDate"} <= head]
    start = f"CASE {' '.join(starts)} END" if starts else "NULL::DATE"
    return f"""SELECT upper(trim("Relationship.StartNode.NodeID")) AS child_lei,
                      upper(trim("Relationship.EndNode.NodeID")) AS parent_lei,
                      upper(trim("Relationship.RelationshipType")) AS relationship_type,
                      upper(trim("Relationship.RelationshipStatus")) AS relationship_status,
                      upper(trim("Registration.RegistrationStatus")) AS registration_status,
                      {start} AS start_date
               FROM read_csv({base.sql_path(csv_path)}, header = true, all_varchar = true)"""


def read_level1(path: Path, wanted: set[str]) -> dict[str, dict]:
    """``{lei: {legal_name, ...}}`` of the ``wanted`` LEIs, streamed from the golden-copy zip (never unpacked)."""
    out: dict[str, dict] = {}
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as f:
        rows = csv.reader(io.TextIOWrapper(f, encoding="utf-8"))
        head = next(rows)
        at = {ours: head.index(theirs) for theirs, ours in LEVEL1.items()}
        for r in rows:
            lei = r[at["lei"]].strip().upper() if len(r) > at["lei"] else ""
            if lei in wanted:
                out[lei] = {k: (r[i].strip() or None) for k, i in at.items() if k != "lei"}
    return out


class GleifLei:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()
    cadence = "weekly"
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _download(self, ctx: base.RunContext, name: str, url: str) -> Path | None:
        """Stream ``url`` to ``raw/gleif/lei/<name>`` through ``.tmp``; None when that file is already held. An
        answer that is not a zip is refused and not kept. shortcut: one attempt, no retry ladder (``http_get``
        holds a body in memory, 513 MB here); the next weekly run asks again, since nothing is kept."""
        path = raw_dir() / name
        if path.exists():
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        ctx.check_cap(PROVIDER)
        ctx.count(PROVIDER, calls=1, logged=True)
        started = time.monotonic()
        try:
            with ctx.http.stream("GET", url) as r:
                base._log_http(ctx, PROVIDER, "GET", url, f"HTTP {r.status_code}", started)
                if r.status_code >= 400:
                    ctx.count(PROVIDER, failures=1, logged=True)
                    raise base.SourceError(f"gleif {name}: HTTP {r.status_code}", status=r.status_code)
                with open(tmp, "wb") as f:
                    for chunk in r.iter_bytes(CHUNK):
                        f.write(chunk)
        except httpx.HTTPError as e:
            base._log_http(ctx, PROVIDER, "GET", url, type(e).__name__, started)
            ctx.count(PROVIDER, failures=1, logged=True)
            tmp.unlink(missing_ok=True)
            raise base.SourceError(f"gleif {name}: {type(e).__name__}", transport=True) from e
        if not zipfile.is_zipfile(tmp):
            size = tmp.stat().st_size
            tmp.unlink()
            raise base.SourceError(f"gleif {name}: the answer is not a zip ({size} bytes)")
        base.write_raw_json(_meta(path), {"url": url, "fetched_at": time.time(), "run_id": ctx.run_id,
                                          "bytes": tmp.stat().st_size})
        os.replace(tmp, path)
        return path

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        isin_name, i_url = isin_url(base.http_get(ctx, PROVIDER, MAPPING_URL).json())
        answer = base.http_get(ctx, PROVIDER, GOLDEN_URL).json()
        gold_name, g_url, day = golden_url(answer)
        rr_name, rr_u = rr_url(answer)
        got = [p for p in (self._download(ctx, isin_name, i_url), self._download(ctx, gold_name, g_url),
                           self._download(ctx, rr_name, rr_u)) if p]
        if not got:
            ctx.notes.append(f"gleif: {isin_name}, {gold_name} and {rr_name} are held already")
            return []
        pair = raw_dir() / f"{day}.pair.json"
        base.write_raw_json(pair, {"isin": isin_name, "golden": gold_name, "rr": rr_name, "day": day})
        return [pair]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for pair in sorted(raws):
            p = base.read_raw_json(pair)
            isin_zip, gold_zip = raw_dir() / p["isin"], raw_dir() / p["golden"]
            fetched = base.read_raw_json(_meta(gold_zip)) if _meta(gold_zip).exists() else {}
            day = date.fromisoformat(p["day"])
            con = base.scratch_con()
            try:
                # The 9.5M-row ISIN CSV is unpacked beside the raw file and read by DuckDB, never held in Python.
                with tempfile.TemporaryDirectory(dir=raw_dir()) as tmp, zipfile.ZipFile(isin_zip) as z:
                    csv_path = Path(z.extract(z.namelist()[0], tmp))
                    con.execute(f"CREATE TEMP TABLE _isin AS SELECT DISTINCT upper(trim(ISIN)) AS isin, "
                                f"upper(trim(LEI)) AS lei FROM read_csv({base.sql_path(csv_path)}, header = true, "
                                f"all_varchar = true) WHERE ISIN IS NOT NULL AND LEI IS NOT NULL")
                leis = {r[0] for r in con.execute("SELECT DISTINCT lei FROM _isin").fetchall()}
                level1 = read_level1(gold_zip, leis)
                base.rows_table(con, "_l1", [("lei", "TEXT")] + [(c, "TEXT") for c in list(LEVEL1.values())[1:]],
                                [{"lei": k, **v} for k, v in level1.items()])
                n = con.execute("SELECT count(*) FROM _isin").fetchone()[0]
                ctx.notes.append(f"gleif {day}: {n:,} ISINs, {len(leis):,} LEIs, "
                                 f"{len(level1):,} with a Level 1 record")
                run = {"date": day, "fetched_at": fetched.get("fetched_at"), "run_id": fetched.get("run_id")}
                base.rows_table(con, "_run", [("date", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")], [run])
                out.append(base.write_parquet(con, """
                    SELECT i.isin, i.lei, l.legal_name, l.entity_status, l.registration_status, l.country, l.category,
                           r.date, r.fetched_at, r.run_id
                    FROM _isin i LEFT JOIN _l1 l USING (lei) CROSS JOIN _run r ORDER BY i.isin""",
                    parquet_dir() / f"date={day}" / "part-0.parquet"))
                # #1925: the issuer's parent LEI; an old pair without an attached RR file writes none
                if p.get("rr"):
                    # unpacked beside the raw file and read by DuckDB, as the ISIN CSV is
                    with tempfile.TemporaryDirectory(dir=raw_dir()) as tmp, zipfile.ZipFile(raw_dir() / p["rr"]) as z:
                        rr_csv = Path(z.extract(z.namelist()[0], tmp))
                        out.append(base.write_parquet(con, _rr_select(rr_csv),
                                                      parquet_dir() / f"date={day}" / "parent.parquet"))
                    if out[-1].exists():                              # not in a raw-only run
                        n_rr = con.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(out[-1])})").fetchone()[0]
                        ctx.notes.append(f"gleif {day}: {n_rr:,} relationship records")
            finally:
                con.close()
        return out

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        return common.keyed_dirty(ctx, self, "date")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        # A snapshot: only the newest partition is served; an older one's rows go (``build_keyed``'s gone key).
        parts = partitions(parquet_dir(), "date")[-1:]
        return {TABLE: common.build_keyed(ctx, con, NAME, TABLE, SERVED, parts, "date", "isin")}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE, ["isin", "lei", "legal_name", "date"])
        newest = con.execute(f"SELECT max(date) FROM {TABLE}").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, TABLE), "added": added, "removed": removed}


DATASET = GleifLei()
