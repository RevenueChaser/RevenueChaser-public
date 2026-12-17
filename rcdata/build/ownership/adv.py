"""``sec/adv``: the SEC's monthly Form ADV adviser files, and each 13F filer's CRD, for our own institution labels
(#1653; avo, 2 Dec 2026, "kendimiz turetelim, zamanla daha iyi hale getiririz").

**The source.** The SEC's "Information About Registered Investment Advisers and Exempt Reporting Advisers" page
(``PAGE_PATH``) links one zip a month for the registered advisers (``ia<date>.zip``, about 17,000 rows) and one for
the exempt reporting advisers (``ia<date>-exempt.zip``, about 7,000), newest first; the file names do not keep one
date format, so the page's order decides. Each holds one CSV (latin-1) with Schedule D 7.B.(1) already summed per
adviser: any and how many hedge, private equity, real estate, securitized, venture, liquidity and other funds, their
gross assets, and 5F(2)(c) regulatory assets. A run asks the page and downloads a file it does not hold yet.

**The join.** A 13F filer names its adviser on its cover page (``CRDNUMBER``, ``SECFILENUMBER``), measured on 4 Dec
2026 as the join for 4,906 of the 5,889 UW filers that map at all (94 more by SEC number, 889 by the ADV file's own
``CIK#``). Neither number is kept by the 13F typing, so this dataset reads them from the raw 13F files already on
disk: the ``COVERPAGE`` and ``SUBMISSION`` members of every 13F data set (``sec/13f_sets_listed``), then the EDGAR
cover page of each filer's newest filing filed after the newest set. No 13F schema change, no extra SEC call.

Parquet: ``parquet/sec/adv/adviser/part-0.parquet`` (``ADVISER``, the newest pair of files) and
``parquet/sec/adv/filer/part-0.parquet`` (``FILER``: each 13F filer's newest CRD and SEC number). No served table:
``ownership/serve`` reads the Parquet for the labels (#1653's second PR), like ``sec/13f_list``.
"""
from __future__ import annotations

import csv
import io
import os
import re
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

import duckdb

from ....core import calendar
from .. import base, dirty
from . import KIND, edgar, sec, sec13f, sec13f_sets

NAME = "sec/adv"
PAGE_PATH = "/data-research/sec-markets-data/information-about-registered-investment-advisers-exempt-reporting-advisers"
PAGE_ENV = "RC_SEC_ADV_URL"
LINK = re.compile(r'href="([^"]*/(ia\d{6,8}(-exempt|-registered)?)\.zip)"', re.I)
LATEST = "latest.json"
#: The ADV columns kept: CSV header to (our name, type). A ``Y`` flag is a boolean, a count or an amount a number.
FLAGS = {"Any Hedge Funds": "hedge", "Any PE Funds": "private_equity", "Any Real Estate Funds": "real_estate",
         "Any Securitized Funds": "securitized", "Any VC Funds": "venture", "Any Liquidity Funds": "liquidity",
         "Any Other Funds": "other_funds"}
NUMBERS = {"Total number of Hedge funds": "n_hedge", "Total number of PE funds": "n_private_equity",
           "Total number of Real Estate funds": "n_real_estate", "Total number of Securitized funds": "n_securitized",
           "Total number of VC funds": "n_venture", "Total number of Other funds": "n_other_funds",
           "Count of Private Funds - 7B(1)": "n_private", "Total Gross Assets of Private Funds": "private_gav",
           "5F(2)(c)": "raum"}
ADVISER = ([("crd", "TEXT"), ("sec_number", "TEXT"), ("cik", "TEXT"), ("firm", "TEXT"), ("exempt", "BOOLEAN"),
            ("adv_filed", "DATE")] + [(c, "BOOLEAN") for c in FLAGS.values()]
           + [(c, "DOUBLE") for c in NUMBERS.values()] + [("file", "TEXT")])
FILER = [("cik", "TEXT"), ("crd", "TEXT"), ("sec_number", "TEXT"), ("filed", "DATE")]


def page_url() -> str:
    return os.getenv(PAGE_ENV) or sec.www_base() + PAGE_PATH


def raw_dir() -> Path:
    return base.dataset_dir("sec/adv", "raw")


def adviser_path() -> Path:
    return base.dataset_dir("sec/adv", "parquet") / "adviser" / "part-0.parquet"


def filer_path() -> Path:
    return base.dataset_dir("sec/adv", "parquet") / "filer" / "part-0.parquet"


