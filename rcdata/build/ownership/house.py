"""``house/ptr``: the stock trades members of the House report, one row per transaction of a Periodic Transaction
Report (PTR), from the House Clerk (G1 of #1435, #1616).

``GET <BASE>/financial-pdfs/<year>FD.zip``: the year's index of every financial disclosure, no key. The zip holds
``<year>FD.txt``, tab-separated ``Prefix, Last, First, Suffix, FilingType, StateDst, Year, FilingDate, DocID``
(measured 29 Nov 2026: 1,880 rows for 2026, 483 of them PTRs, ``FilingType = P``). ``GET
<BASE>/ptr-pdfs/<year>/<DocID>.pdf``: one PTR. A DocID starting with 8 or 9 is a paper filing scanned to an image
(58 of the 483): it is listed with status ``paper`` and never asked. A PDF not published yet answers 404 and is
asked again on the next run.

The PDF's text comes from ``pdftotext -layout`` (poppler-utils), so no Python PDF library is needed. The
transaction parser is adapted from anabolic-capital/congress-trades (``congress_trades.py`` at ``4800335``,
``parse_house_ptr``; MIT, Copyright (c) 2026 Anabolic Capital; ``THIRD-PARTY-NOTICES.md``): its regexes read the
same table once the layout's runs of blanks are collapsed to one.

A run reads the index of the as-of year (and of the year before in January, whose late filings it still lists) and
asks the PTRs not yet stored, at most ``MAX_PDFS`` a run; the rest waits for the run it asks for the same day. A
backfill reads each year of its range with no such limit, and types every one of them again from raw. The Clerk
publishes no request limit: ``PER_MINUTE`` is politeness. 5 U.S.C. §13107 forbids commercial use of these reports
(news media excepted).

Raw: ``raw/house/ptr/<year>FD.zip`` and ``raw/house/ptr/<year>/<DocID>.pdf``, each with a ``.meta.json``. Parquet:
``parquet/house/ptr/year=<year>/part-0.parquet``, typed again whole from the year's raw files. Served: ``house_ptr``,
a row per transaction (``status = ok``, ``line`` its place on the report), or one row for a report with none
(``paper``, ``no_text``, ``no_transaction``, ``missing``); the ticker the report writes named by the spine on the
transaction's day.
"""
from __future__ import annotations

import csv
import io
import re
import subprocess
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

import duckdb

from ....core import calendar
from .. import base
from ..spine.stage import partitions
from . import KIND, common

