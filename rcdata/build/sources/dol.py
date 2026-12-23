"""The US Department of Labor's Labor Condition Applications (LCA): H-1B filings a quarter by the largest companies.

One keyless workbook per fiscal quarter (October to December is Q1), every application the Department decided in it.
A **certified** application lets the employer ask for an H-1B visa: it is neither a visa nor a hire. Series
``LCA_H1B.<TICKER>``: certified H-1B cases on the quarter's last day, summed over the employer numbers in
``build/dol_employers.py``, for every listed ticker and every file, 0 included, so a quarter with no filing is told
apart from a quarter that is not here.

Two raw files a quarter. The workbook (60 to 144 MB) is kept whole and read once, 1 to 2 minutes, into a small
``<FY>_<Q>.counts.json``: the certified H-1B cases of **every** employer number. Only the counts are typed, on every run.
Their sidecar names the counting rule and the employer list they were typed with; when either differs, the counts are
saved again with a new fetch time, so their rows win over the old ones (``base.upsert_partition``).

The links are read from the Department's page, once a week: the folder of a file differs from year to year.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
import zlib
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .. import base
from ..dol_employers import EMPLOYERS

SOURCE, DATASET_DIR = "dol", "lca"
BASE = os.getenv("RC_DOL_BASE") or "https://www.dol.gov"
PATH = "/agencies/eta/foreign-labor/performance"
PREFIX = "LCA_H1B."
#: The newest quarters kept up to date: four, and the same four a year earlier.
QUARTERS = 8
#: Raise it when :func:`count_cases` counts differently: the stored workbooks are then read again.
RULE = 1
COLUMNS = ("CASE_STATUS", "VISA_CLASS", "EMPLOYER_FEIN", "DECISION_DATE")
_LINK = re.compile(r"""href\s*=\s*["']([^"']*LCA_Disclosure_Data_FY(\d{4})_Q([1-4])\.xlsx)["']""", re.I)
_QUARTER_ENDS = {1: (12, 31), 2: (3, 31), 3: (6, 30), 4: (9, 30)}


def series_id(ticker: str) -> str:
    return f"{PREFIX}{ticker}"


def quarter_end(year: int, quarter: int) -> date:
    """The last day of a federal fiscal quarter: FY2026 Q1 ended on 31 December 2025."""
    return date(year - (quarter == 1), *_QUARTER_ENDS[quarter])


def links(page: str) -> dict[tuple[int, int], str]:
    """``{(fiscal year, quarter): url}`` of the workbooks the page links to on its own host."""
    out: dict[tuple[int, int], str] = {}
    for href, year, quarter in _LINK.findall(page):
        url = urljoin(BASE + PATH, href)
        if urlsplit(url).netloc == urlsplit(BASE).netloc:
            out.setdefault((int(year), int(quarter)), url)
    return out


def count_cases(path: Path, end: date) -> dict[str, int]:
    """``{employer number: certified H-1B cases}`` of the quarter that ends on ``end``, from its workbook. A
    ``SourceError`` for any file that cannot be read to its end, so one damaged file costs its own quarter only."""
    try:
        counts = _count(path, end)
    except (base.SourceError, MemoryError):
        raise
    except Exception as e:  # noqa: BLE001 - a zip, zlib or xml error, on opening or in the middle of the rows
        raise base.SourceError(f"{path.name} cannot be read as a workbook: {type(e).__name__}") from None
    if not counts:
        raise base.SourceError(f"{path.name} holds no certified H-1B case")
    return dict(sorted(counts.items()))


def _count(path: Path, end: date) -> Counter[str]:
    import openpyxl
    first, last = date(end.year, end.month - 2, 1).isoformat(), end.isoformat()
    counts: Counter[str] = Counter()
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.active
        sheet.reset_dimensions()                        # the size written in the file is not trusted
        rows = sheet.iter_rows(values_only=True)
        heads = [str(c or "").strip().upper() for c in next(rows, ())]
        missing = [c for c in COLUMNS if c not in heads]        # found by name: the columns move
        if missing:
            raise base.SourceError(f"{path.name} has no column {', '.join(missing)}")
        status, visa, fein, decided = (heads.index(c) for c in COLUMNS)
        for r in rows:
            if len(r) <= max(status, visa, fein, decided) or str(r[status]).strip().lower() != "certified" \
                    or str(r[visa]).strip().upper() != "H-1B":
                continue
            # The page calls its files cumulative for the year. The LCA ones hold one quarter each; if one ever does not,
            # the earlier quarters in it are not counted twice.
            day = str(r[decided] or "")[:10]            # a date cell, or the same as text
            if day[:4].isdigit() and not first <= day <= last:
                continue
            ein = re.sub(r"\D", "", str(r[fein] or ""))         # text in the files: "77-0493581"
            if len(ein) == 9:
                counts[ein] += 1
    finally:
        book.close()
    return counts


def _is_workbook(content: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            return "xl/workbook.xml" in z.namelist() and z.testzip() is None
    except (zipfile.BadZipFile, zlib.error):
        return False


def employers_mark() -> str:
    """A short hash of the employer list, to see that counts were typed with another one."""
    return hashlib.sha256(json.dumps([(t, sorted(e)) for t, e in EMPLOYERS]).encode()).hexdigest()[:12]


def _folder() -> Path:
    return base.raw_root() / SOURCE / DATASET_DIR


def _page(ctx, as_of: date) -> str:
    from ..market_series import save_raw
    week = as_of - timedelta(days=as_of.weekday())      # one page per Monday-to-Sunday week, as the CFTC schedule
    path = _folder() / "page" / f"{week.isoformat()}.htm"
    if not path.exists():
        url = BASE + PATH
        content = base.http_get(ctx, SOURCE, url).content
        found = links(content.decode("utf-8", errors="replace"))
        if not found:
            raise base.SourceError("the page links to no LCA workbook")     # not kept, so the next run asks again
        gaps = [f"FY{y}_Q{q}" for y, q in sorted(found)[-QUARTERS:][1:]
                if ((y, q - 1) if q > 1 else (y - 1, 4)) not in found]
        if gaps:                                                            # once a week, with the page
            ctx.issue("missing_quarter", SOURCE, f"the page links no workbook for the quarter before {', '.join(gaps)}")
        save_raw(ctx, path, content, as_of, url)
    return base.read_raw(path).decode("utf-8", errors="replace")


def _counts(ctx, as_of: date, key: tuple[int, int], url: str) -> Path:
    """The quarter's counts file, made or brought up to date where needed."""
    from ..market_series import meta_path, save_raw
    book = _folder() / f"FY{key[0]}_Q{key[1]}.xlsx"
    path = book.with_suffix(".counts.json")
    end = quarter_end(*key)
    want = {"rule": RULE, "employers": employers_mark()}
    held = base.read_raw_json(meta_path(path)) if path.exists() and meta_path(path).exists() else {}
    if all(held.get(k) == v for k, v in want.items()):
        return path
    if held.get("rule") == RULE:
        body = base.read_raw(path)
    else:
        if not book.exists():
            content = base.http_get(ctx, SOURCE, url, headers={"Accept": "*/*"}).content
            if not _is_workbook(content):               # a web page in the workbook's place: not kept, asked again
                raise base.SourceError(f"{book.name}: the answer is not an xlsx workbook")
            save_raw(ctx, book, content, as_of, url)
        body = json.dumps(count_cases(book, end)).encode()
    base.write_raw(path, body)      # before its sidecar: cut off in between, the old sidecar has it done again
    return save_raw(ctx, path, body, as_of, url, quarter_end=end.isoformat(), **want)


def fetch(ctx, as_of: date) -> list[Path]:
    found = links(_page(ctx, as_of))
    out, failed = [], 0
    for key in sorted(found)[-QUARTERS:]:
        try:
            out.append(_counts(ctx, as_of, key, found[key]))
        except base.CapReached:
            raise
        except base.SourceError as e:
            ctx.issue("fetch_failed", f"{SOURCE}:FY{key[0]}_Q{key[1]}", str(e)[:300])
            failed += 1
    if failed and not out:
        raise base.SourceError(f"every LCA workbook failed ({failed})")
    return out


def backfill(ctx, start: date, end: date) -> list[Path]:
    return fetch(ctx, end)


def parse(text: str, meta: dict) -> list[dict]:
    counts = json.loads(text)
    day = date.fromisoformat(meta["quarter_end"])
    return [{"series_id": series_id(t), "obs_date": day, "value": float(sum(counts.get(e, 0) for e in eins)),
             "frequency": "quarterly"}
            for tickers, eins in EMPLOYERS for t in tickers]