def links(html: str, page: str) -> dict[str, tuple[str, str]]:
    """``{"registered": (file, url), "exempt": (file, url)}``: the first (newest) link of each kind on the page."""
    from urllib.parse import urljoin
    out: dict[str, tuple[str, str]] = {}
    for href, stem, suffix in LINK.findall(html):
        kind = "exempt" if suffix.lower() == "-exempt" else "registered"
        out.setdefault(kind, (stem + ".zip", urljoin(page, href)))
    return out


def _id(value: str | None) -> str | None:
    """A CRD, SEC or CIK number as text without its leading zeros; empty is None."""
    value = (value or "").strip()
    return (value.lstrip("0") or "0") if value else None


def _num(value: str | None) -> float | None:
    digits = re.sub(r"[^0-9.]", "", value or "")
    try:
        return float(digits) if digits else None
    except ValueError:
        return None


def read_advisers(path: Path, exempt: bool) -> list[dict]:
    """The rows of one monthly ADV zip in ``ADVISER`` shape; a row with no CRD is left out."""
    rows = []
    with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as f:
        for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1")):
            crd = _id(r.get("Organization CRD#"))
            if not crd:
                continue
            filed = (r.get("Latest ADV Filing Date") or "").strip()
            try:
                filed_day = date(int(filed[6:10]), int(filed[:2]), int(filed[3:5])) if len(filed) >= 10 else None
            except ValueError:
                filed_day = None
            rows.append({"crd": crd, "sec_number": (r.get("SEC#") or "").strip() or None, "cik": _id(r.get("CIK#")),
                         "firm": (r.get("Primary Business Name") or "").strip() or None, "exempt": exempt,
                         "adv_filed": filed_day,
                         **{ours: (r.get(theirs) or "").strip().upper() == "Y" for theirs, ours in FLAGS.items()},
                         **{ours: _num(r.get(theirs)) for theirs, ours in NUMBERS.items()}, "file": path.name})
    return rows


def cover_ids(text: str) -> tuple[str | None, str | None]:
    """``(crd, sec number)`` of the filer itself from an EDGAR 13F submission: the cover page's own ``crdNumber`` and
    ``secFileNumber`` (direct children; the other managers' sit deeper and are not the filer's)."""
    sub = edgar.parse_submission(text)
    primary = next((d for d in sub["docs"] if d["xml"] and "edgarSubmission" in d["xml"][:2000]), None)
    if primary is None:
        return None, None
    try:
        cover = edgar.tree(primary["xml"]).find(".//coverpage")
    except ET.ParseError:
        return None, None
    return _id(edgar.text(cover, "crdnumber")), edgar.text(cover, "secfilenumber")