NAME = "house/ptr"
TABLE = "house_ptr"
PROVIDER = "house"
BASE = "https://disclosures-clerk.house.gov/public_disc"
INDEX_PATH = "/financial-pdfs/{year}FD.zip"
PDF_PATH = "/ptr-pdfs/{year}/{doc_id}.pdf"
PER_MINUTE = 30          # politeness: the Clerk publishes no limit
MAX_PDFS = 150           # a daily run's share; a backfill has none
META_SUFFIX = ".meta.json"
SCHEMA = [("doc_id", "TEXT"), ("year", "INTEGER"), ("filer_name", "TEXT"), ("state_district", "TEXT"),
          ("filing_date", "DATE"), ("status", "TEXT"), ("line", "INTEGER"), ("owner", "TEXT"),
          ("asset_name", "TEXT"), ("asset_type", "TEXT"), ("symbol", "TEXT"), ("source_symbol", "TEXT"),
          ("txn_type", "TEXT"), ("txn_type_raw", "TEXT"), ("transaction_date", "DATE"),
          ("notification_date", "DATE"), ("amount_range", "TEXT"), ("amount_min", "DOUBLE"),
          ("amount_max", "DOUBLE"), ("account", "TEXT"), ("comment", "TEXT"), ("url", "TEXT"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SERVED = SCHEMA[:12] + [("ticker", "TEXT"), ("ticker_source", "TEXT")] + SCHEMA[12:] + [("source", "TEXT")]
NAMING = common.BY_SYMBOL._replace(date="transaction_date")   # a row is named by the symbol of its trade's day


def raw_dir() -> Path:
    return base.raw_root() / "house" / "ptr"


def parquet_dir() -> Path:
    return base.parquet_root() / "house" / "ptr"


def index_path(year: int) -> Path:
    return raw_dir() / f"{year}FD.zip"


def pdf_path(year: int, doc_id: str) -> Path:
    return raw_dir() / str(year) / f"{doc_id}.pdf"


def _meta(raw: Path) -> Path:
    return raw.with_name(raw.name + META_SUFFIX)


def is_paper(doc_id: str) -> bool:
    """Electronic DocIDs are eight digits starting with 2; scanned paper ones start with 8 or 9."""
    return doc_id[:1] in ("8", "9")


def _day(s: str | None) -> date | None:
    m = re.search(r"\d{1,2}/\d{1,2}/\d{4}", s or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(0), "%m/%d/%Y").date()
    except ValueError:
        return None


def parse_index(body: bytes) -> list[dict]:
    """The PTRs (``FilingType = P``) of a year's index zip; ``SourceError`` for an answer that is not that zip."""
    try:
        z = zipfile.ZipFile(io.BytesIO(body))
    except zipfile.BadZipFile as e:
        raise base.SourceError("house index: the answer is not a zip") from e
    name = next((n for n in z.namelist() if n.lower().endswith(".txt")), None)
    if name is None:
        raise base.SourceError("house index: the zip holds no .txt index")
    text = z.read(name).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    if not {"FilingType", "DocID", "Last"} <= set(reader.fieldnames or ()):
        raise base.SourceError(f"house index {name}: no FilingType, DocID and Last columns")
    out = []
    for row in reader:
        row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
        if row.get("FilingType") != "P" or not row.get("DocID"):
            continue
        out.append({"doc_id": row["DocID"], "year": int(row.get("Year") or 0) or None,
                    "filer_name": " ".join(p for p in (row.get("First"), row.get("Last"), row.get("Suffix")) if p),
                    "state_district": row.get("StateDst") or None, "filing_date": _day(row.get("FilingDate"))})
    return out


def pdf_text(body: bytes) -> str:
    """The PDF's text as ``pdftotext -layout`` lays it out (a seam: tests replace it)."""
    try:
        done = subprocess.run(["pdftotext", "-layout", "-", "-"], input=body, capture_output=True, timeout=60)
    except FileNotFoundError as e:
        raise base.SourceError("house ptr: pdftotext is not installed (poppler-utils)") from e
    if done.returncode != 0:
        raise base.SourceError(f"house ptr: pdftotext exited {done.returncode}")
    return done.stdout.decode("utf-8", errors="replace")


# ── The PTR's table (adapted from anabolic-capital/congress-trades, MIT) ────────────────────────────────────────
# A transaction starts on a line like
#   "SP Apple Inc. - Common Stock (AAPL) [ST] S (partial) 03/19/2026 04/07/2026 $1,001 - $15,000"
# i.e. [owner] asset-text TYPE transaction-date notification-date [amount]; the asset and amount often wrap.
_TXN = re.compile(
    r"^(?:(?P<owner>SP|JT|DC)\s+)?(?P<asset>.*?)\s*\b(?P<type>[Ss] \(partial\)|[Ss] \(full\)|P|[Ss]|E)\s+"
    r"(?P<tdate>\d{1,2}/\d{1,2}/\d{4})\s+(?P<ndate>\d{1,2}/\d{1,2}/\d{4})\s*(?P<rest>.*)$")
# The label font has no lower-case glyphs in the text layer: "Filing Status:" reads "F S :", "Subholding Of:" "S O :".
# The reports of 2020 to 2022 carry another font: the labels in capitals ("FILING STATUS:", "SUbHOLDING OF:"), the
# table head in lower case ("iD owner asset") and the check boxes as lines of one letter.
_META = re.compile(r"^(?P<key>[A-Z](?:\s+[A-Z])?|[A-Z][A-Za-z]+(?: [A-Za-z]+)?)\s*:\s*(?P<val>.*)$")
_NOISE = re.compile(r"^(ID Owner Asset|Type Date Gains|\$200\?|Filing ID #|[a-z]$)", re.I)
_HEAD = re.compile(r"^ID Owner Asset", re.I)
METAS = {"SO": "account", "SUBHOLDINGOF": "account", "D": "comment", "DESCRIPTION": "comment"}
_END = re.compile(r"^(\* For the complete list|I CERTIFY|Digitally Signed)")
# #1635: the 2020-2022 font also writes a few letters in lower case inside the table: the sell type ("s",
# "s (partial)"), the asset code ("[sT]") and tickers ("(aaPl)", "(MsFT)", "(gOOgl)", "(Bgg)"). The letters it lowers,
# measured over the 13 reports of 2020 that read as no transaction, are a, g, l, o, s and u; a bracketed word with any
# other lower-case letter ("(Fund)", "(Nasdaq)"), or none in capitals ("(also)"), is no ticker.
_FONT_LOWER = "aglosu"
_TICKER = re.compile(rf"\((?=[^)]*[A-Z0-9])([A-Z{_FONT_LOWER}][A-Z0-9{_FONT_LOWER}]{{0,5}}(?:[.\-/$][A-Z0-9{_FONT_LOWER}]{{1,3}})?)\)")
_ASSET_CODE = re.compile(r"\[([A-Za-z0-9]{2})\]")
_AMOUNT_BITS = re.compile(r"(?:Over\s+)?\$[\d,]+(?:\.\d+)?(?:\s*-)?|^-$")
_AMOUNT = re.compile(r"(Over\s+)?\$\s*([\d,]+(?:\.\d+)?)(?:\s*(-)\s*(?:\$\s*([\d,]+(?:\.\d+)?))?|\s*(\+))?", re.I)
OWNERS = {"SP": "spouse", "JT": "joint", "DC": "dependent", "": "self"}
TYPES = {"P": "buy", "S": "sell", "S (partial)": "sell_partial", "S (full)": "sell", "E": "exchange"}


def parse_amount(text: str) -> tuple[str | None, float | None, float | None]:
    """``'$15,001 - $50,000'`` -> ``('$15,001 - $50,000', 15001.0, 50000.0)``; an open band (``Over $50,000,000``,
    ``$50,000,001 +``) has no max; an exact figure (``$224.00``) is its own min and max."""
    text = re.sub(r"\s+", " ", re.sub(r"(?<!\S)[a-z](?!\S)", " ", text)).strip()   # a check-box glyph is no amount
    m = _AMOUNT.search(text)
    if not m:
        return text or None, None, None
    over, lo, dash, hi, plus = m.groups()
    lo_v = float(lo.replace(",", ""))
    if over:
        return m.group(0), lo_v + 1, None
    if dash or plus:
        return m.group(0), lo_v, float(hi.replace(",", "")) if hi else None
    return m.group(0), lo_v, lo_v


def parse_ptr(text: str) -> list[dict]:
    """The transactions of an electronic PTR's text (``pdf_text``), in the report's order."""
    lines = [re.sub(r"\s+", " ", ln.replace("\x00", " ")).strip() for ln in text.splitlines()]
    start = next((i for i, ln in enumerate(lines) if _HEAD.match(ln)), None)
    if start is None:
        return []
    txns: list[dict] = []
    cur: dict | None = None
    field: str | None = None          # the metadata field a wrapped line continues

    def finish() -> None:
        if cur is None:
            return
        asset = " ".join(cur["asset"])
        tickers = _TICKER.findall(asset)
        code = _ASSET_CODE.search(asset)
        name = _ASSET_CODE.sub(" ", asset)
        if tickers:
            name = name.replace(f"({tickers[-1]})", " ")
        amount, lo, hi = parse_amount(" ".join(cur["amount"]))
        txns.append({"owner": OWNERS.get(cur["owner"], cur["owner"].lower()),
                     "asset_name": re.sub(r"\s+", " ", name).strip(" -") or None,
                     "asset_type": code.group(1).upper() if code else None,
                     "source_symbol": tickers[-1].upper() if tickers else None,
                     "txn_type": TYPES.get(cur["type"][:1].upper() + cur["type"][1:]), "txn_type_raw": cur["type"],
                     "transaction_date": _day(cur["tdate"]), "notification_date": _day(cur["ndate"]),
                     "amount_range": amount, "amount_min": lo, "amount_max": hi,
                     "account": cur["account"] or None, "comment": cur["comment"] or None})

    for ln in lines[start:]:
        if not ln or _NOISE.match(ln):
            continue
        if _END.match(ln):
            break
        m = _TXN.match(ln)
        if m:
            finish()
            cur = {"owner": m["owner"] or "", "type": m["type"], "tdate": m["tdate"], "ndate": m["ndate"],
                   "asset": [m["asset"]], "amount": [m["rest"]], "account": "", "comment": ""}
            field = None
            continue
        if cur is None:
            continue
        meta = _META.match(ln)
        if meta:
            field = METAS.get(re.sub(r"\s+", "", meta["key"]).upper())
            if field:
                cur[field] = meta["val"].strip()
            else:
                field = "_ignored"
            continue
        if field:                      # a wrapped line of the last metadata field
            if field != "_ignored":
                cur[field] = f"{cur[field]} {ln}".strip()
            continue
        bits = _AMOUNT_BITS.findall(ln)  # a wrapped asset line, maybe with the amount's tail ("(PEG) [ST] $50,000")
        if bits:
            cur["amount"].extend(bits)
            ln = _AMOUNT_BITS.sub(" ", ln).strip()
        if ln:
            cur["asset"].append(ln)
    finish()
    return txns


def report_rows(filing: dict, body: bytes | None, url: str) -> list[dict]:
    """The rows of one PTR: its transactions, or one row saying why it has none."""
    head = {**filing, "url": url}
    if is_paper(filing["doc_id"]):
        return [{**head, "status": "paper"}]
    if body is None:
        return [{**head, "status": "missing"}]
    text = pdf_text(body)
    if len(text.strip()) < 100:
        return [{**head, "status": "no_text"}]
    txns = parse_ptr(text)
    if not txns:
        return [{**head, "status": "no_transaction"}]
    return [{**head, **t, "status": "ok", "line": i, "symbol": common.norm_symbol(t["source_symbol"]) or None}
            for i, t in enumerate(txns, 1)]


class HousePtr:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    tables = (TABLE,)
    feeds: tuple[str, ...] = ()       # it serves its own table; no 13F table is built from its rows
    cadence = "daily"
    starts_by_hand = True             # the first run is the server thread's, after a backup

    def default_as_of(self) -> date:
        return calendar.today_ny()

    @staticmethod
    def _pacer(ctx: base.RunContext) -> base.Pacer:
        key = NAME + ":pacer"
        if key not in ctx.pending:
            ctx.pending[key] = base.Pacer(PER_MINUTE, 60.0, clock=ctx.clock, sleep=ctx.sleep)
        return ctx.pending[key]

    def _get(self, ctx: base.RunContext, url: str):
        self._pacer(ctx).wait()
        return base.http_get(ctx, PROVIDER, url, accept=(404,))

    def _year(self, ctx: base.RunContext, year: int, limit: int | None, *, may_miss: bool = True) -> Path | None:
        """Read the year's index and ask its PTRs not yet stored (at most ``limit``); the index's raw file when the
        year has something new to type, else None. Without ``may_miss`` a year with no index is a failed run (#3195)."""
        url = BASE + INDEX_PATH.format(year=year)
        r = self._get(ctx, url)
        if r.status_code == 404:
            if not may_miss:
                raise base.SourceError(f"house: no index for {year} (HTTP 404)", status=404)
            return None
        filings = parse_index(r.content)                  # refuse a foreign answer before it is kept
        raw = index_path(year)
        changed = not raw.exists() or base.read_raw(raw) != r.content
        if changed:
            base.write_raw_json(_meta(raw), {"year": year, "fetched_at": time.time(), "run_id": ctx.run_id, "url": url})
            base.write_raw(raw, r.content)
        asked = ctx.pending.setdefault(NAME + ":asked", [0])     # shared by the run's years
        for f in filings:
            doc, fy = f["doc_id"], f["year"] or year
            if is_paper(doc) or pdf_path(fy, doc).exists():
                continue
            if limit is not None and asked[0] >= limit:
                ctx.pending[NAME + ":more"] = True
                break
            asked[0] += 1
            pdf_url = BASE + PDF_PATH.format(year=fy, doc_id=doc)
            p = self._get(ctx, pdf_url)
            if p.status_code == 404:
                continue                                  # not published yet: asked again next run
            path = pdf_path(fy, doc)
            base.write_raw_json(_meta(path), {"doc_id": doc, "fetched_at": time.time(), "run_id": ctx.run_id,
                                              "url": pdf_url})
            base.write_raw(path, p.content)
            changed = True
        return raw if changed else None

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        years = [as_of.year - 1, as_of.year] if as_of.month == 1 else [as_of.year]
        out = []
        for year in years:
            try:                                          # only a January may lack its own year's index: not published yet
                raw = self._year(ctx, year, MAX_PDFS, may_miss=as_of.month == 1 and year == as_of.year)
            except base.SourceError as e:
                if not out:
                    raise
                # The old year brought something: its raw file reads as unchanged tomorrow, so it is typed now.
                ctx.notes.append(f"house {year}: no answer ({e}); the rest waits for the next run")
                break
            if raw is not None:
                out.append(raw)
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Every year of the range is typed again from its raw files, new or not: a parser change reaches the
        years already stored without asking the Clerk for them again (#1621)."""
        years = range((start or end).year, end.year + 1)
        for year in years:
            self._year(ctx, year, None)
        self.to_parquet_all(ctx, [index_path(y) for y in years if index_path(y).exists()])

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(_meta(raw))
            year, rows, counts = meta["year"], [], {}
            for f in parse_index(base.read_raw(raw)):
                fy = f["year"] or year
                path = pdf_path(fy, f["doc_id"])
                body = base.read_raw(path) if path.exists() else None
                pdf_meta = base.read_raw_json(_meta(path)) if body is not None else meta
                url = BASE + PDF_PATH.format(year=fy, doc_id=f["doc_id"])
                for r in report_rows({**f, "year": fy}, body, url):
                    counts[r["status"]] = counts.get(r["status"], 0) + 1
                    rows.append({**r, "fetched_at": pdf_meta["fetched_at"], "run_id": pdf_meta["run_id"]})
            ctx.notes.append(f"house {year}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY filing_date, doc_id, line",
                                              parquet_dir() / f"year={year}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        return common.keyed_dirty(ctx, self, "year")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        return {TABLE: common.build_keyed(ctx, con, NAME, TABLE, SERVED, partitions(parquet_dir(), "year"),
                                          "year", "filing_date, doc_id, line", NAMING)}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = base.compare_with_live(con, KIND, TABLE, ["doc_id", "line", "status", "transaction_date"])
        newest = con.execute(f"SELECT max(filing_date) FROM {TABLE}").fetchone()[0]
        out = {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
               "source_as_of": (newest or ctx.as_of or self.default_as_of()).isoformat(),
               "rows": common.count(con, TABLE), "added": added, "removed": removed}
        if ctx.pending.get(NAME + ":more") and ctx.as_of is not None:
            out["next_check_due"] = ctx.as_of.isoformat()
        return out


DATASET = HousePtr()