def filer_links(ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> None:
    """Table ``covers`` (cik, crd, sec_number, filed): one row per 13F filing that names its own CRD or SEC number,
    from every 13F data set's ``COVERPAGE`` and, after the newest set, from the EDGAR cover pages on disk."""
    con.execute("CREATE TABLE covers (cik TEXT, crd TEXT, sec_number TEXT, filed DATE)")
    zips = sorted(sec13f_sets.raw_dir().glob("*_form13f.zip")) if sec13f_sets.raw_dir().exists() else []
    with tempfile.TemporaryDirectory(dir=raw_dir()) as tmp:
        for z in zips:
            sec13f_sets._load(con, z, Path(tmp), z.name, ctx.notes, members=("SUBMISSION", "COVERPAGE"))
            con.execute(f"""INSERT INTO covers
                SELECT coalesce(CAST(TRY_CAST(trim(s.CIK) AS BIGINT) AS VARCHAR), trim(s.CIK)),
                       nullif(ltrim(trim(c.CRDNUMBER), '0'), ''), nullif(trim(c.SECFILENUMBER), ''),
                       {sec13f_sets._day('s.FILING_DATE')}
                FROM z_submission s JOIN z_coverpage c ON trim(c.ACCESSION_NUMBER) = trim(s.ACCESSION_NUMBER)
                WHERE nullif(trim(c.CRDNUMBER), '') IS NOT NULL OR nullif(trim(c.SECFILENUMBER), '') IS NOT NULL""")
            con.execute("DROP TABLE z_submission; DROP TABLE z_coverpage")
    after = con.execute("SELECT max(filed) FROM covers").fetchone()[0]
    filings = sec13f.DATASET.parquet_dir() / "filings"
    if not filings.exists():
        return
    newest = con.execute(f"""SELECT cik, arg_max(accession, filed), arg_max(index_day, filed), max(filed)
        FROM read_parquet({base.sql_path(filings / '*' / '*.parquet')}, hive_partitioning = false)
        WHERE origin = ? AND (? IS NULL OR filed > ?) GROUP BY cik""", [sec13f.ORIGIN, after, after]).fetchall()
    rows = []
    for cik, accession, day, filed in newest:
        path = sec13f.DATASET.filing_path(day, accession)
        if not path.exists():
            continue
        crd, sec_number = cover_ids(base.read_raw(path).decode("utf-8", errors="replace"))
        if crd or sec_number:
            rows.append({"cik": cik, "crd": crd, "sec_number": sec_number, "filed": filed})
    base.rows_table(con, "_xml", FILER, rows)
    con.execute("INSERT INTO covers SELECT * FROM _xml")
    ctx.notes.append(f"adv: {len(zips)} 13F data set(s) and {len(rows)} EDGAR cover page(s) read for filer CRDs")


class SecAdv:
    name = NAME
    kind = KIND
    providers = (sec.PROVIDER,)
    tables: tuple[str, ...] = ()
    # Read by ``ownership/serve`` for the institution labels (#1653), never for a served row of its own.
    feeds: tuple[str, ...] = ()
    cadence = "quarterly"
    backfill_needs_from = False
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        pacer = sec.Pacer(ctx)
        page = page_url()
        listed = links(sec.get(ctx, pacer, page).text, page)
        if set(listed) != {"registered", "exempt"}:
            raise base.SourceError(f"Form ADV: {page} links no ia<date>.zip pair (its shape changed?)")
        new = []
        for kind, (name, url) in listed.items():
            path = raw_dir() / name
            if path.exists():
                continue
            body = sec.get(ctx, pacer, url).content
            if not body.startswith(b"PK"):
                raise base.SourceError(f"Form ADV {name}: {url} is not a zip, not kept")
            new.append(base.write_raw(path, body))
        latest = base.write_raw_json(raw_dir() / LATEST, {k: v[0] for k, v in listed.items()})
        ctx.pending[NAME] = new
        ctx.notes.append(f"Form ADV: {listed['registered'][0]} and {listed['exempt'][0]}, {len(new)} new")
        return [latest] if new else []

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        self.to_parquet_all(ctx, self.fetch(ctx, end) or [raw_dir() / LATEST])

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        """Both files, written again whole: the newest adviser pair, and every 13F filer's newest CRD."""
        latest = raw_dir() / LATEST
        if not latest.exists():
            return []
        pair = base.read_raw_json(latest)
        rows = (read_advisers(raw_dir() / pair["registered"], exempt=False)
                + read_advisers(raw_dir() / pair["exempt"], exempt=True))
        con = base.scratch_con()
        try:
            base.rows_table(con, "advisers", ADVISER, rows)
            # A CRD in both files (an adviser that moved between them) keeps its registered row.
            out = [base.write_parquet(con, "SELECT * FROM advisers QUALIFY row_number() OVER (PARTITION BY crd "
                                           "ORDER BY exempt, adv_filed DESC NULLS LAST) = 1 ORDER BY crd",
                                      adviser_path())]
            filer_links(ctx, con)
            out.append(base.write_parquet(con, """
                SELECT cik, arg_max(crd, filed) FILTER (WHERE crd IS NOT NULL) AS crd,
                       arg_max(sec_number, filed) FILTER (WHERE sec_number IS NOT NULL) AS sec_number,
                       max(filed) AS filed
                FROM covers WHERE cik IS NOT NULL GROUP BY cik ORDER BY cik""", filer_path()))
            return out
        finally:
            con.close()

    def dirty(self, ctx: base.RunContext):
        return dirty.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        advisers = filers = 0
        if adviser_path().exists() and filer_path().exists():
            scratch = base.scratch_con()
            advisers = scratch.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(adviser_path())})").fetchone()[0]
            filers = scratch.execute(f"SELECT count(*) FROM read_parquet({base.sql_path(filer_path())})").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if ctx.pending.get(NAME) else "unchanged",
                "source_as_of": (ctx.as_of or self.default_as_of()).isoformat(), "rows": advisers,
                "note": f"{advisers} advisers, {filers} 13F filers with a CRD or SEC number"}


DATASET = SecAdv()
