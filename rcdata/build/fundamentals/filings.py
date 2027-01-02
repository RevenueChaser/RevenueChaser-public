"""``sec/filings``: each Tier A company's filing list (8-K items) and the documents the SEC form reader cuts.

**The filing list.** ``GET <RC_SEC_DATA_BASE>/submissions/CIK<10 digits>.json`` (``filings.recent``: accession, form,
filing and report dates, primary document, 8-K items), re-read when the SEC daily index (``sec_index.py``) shows the
company filed anything the stored list does not hold (the index read back to the day after the last whole run when
that is longer ago than a week, ``sec_index.lookback``), and for a Tier A company never read, up to ``NEW_PER_RUN`` a
run. The day each list was read is served (``fundamental_company.submissions_as_of``), so "no 8-K event" can be told
from "not read lately" (the Fundamentals review's F2).

**The documents.** The primary document of the newest annual report (10-K, else 20-F, else 40-F) and of the newest
proxy (DEF 14A), plus a 40-F's Annual Information Form exhibits and the newest earnings press release (the
EX-99.1 exhibit of the newest 8-K carrying item 2.02, #1214), fetched once each (the raw file is the resume
marker) and stored on disk. The press release is typed from the filing's ``-index-headers.html`` and never from
its file name (:func:`release_exhibit`). Beside the annual report, its definition linkbase (``<ticker>-<date>_def.xml``, or the
schema file ``<ticker>-<date>.xsd`` of a filing that lists no ``_def.xml`` and embeds its linkbases there; found
through the filing's ``index.json``; ``linkbase.py``), which says in which table of the report a segment member
stands; a filing that has none is counted in the run's note, not an issue.

**This layer no longer cuts them (#858).** It did: ``document_sections`` sliced the business section with the Value
Chain board's splitter and stored ``whole``, ``proxy``, ``business`` and ``aif`` as ``filing_item``'s
``kind = 'document'`` rows - a second cut of the very documents ``sec/forms`` cuts, by the same rule, in a second
table, with the cap and the ``capped`` label of whichever version that board pinned. One cutter now: ``sec/forms``
reads these stored documents and serves ``filing_section`` with ``rules_version`` on every row, and
``rcdata.read.filing_text`` / ``filing_documents`` / ``filing_texts`` read that table. What stays here is the
filing list, the 8-K items, and the annual report's inline XBRL (``ixbrl.py``), which is read from the primary
document and is not a cut.

Requests go through the shared SEC bucket and are counted under ``sec``. Backfill: every Tier A company with no
filing list yet, and its two documents, resumable.

**A transient failure skips one filing, not the run (#1923).** A filing list or a filing's document (the annual
report, the proxy, an AIF exhibit, the release's header file or exhibit) that the SEC keeps answering with a 5xx, a
429 or a dropped connection is asked ``FILING_ATTEMPTS`` times with the ladder's backoff, then recorded as a
``fetch_failed`` issue on ``<cik>:<accession>`` (``<cik>`` for a list) and the run goes on: nothing is stored, so
the next run asks it again and closes the row once it answers. ``FAILED_RUN`` of them in a row with no SEC answer
between them is the SEC down and not one flaky document, so the run stops there. A refusal (a plain 403) still
stops the run at once.

Raw: ``raw/sec/filings/submissions/<cik>/<as-of>.json.gz`` (with a ``.meta.json``: the accessions it holds) and
``raw/sec/filings/documents/<cik>/<accession>.html.gz`` (and ``<accession>.index.json.gz``,
``<accession>.index-headers.html.gz``, ``<accession>.<name>_def.xml.gz`` or ``<accession>.<name>.xsd.gz``
beside it). Parquet:
``parquet/sec/filings/cik=<cik>/filings.parquet``
(one row per filing and 8-K item), ``.../segments.parquet`` / ``.../customers.parquet`` (the annual report's inline
XBRL, ``ixbrl.py``: revenue by segment, product and country, and major customers' shares), each replaced whole from
the newest list, and ``.../header.parquet`` (the list's company header: SEC SIC, state of incorporation, the
business address's state and country; #645 G2, the fundamentals freeze). ``documents.parquet`` is no longer
written; the files an earlier build left behind are read by nothing and are removed on the owner's word.

Staging: ``stg_sec_filings``, ``stg_sec_segments``, ``stg_sec_customers``, ``stg_sec_header``.
"""
from __future__ import annotations

import html as html_mod
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ... import retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, cik_moves, common, edgar_codes, ixbrl, linkbase, sec_index

NAME = "sec/filings"
NEW_PER_RUN = 9000
ANNUAL_FORMS = ("10-K", "10-KT", "20-F", "40-F")             # newest by filing date; a 10-K first on one day
PROXY_FORMS = ("DEF 14A",)
#: How many AIF exhibits of one 40-F are kept. shortcut: one filing has never been seen with more than one, so the
#: largest is taken; upgrade the number if a filer splits its Annual Information Form across exhibits.
_AIF_PER_FILING = 1
#: The 8-K item that reports results ("Results of Operations and Financial Condition"). ``earnings_event``
#: already dates a confirmed report by it; the earnings press release itself rides on that filing as an EX-99.1
#: exhibit, and is what the Earnings board's R8 reads as management's own words (#1214).
EARNINGS_ITEM = "2.02"
RELEASE_FORMS = ("8-K",)
#: The item list of a submissions row is the SEC's own text ("2.02,9.01"), so the item is matched and not parsed.
_ITEM_2_02 = re.compile(r"(?<![\d.])2\.02(?![\d])")
#: The filing's header file, where an exhibit's **type** is stated; stored beside the exhibits it names.
_HEADERS_NAME = "index-headers.html"
_DOCUMENT_BLOCK = re.compile(r"<DOCUMENT>(.*?)(?=<DOCUMENT>|</SEC-DOCUMENT>|\Z)", re.S | re.I)
_TYPE_TAG = re.compile(r"<TYPE>\s*([^\s<]+)", re.I)
_FILENAME_TAG = re.compile(r"<FILENAME>\s*([^\s<]+)", re.I)
#: The exhibit types that carry an earnings press release, in the order they are taken. 99.1 is the release on
#: every filing measured; the bare ``EX-99`` and the zero-padded spelling are the two other shapes EDGAR holds.
_RELEASE_TYPES = ("EX-99.1", "EX-99.01", "EX-99")
#: Only a document this layer can turn into text. A release filed as a PDF is a named miss, not a stored binary.
_RELEASE_SUFFIXES = (".htm", ".html", ".txt")

#: This dataset cuts nothing since #858: the one cutter is ``sec/forms``, which reads the very documents fetched
#: here and serves ``filing_section``. What went with it: ``document_sections`` (``whole``, ``proxy``,
#: ``business``, ``aif``), the ``kind = 'document'`` rows of ``filing_item``, the ``capped`` label, and the cap
#: constants this layer borrowed from the Value Chain board (``caps_text``, ``max_text_chars``), so
#: ``module_value_chain/splitter.py``'s pin no longer reaches the fundamentals build at all. The documents
#: themselves are still fetched and stored on disk, by :meth:`Filings.fetch` and :func:`read_exhibits` - that is
#: what ``sec/forms`` cuts.
STAGING = {"filings": "stg_sec_filings", "segments": "stg_sec_segments",
           "customers": "stg_sec_customers", "header": "stg_sec_header"}

FILING = [("cik", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("filing_date", "DATE"), ("report_date", "DATE"),
          ("primary_document", "TEXT"), ("item", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"),
          ("run_id", "TEXT"),
          # When EDGAR accepted the filing, in UTC (#2825). Last, so a Parquet file written before it reads it as NULL.
          ("accepted_at", "TIMESTAMP")]
# The annual report's inline XBRL (``ixbrl.py``): revenue by segment, product and country, and major customers.
_FILED = [("cik", "TEXT"), ("accession", "TEXT"), ("form", "TEXT"), ("filing_date", "DATE")]
_STAMPS = [("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
SEGMENT = _FILED + [("axis", "TEXT"), ("member", "TEXT"), ("segment", "TEXT"), ("concept", "TEXT"),
                    ("value", "DOUBLE"), ("unit", "TEXT"), ("period_start", "DATE"), ("period_end", "DATE")] + _STAMPS + [
                        # The tables (role ids) of the filing's definition linkbase in which the member stands on
                        # the axis (``linkbase.py``); NULL when the filing has no linkbase stored. Last, so a
                        # Parquet file written before it reads it as NULL (``common.stage_glob``).
                        ("report_tables", "VARCHAR[]")]
# The company header of the newest list: SIC as the SEC assigns it, the state (or country) of incorporation as EDGAR
# codes it, and the business address as a state (US, Canada) and an ISO country (``edgar_codes``).
HEADER = [("cik", "TEXT"), ("sic", "TEXT"), ("sic_description", "TEXT"), ("state_of_incorporation", "TEXT"),
          ("state_of_incorporation_description", "TEXT"), ("business_state", "TEXT"),
          ("business_country", "TEXT")] + _STAMPS
CUSTOMER = _FILED + [("customer", "TEXT"), ("member", "TEXT"), ("benchmark", "TEXT"), ("share", "DOUBLE"),
                     ("period_start", "DATE"), ("period_end", "DATE")] + _STAMPS


#: The ladder one filing's request gets before it is skipped (#1923): longer than ``base.HTTP_ATTEMPTS``, because
#: an edge 502/504 clears in seconds and a request is cheaper than a run stopped. The same number as ``sec/13dg``'s
#: (``ownership/edgar.FILING_ATTEMPTS``, #1123). Every attempt takes its own token of the SEC bucket.
FILING_ATTEMPTS = 5
#: Skipped filings in a row, with no SEC answer between them, past which the SEC is taken to be down and the run
#: stops (#1923). A chosen ceiling, not a measurement: the incidents measured were one request each, and each skip
#: costs ``FILING_ATTEMPTS`` requests and about 30 s of backoff, so this is about five minutes of nothing but 5xx.
FAILED_RUN = 10
#: ``ctx.pending``'s key of the run's skip book: the skips in a row and in all.
_FAILED = "_sec_filings_failed"


def _sec_get(ctx: base.RunContext, url: str, **kw):
    """``common.sec_get`` with the longer ladder of one filing; an answer (a stored object or a miss) ends a run of
    skips, because the SEC is answering."""
    r = common.sec_get(ctx, url, attempts=FILING_ATTEMPTS, **kw)
    ctx.pending.setdefault(_FAILED, {"in_a_row": 0, "total": 0})["in_a_row"] = 0
    return r


def _skipping(ctx: base.RunContext, key: str, work, default=0):
    """``work()``, or ``default`` when the SEC failed it transiently after its retries: the failure is a
    ``fetch_failed`` issue on ``key`` and the run goes on (#1923).

    A refusal or any other ``SourceError`` that is not transient raises as before, and so does a reached cap.
    ``FAILED_RUN`` skips in a row raise one that is not transient, so no outer ``_skipping`` swallows it.
    """
    try:
        return work()
    except base.CapReached:
        raise
    except base.SourceError as e:
        if not e.transient:
            raise
        book = ctx.pending.setdefault(_FAILED, {"in_a_row": 0, "total": 0})
        book["in_a_row"] += 1
        book["total"] += 1
        retried_issues.issue(ctx, "fetch_failed", key,
                             f"the SEC failed it after {FILING_ATTEMPTS} attempts ({e}); asked again next run")
        if book["in_a_row"] >= FAILED_RUN:
            raise base.SourceError(f"sec: {FAILED_RUN} filings in a row failed after their retries (the last "
                                   f"{key}: {e}); the SEC looks down, so the run stops and the next one asks "
                                   "them again") from e
        return default


def _failed_note(ctx: base.RunContext) -> str:
    n = (ctx.pending.get(_FAILED) or {}).get("total", 0)
    return f"; {n} filing request(s) skipped after the SEC failed them (fetch_failed, asked again)" if n else ""


def min_text_chars() -> int:
    from ....module_value_chain import config
    return int(config.MIN_ITEM_CHARS)


def submissions_url(cik: str) -> str:
    return f"{common.sec_data()}/submissions/CIK{common.cik10(cik)}.json"


def document_url(cik: str, accession: str, primary: str) -> str:
    return f"{common.sec_www()}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{primary}"


def _subs_dir(cik: str) -> Path:
    return common.raw_dir(NAME) / "submissions" / str(cik)


def _doc_path(cik: str, accession: str) -> Path:
    return common.raw_dir(NAME) / "documents" / str(cik) / f"{accession}.html.gz"


def _exhibit_path(cik: str, accession: str, name: str) -> Path:
    return common.raw_dir(NAME) / "documents" / str(cik) / f"{accession}.{name}.gz"


def index_url(cik: str, accession: str) -> str:
    """The filing's own file listing: where a 40-F's exhibits and an annual report's definition linkbase are
    named."""
    return f"{common.sec_www()}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/index.json"


#: An exhibit of a 40-F whose name says it is the Annual Information Form -- the Canadian filing that carries the
#: business description when the 40-F itself does not. Measured on two real filings (5 Nov 2026): Brookfield files
#: it as ``a2025-40xfex991aif.htm`` while Canadian Natural writes everything into the primary document, so both
#: shapes exist and the primary document is fetched either way.
#: An ``ex99`` alone is not enough. Brookfield's 40-F (read 5 Nov 2026) files 99.1 as the Annual Information
#: Form, 99.2 as the financial statements and 99.3 as the MD&A, and the statements are the largest of the three --
#: so "the biggest ex99" picks the wrong one. A name that says ``aif`` is taken first; only when none does is
#: ``99.1`` taken, by its number.
#: shortcut: three named limits. (1) The name is the only signal, because ``index.json`` carries no reliable
#: exhibit *type*; upgrade by reading the filing's ``<CIK>-index.htm`` description column. (2) The 99.1/99.2/99.3
#: order is **one filer's** layout, not a rule of the form. (3) Only ``.htm`` and ``.html`` are considered, so a
#: filer who files the AIF as a PDF is missed (``read_exhibits`` raises ``aif_not_named`` when it can tell).
#: #751 (measured 12 Nov 2026 on the 49 40-Fs with no exhibit stored): 25 name 99.1 ``…xex99d1.htm`` (or
#: ``ex99z1``), and 10 spell the form out (``a2025annualinformationform.htm``, ``ballard993123125annualinfo.htm``).
_AIF_NAME = re.compile(r"aif|annual[-_]?info", re.I)
_EX_99_1 = re.compile(r"ex(?:hibit)?[-_]?99[._dz-]?1(?![0-9])", re.I)
_EX_1 = re.compile(r"(?<![a-z])d?ex(?:hibit)?[-_]?0?1(?![0-9-])", re.I)     # RY files its AIF as Exhibit 1, dex1.htm (#400 WP3)
_EX_99_ANY = re.compile(r"ex(?:hibit)?[-_]?99", re.I)


def stored_exhibits(cik: str, accession: str, primary: str | None = None) -> list[Path]:
    """The AIF exhibit files fetched for one filing, in the order :func:`aif_exhibits` chose them.

    Read from the stored ``index.json`` rather than guessed from file names: the fallback branch picks a name with
    no ``aif`` in it (``ex99-1.htm``), which a name filter cannot find again -- so the exhibit was fetched, stored,
    and never typed.
    """
    index = _exhibit_path(cik, accession, "index.json")
    if not index.exists():
        return []
    names = aif_exhibits(base.read_raw_json(index), primary)[:_AIF_PER_FILING]
    return [pth for pth in (_exhibit_path(cik, accession, name) for name in names) if pth.exists()]


def aif_exhibits(listing: dict, primary: str | None = None) -> list[str]:
    """The names of a 40-F's Annual Information Form exhibits in its ``index.json``, largest first; [] when none.

    A name that says ``aif`` wins outright. Only when no name does is ``99.1`` taken, so the statements exhibit
    (99.2) and the MD&A (99.3) are never mistaken for the business description. ``primary`` is left out: the
    index lists the 40-F itself, which is already read as the document, and a primary named like an AIF would
    otherwise be fetched and typed twice.
    """
    items = ((listing or {}).get("directory") or {}).get("item") or []
    pages = [(int(i.get("size") or 0), str(i.get("name") or "")) for i in items
             if str(i.get("name") or "").lower().endswith((".htm", ".html")) and str(i.get("name")) != primary]
    return [name for _, name in sorted(_chosen(pages), reverse=True)]


def _chosen(pages: list[tuple[int, str]]) -> list[tuple[int, str]]:
    named = [(size, name) for size, name in pages if _AIF_NAME.search(name)]
    return (named or [(size, name) for size, name in pages if _EX_99_1.search(name)]
            or [(size, name) for size, name in pages if _EX_1.search(name)])


def picked_by_name(listing: dict, name: str, primary: str | None = None) -> bool:
    """True when ``name`` was chosen because it says ``aif``, False when only its number chose it.

    The number is one filer's layout and not a rule of the form, so a by-number pick is a guess: a filer who
    keeps the Annual Information Form in the primary document and files its statements as 99.1 would get an
    ``aif`` row that is the statements. Carried onto the row's ``quality`` so the guesses can be counted.
    """
    return bool(_AIF_NAME.search(name))


def missed_exhibits(listing: dict, primary: str | None = None) -> int:
    """How many ``ex99`` pages the filing has when :func:`aif_exhibits` chose none -- the one case this can tell
    apart from "the AIF is in the primary document", and worth an issue rather than silence."""
    if aif_exhibits(listing, primary):
        return 0
    items = ((listing or {}).get("directory") or {}).get("item") or []
    return sum(1 for i in items if _EX_99_ANY.search(str(i.get("name") or "")))


def _subs_raws(cik: str) -> list[Path]:
    folder = _subs_dir(cik)
    return sorted(folder.glob("*.json.gz")) if folder.is_dir() else []


def _newest_list(cik: str) -> date | None:
    raws = _subs_raws(cik)
    return date.fromisoformat(raws[-1].name.split(".", 1)[0]) if raws else None


def _held(cik: str) -> set[str]:
    raws = _subs_raws(cik)
    return set(base.read_raw_json(common.meta_path(raws[-1])).get("accessions") or []) if raws else set()


def _untyped(companies: list[str]) -> list[str]:
    """The companies whose newest stored list is newer than the one their Parquet was typed from (#1597 B).

    A run that stored a list and stopped before its Parquet step, or a raw-only run, leaves the list on disk and
    its accessions held, so ``fetch``'s ``due`` never names that company again and the served filing list stays
    behind the documents ``sec/forms`` cuts from the same list (16040 and 70145: the 23 Nov 2026 list on disk, the
    Parquet typed from the 19 Nov and 5 Nov ones). One query over every ``header.parquet``.
    """
    folder = common.parquet_dir(NAME)
    typed: dict[str, date] = {}
    if any(folder.glob("cik=*/header.parquet")):
        con = base.scratch_con()
        try:
            typed = dict(con.execute(
                # The partition column reads back as an integer (hive typing), so the key is cast back to TEXT.
                "SELECT CAST(cik AS VARCHAR), max(source_as_of) FROM read_parquet({}, union_by_name = true) "
                "GROUP BY 1".format(
                    base.sql_path(folder / "cik=*" / "header.parquet"))).fetchall())
        finally:
            con.close()
    out = []
    for cik in companies:
        newest = _newest_list(cik)
        if newest is not None and (cik not in typed or newest > typed[cik]):
            out.append(cik)
    return out


def parse(cik: str, body: dict) -> list[dict]:
    """The filings of one submissions answer (``filings.recent``): ``{cik, accession, form, filing_date,
    report_date, primary_document, items, accepted_at, xbrl}``; ``SourceError`` for a body that is not the documented
    shape.
    ``accepted_at`` is EDGAR's ``acceptanceDateTime``, UTC as its Z says (measured 24 Dec 2026, #2825)."""
    if not isinstance(body, dict) or not isinstance((body.get("filings") or {}).get("recent"), dict):
        raise base.SourceError(f"sec submissions {cik}: not the documented shape")
    recent = body["filings"]["recent"]
    c = str(int(str(cik).strip()))

    def col(name: str, i: int):
        vals = recent.get(name) or []
        return vals[i] if i < len(vals) else None

    def text(v) -> str | None:
        v = None if v is None else str(v).strip()
        return v or None

    def day(v) -> date | None:
        try:
            return date.fromisoformat(str(v)[:10])
        except (TypeError, ValueError):
            return None

    def moment(v) -> datetime | None:
        v = str(v)
        try:                  # only a time that says UTC itself: one with another offset would be stored hours off
            return datetime.strptime(v[:19], "%Y-%m-%dT%H:%M:%S") if v.endswith("Z") else None
        except ValueError:
            return None

    rows = []
    for i, acc in enumerate(recent.get("accessionNumber") or []):
        acc = text(acc)
        if acc:   # a row without an accession is dropped
            rows.append({"cik": c, "accession": acc, "form": text(col("form", i)),
                         "filing_date": day(col("filingDate", i)), "report_date": text(col("reportDate", i)),
                         "primary_document": text(col("primaryDocument", i)), "items": text(col("items", i)),
                         "accepted_at": moment(col("acceptanceDateTime", i)), "xbrl": bool(col("isXBRL", i))})
    return rows


def header(cik: str, body: dict) -> dict:
    """The company header of one submissions answer (``HEADER``'s columns, no stamps); a missing key is None."""
    address = ((body.get("addresses") or {}).get("business") or {}).get("stateOrCountry")
    return {"cik": cik, "sic": str(body.get("sic") or "").strip() or None,
            "sic_description": body.get("sicDescription") or None,
            "state_of_incorporation": body.get("stateOfIncorporation") or None,
            "state_of_incorporation_description": body.get("stateOfIncorporationDescription") or None,
            "business_state": edgar_codes.state(address), "business_country": edgar_codes.country(address)}


def pick(rows: list[dict], forms: tuple[str, ...]) -> dict | None:
    """The newest filing of ``forms`` by filing date (on one day the earlier form in ``forms``); an amendment never
    counts (as Value Chain's ``pick_filing``)."""
    best, best_rank = None, None
    for r in rows:
        if r["form"] not in forms or not r.get("primary_document"):
            continue
        rank = (str(r["filing_date"]), -forms.index(r["form"]))
        if best is None or rank > best_rank:
            best, best_rank = r, rank
    return best


def read_list(ctx: base.RunContext, cik: str, as_of: date) -> Path | None:
    raw = _subs_dir(cik) / f"{as_of.isoformat()}.json.gz"
    if raw.exists():
        return raw
    r = _sec_get(ctx, submissions_url(cik), missing=(404,))
    if r is None:
        ctx.issue("no_submissions", cik, "the SEC answered 404 for the filing list")
        return None
    try:
        body = r.json()
    except ValueError as e:
        raise base.SourceError(f"sec submissions {cik}: the answer is not JSON") from e
    rows = parse(cik, body)
    base.write_raw_json(common.meta_path(raw), {"cik": cik, "as_of": as_of.isoformat(), "fetched_at": time.time(),
                                                "run_id": ctx.run_id, "url": submissions_url(cik),
                                                "accessions": sorted(r["accession"] for r in rows)})
    return base.write_raw_json(raw, body)


def read_documents(ctx: base.RunContext, cik: str, raw: Path, as_of: date) -> int:
    """Fetch the newest annual report and proxy of the list in ``raw`` that are not stored yet; how many fetched."""
    rows = parse(cik, base.read_raw_json(raw))
    fetched = 0
    for forms in (ANNUAL_FORMS, PROXY_FORMS):
        f = pick(rows, forms)
        if f is None:
            continue
        key = f"{cik}:{f['accession']}"
        path = _doc_path(cik, f["accession"])
        if not path.exists():
            fetched += _skipping(ctx, key, lambda: _read_primary(ctx, cik, f, path, as_of))
        # A 40-F may keep its business description in an Annual Information Form exhibit instead of the primary
        # document (``aif_exhibits``), and the primary document is now read either way.
        if f["form"] == "40-F":
            fetched += _skipping(ctx, key, lambda: read_exhibits(ctx, cik, f, as_of))
        if forms is ANNUAL_FORMS and path.exists():
            read_linkbase(ctx, cik, f, as_of)
    # The newest earnings press release (8-K item 2.02, EX-99.1), which ``sec/forms`` cuts as a ``release``
    # section and the Earnings board's R8 scores (#1214).
    fetched += read_release(ctx, cik, rows, as_of)
    return fetched


def _read_primary(ctx: base.RunContext, cik: str, f: dict, path: Path, as_of: date) -> int:
    """Fetch one filing's primary document into ``path``; 1 when stored, 0 for a named miss."""
    url = document_url(cik, f["accession"], f["primary_document"])
    r = _sec_get(ctx, url, missing_object=True)  # /Archives/: a missing document answers 403
    if r is None:
        ctx.issue("document_missing", f"{cik}:{f['accession']}", f"the archive holds no {f['primary_document']}")
        return 0
    base.write_raw_json(common.meta_path(path), {"cik": cik, "accession": f["accession"], "form": f["form"],
                                                 "as_of": as_of.isoformat(), "url": url, "fetched_at": time.time(),
                                                 "run_id": ctx.run_id})
    base.write_raw(path, r.content)
    return 1


#: ``ctx.pending``'s key of a run's linkbase counts (``fetched``, ``none``), for the run's note.
_LINKBASES = "_sec_linkbases"


def stored_linkbase(cik: str, accession: str) -> Path | None:
    """The definition linkbase stored for one filing, named by its stored ``index.json``; None when there is none.
    A stored schema file (``.xsd``) that embeds no linkbase is returned too: ``linkbase.parse`` reads no table in
    it."""
    index = _exhibit_path(cik, accession, "index.json")
    name = linkbase.name(base.read_raw_json(index)) if index.exists() else None
    path = _exhibit_path(cik, accession, name) if name else None
    return path if path is not None and path.exists() else None


def read_linkbase(ctx: base.RunContext, cik: str, f: dict, as_of: date) -> bool:
    """Fetch an annual report's definition linkbase when it is not stored yet; True when it was fetched.

    At most two requests per filing, once: its ``index.json`` (shared with :func:`read_exhibits`) and the file. A
    filing that lists no ``_def.xml`` and no ``.xsd`` is counted (``none``) and, its index being stored, never
    asked again; a missing index or file is counted the same way and asked again on the next read of the company.
    A schema file (``.xsd``, read when no ``_def.xml`` is listed) that embeds no linkbase is counted ``none`` as
    well and stored, so it is downloaded once.

    The linkbase is optional, so nothing here stops the run: a request the SEC does not serve (``SourceError``, a
    5xx or a refusal after the retries) and an answer that is neither a definition linkbase nor, for an ``.xsd``,
    a schema (an error page sent with 200) are counted (``failed``), nothing is stored, and the next read of the
    company asks again. After
    ``base.MISSING_RUN`` of them in a row the host is taken to be refusing, and no further linkbase is asked for in
    this run. A reached cap is not swallowed.
    """
    counts = ctx.pending.setdefault(_LINKBASES, {"fetched": 0, "none": 0, "failed": 0, "in_a_row": 0})
    if counts["in_a_row"] >= base.MISSING_RUN:
        return False
    failed = counts["failed"]
    try:
        fetched = _read_linkbase(ctx, cik, f, as_of, counts)
    except base.CapReached:
        raise
    except base.SourceError:
        counts["failed"] += 1
        fetched = False
    counts["in_a_row"] = counts["in_a_row"] + 1 if counts["failed"] > failed else 0
    return fetched


def _read_linkbase(ctx: base.RunContext, cik: str, f: dict, as_of: date, counts: dict) -> bool:
    first = _exhibit_path(cik, f["accession"], "index.json")
    if first.exists():
        listing = base.read_raw_json(first)
    else:
        r = common.sec_get(ctx, index_url(cik, f["accession"]), missing_object=True)
        if r is None:
            counts["none"] += 1
            return False
        listing = r.json()
        base.write_raw_json(first, listing)
    name = linkbase.name(listing)
    if name is None:
        counts["none"] += 1
        return False
    path = _exhibit_path(cik, f["accession"], name)
    if path.exists():
        return False
    url = document_url(cik, f["accession"], name)
    r = common.sec_get(ctx, url, missing_object=True)
    if r is None:
        counts["none"] += 1
        return False
    # The element's own start tag, not the word: a schema names ``.../role/definitionLinkbaseRef`` and may say
    # "definitionLink" in a comment or a documentation line without holding a linkbase.
    held = re.search(rb"<(?:\w+:)?definitionLink[\s>]", r.content) is not None
    if not held and not (name.endswith(linkbase.SCHEMA_SUFFIX) and linkbase.SCHEMA_NS in r.content):
        counts["failed"] += 1
        return False
    base.write_raw_json(common.meta_path(path), {"cik": cik, "accession": f["accession"], "form": f["form"],
                                                 "linkbase": name, "as_of": as_of.isoformat(), "url": url,
                                                 "fetched_at": time.time(), "run_id": ctx.run_id})
    base.write_raw(path, r.content)
    counts["fetched" if held else "none"] += 1       # a schema with no linkbase in it: kept, so not asked again
    return held


def _linkbase_note(ctx: base.RunContext) -> None:
    counts = ctx.pending.get(_LINKBASES)
    if counts and (counts["fetched"] or counts["none"] or counts["failed"]):
        ctx.notes.append(f"{counts['fetched']} definition linkbases fetched, {counts['none']} annual reports "
                         "without one" + (f", {counts['failed']} not served (asked again)" if counts["failed"] else ""))


def read_exhibits(ctx: base.RunContext, cik: str, f: dict, as_of: date) -> int:
    """Fetch a 40-F's AIF exhibits that are not stored yet; how many were fetched. One index request per filing."""
    first = _exhibit_path(cik, f["accession"], "index.json")
    if first.exists():
        listing = base.read_raw_json(first)
    else:
        r = _sec_get(ctx, index_url(cik, f["accession"]), missing_object=True)
        if r is None:
            ctx.issue("index_missing", f"{cik}:{f['accession']}", "the archive holds no index.json")
            return 0
        listing = r.json()
        base.write_raw_json(first, listing)
    missed = missed_exhibits(listing, f.get("primary_document"))
    if missed:
        ctx.issue("aif_not_named", f"{cik}:{f['accession']}",
                  f"{missed} ex99 page(s) and none named an Annual Information Form")
    fetched = 0
    for name in aif_exhibits(listing, f.get("primary_document"))[:_AIF_PER_FILING]:
        path = _exhibit_path(cik, f["accession"], name)
        if path.exists():
            continue
        url = document_url(cik, f["accession"], name)
        r = _sec_get(ctx, url, missing_object=True)
        if r is None:
            ctx.issue("document_missing", f"{cik}:{f['accession']}:{name}", f"the archive holds no {name}")
            continue
        base.write_raw_json(common.meta_path(path), {"cik": cik, "accession": f["accession"], "form": f["form"],
                                                     "exhibit": name, "by_name": picked_by_name(listing, name),
                                                     "as_of": as_of.isoformat(), "url": url,
                                                     "fetched_at": time.time(), "run_id": ctx.run_id})
        base.write_raw(path, r.content)
        fetched += 1
    return fetched


def headers_url(cik: str, accession: str) -> str:
    """The filing's header file: the one place an exhibit's type is stated."""
    return (f"{common.sec_www()}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
            f"{accession}-{_HEADERS_NAME}")


def release_exhibit(headers_html: str) -> str | None:
    """The name of the earnings press-release exhibit in a filing's header file; None when it types none.

    **The type, never the name.** The type exists in this file alone, as ``<TYPE>EX-99.1``, and its tags are
    HTML-escaped here, so a raw search over them finds nothing: measured on the 22 filings of #1214, a raw regex
    matched 0 of 22 and ``html.unescape`` matched 21. ``index.json`` carries each file's name and size but no
    type at all, and matching ``ex99`` in the file *name* found only 14 of those same 22.
    """
    text = html_mod.unescape(headers_html or "")
    found: dict[str, str] = {}
    for block in _DOCUMENT_BLOCK.findall(text):
        kind, name = _TYPE_TAG.search(block), _FILENAME_TAG.search(block)
        if kind is None or name is None:
            continue
        key = kind.group(1).strip().upper()
        if key in _RELEASE_TYPES and key not in found:
            found[key] = name.group(1).strip()
    for key in _RELEASE_TYPES:
        name = found.get(key)
        if name and name.lower().endswith(_RELEASE_SUFFIXES):
            return name
    return None


def pick_release(rows: list[dict]) -> dict | None:
    """The newest 8-K carrying item 2.02 by filing date; None when the list holds none.

    An amendment never counts, as :func:`pick`: ``8-K/A`` is not in :data:`RELEASE_FORMS`.
    """
    best, best_rank = None, None
    for r in rows:
        if r.get("form") not in RELEASE_FORMS or not _ITEM_2_02.search(str(r.get("items") or "")):
            continue
        rank = (str(r.get("filing_date")), str(r.get("accession")))
        if best is None or rank > best_rank:
            best, best_rank = r, rank
    return best


def stored_release(cik: str, accession: str) -> Path | None:
    """The press-release exhibit stored for one filing, named by its stored header file; None when there is none.

    Named from the header file for the same reason :func:`stored_exhibits` reads ``index.json``: the file name
    alone cannot find the exhibit again, because it is not what chose it.
    """
    headers = _exhibit_path(cik, accession, _HEADERS_NAME)
    if not headers.exists():
        return None
    name = release_exhibit(base.read_raw(headers).decode("utf-8", "replace"))
    path = _exhibit_path(cik, accession, name) if name else None
    return path if path is not None and path.exists() else None


#: The kinds a later run closes when it reads the company's newest release again (#1423 G-13): the header file, and a
#: request the SEC failed transiently (#1923), which that read asks again. ``release_not_typed`` and
#: ``aif_not_named`` are true facts of a stored file, re-raised on purpose.
RETRIED_KINDS = ("headers_missing", "fetch_failed")


def _resolve_retried(ctx: base.RunContext) -> tuple[int, int]:
    """Close the ``headers_missing`` rows of the companies whose release this run read again and found no longer
    missing: the header file came, or a newer item 2.02 filing is now the one read. Keyed by the CIK, because a
    row's ``<cik>:<accession>`` is never asked again once the company files a newer release."""
    return retried_issues.resolve(ctx, NAME, RETRIED_KINDS, scope=lambda key: key.split(":", 1)[0])


#: How many earnings releases a company on avo's watch lists keeps (#1873): the R8 pilot labels each stored call's
#: guidance against the release of that quarter and the one before (avo, 7 Dec 2026 11:23: the first transcript test
#: is his watch lists only). Every other company keeps only its newest release, as before.
RELEASE_HISTORY = 4


def pick_releases(rows: list[dict], n: int) -> list[dict]:
    """The ``n`` newest 8-K item 2.02 filings by filing date (amendments never count), newest first."""
    picked = [r for r in rows
              if r.get("form") in RELEASE_FORMS and _ITEM_2_02.search(str(r.get("items") or ""))]
    picked.sort(key=lambda r: (str(r.get("filing_date")), str(r.get("accession"))), reverse=True)
    out, seen = [], set()
    for r in picked:
        if r.get("accession") not in seen:
            seen.add(r.get("accession"))
            out.append(r)
    return out[:max(n, 0)]


def watch_ciks(ctx: base.RunContext) -> set[str]:
    """The CIKs of the stocks on avo's watch lists, read once a run; empty when no list can be read."""
    key = "_sec_watch_ciks"
    if key not in ctx.pending:
        from ... import read
        tickers: set[str] = set()
        for get in (read.picked, lambda: read.watched("option")):
            try:
                tickers |= {str(t).strip().upper() for t in get()}
            except Exception:                   # noqa: BLE001 - an unreadable list narrows nothing
                continue
        ctx.pending[key] = {c for r in common.universe() if str(r.get("ticker") or "").upper() in tickers
                            and (c := common.norm_cik(r.get("cik")))}
    return ctx.pending[key]


def read_release(ctx: base.RunContext, cik: str, rows: list[dict], as_of: date) -> int:
    """Fetch the newest 8-K item 2.02 filing's press-release exhibit when it is not stored yet (for a company on avo's
    watch lists, the ``RELEASE_HISTORY`` newest); how many fetched.

    Two requests per filing at most -- the header file, then the exhibit -- and the stored file is the resume
    marker, as it is for the annual report. A company whose releases are already stored costs nothing, so the
    steady cost is one report per company per quarter.
    """
    retried_issues.tried(ctx, cik)             # an older filing's missing header file is no longer asked for
    n = RELEASE_HISTORY if common.norm_cik(cik) in watch_ciks(ctx) else 1
    return sum(_skipping(ctx, f"{cik}:{f['accession']}", lambda f=f: _read_one_release(ctx, cik, f, as_of))
               for f in pick_releases(rows, n))


def _read_one_release(ctx: base.RunContext, cik: str, f: dict, as_of: date) -> int:
    headers = _exhibit_path(cik, f["accession"], _HEADERS_NAME)
    if headers.exists():
        body = base.read_raw(headers).decode("utf-8", "replace")
    else:
        r = _sec_get(ctx, headers_url(cik, f["accession"]), missing_object=True)
        if r is None:
            retried_issues.issue(ctx, "headers_missing", f"{cik}:{f['accession']}",
                                 "the archive holds no header file")
            return 0
        body = r.content.decode("utf-8", "replace")
        base.write_raw(headers, r.content)
    name = release_exhibit(body)
    if not name:
        ctx.issue("release_not_typed", f"{cik}:{f['accession']}",
                  "the item 2.02 filing types no press-release exhibit this layer can read")
        return 0
    path = _exhibit_path(cik, f["accession"], name)
    if path.exists():
        return 0
    url = document_url(cik, f["accession"], name)
    r = _sec_get(ctx, url, missing_object=True)
    if r is None:
        ctx.issue("document_missing", f"{cik}:{f['accession']}:{name}", f"the archive holds no {name}")
        return 0
    base.write_raw_json(common.meta_path(path), {"cik": cik, "accession": f["accession"], "form": f["form"],
                                                 "exhibit": name, "release": True, "item": EARNINGS_ITEM,
                                                 "as_of": as_of.isoformat(), "url": url,
                                                 "fetched_at": time.time(), "run_id": ctx.run_id})
    base.write_raw(path, r.content)
    return 1


class Filings:
    name = NAME
    kind = KIND
    providers = (common.SEC,)
    tables: tuple[str, ...] = ()
    # The filing list and the header fields, the segment and customer rows cut from the filings, the
    # preliminary earnings dates, and through ``fundamental_company`` the tables cut to it.
    feeds = ("filing_item", "fundamental_company", "earnings_event", "segment_revenue", "customer_share",
             "earnings_reported", "earnings_report_history", "audit_flag", "peer_group")
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        rows = common.universe()
        rows += common.blank_checks() if rows else []
        companies = common.ciks(rows)
        if not companies:
            ctx.notes.append("no Tier A companies yet (no spine file)")
            return []
        # A predecessor's list and newest annual report are read as a company of their own (#749).
        companies = common.with_predecessors(ctx, rows, companies)
        filed: dict[str, set[str]] = {}
        days = sec_index.lookback(ctx, NAME, as_of, lambda: min(filter(None, map(_newest_list, companies)),
                                                                default=None))
        for f in sec_index.filings(ctx, as_of, ciks=set(companies), lookback=days):
            filed.setdefault(f["cik"], set()).add(f["accession"])
        due = sorted((c for c, accs in filed.items() if accs - _held(c)), key=int)
        # An old CIK whose list was last read before its successor's 8-K12B: the days in between are not in the index
        # window for sure, and the end of its registration is what joins the two (#2950).
        due += [c for c, day in sorted(cik_moves.to_read(rows).items())
                if c not in due and (read := _newest_list(c)) is not None and read <= day]
        new = [c for c in companies if c not in due and not _subs_raws(c)]
        out, docs = [], 0
        for cik in due + new[:NEW_PER_RUN]:
            raw = _skipping(ctx, cik, lambda cik=cik: read_list(ctx, cik, as_of), default=None)
            if raw is not None:
                out.append(raw)
                docs += read_documents(ctx, cik, raw, as_of)
        # A list already on disk that its Parquet never saw is typed again from that list, with no SEC request.
        fetched = {r.parent.name for r in out}
        untyped = [c for c in _untyped(companies) if c not in fetched]
        out += [_subs_raws(c)[-1] for c in untyped]
        ctx.notes.append(f"{len(due)} filing lists re-read, {min(len(new), NEW_PER_RUN)} new, {docs} documents"
                         + (f", {len(untyped)} stored lists typed again" if untyped else "")
                         + (f"; {len(new) - NEW_PER_RUN} new left for the next run" if len(new) > NEW_PER_RUN else "")
                         + _failed_note(ctx))
        _linkbase_note(ctx)
        _resolve_retried(ctx)
        sec_index.mark_scanned(ctx, NAME, as_of)
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        out, docs = [], 0
        rows = common.universe()
        for cik in common.with_predecessors(ctx, rows, common.ciks(rows)):
            raws = _subs_raws(cik)
            raw = raws[-1] if raws else _skipping(ctx, cik, lambda cik=cik: read_list(ctx, cik, end), default=None)
            if raw is None:
                continue
            docs += read_documents(ctx, cik, raw, end)
            # Every company this holds a list for, not only the ones fetched from this run: the rows are typed
            # from raw, so a company whose documents were already on disk still has to be rewritten to gain a
            # row shape it did not have before (the ``whole`` row, 5 Nov 2026).
            out.append(raw)
        ctx.notes.append(f"backfill: {len(out)} filing lists, {docs} documents" + _failed_note(ctx))
        _linkbase_note(ctx)
        _resolve_retried(ctx)
        self.to_parquet_all(ctx, out)

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        newest: dict[str, Path] = {}
        for raw in raws:
            cik = raw.parent.name
            if cik not in newest or raw.name > newest[cik].name:
                newest[cik] = raw
        out = []
        for cik, raw in sorted(newest.items()):
            meta = base.read_raw_json(common.meta_path(raw))
            stamps = {"source_as_of": date.fromisoformat(meta["as_of"]), "fetched_at": float(meta["fetched_at"]),
                      "run_id": meta["run_id"]}
            body = base.read_raw_json(raw)
            rows = parse(cik, body)
            filing_rows = []
            for r in rows:
                items = [i.strip() for i in str(r.get("items") or "").split(",") if i.strip()] or [None]
                filing_rows += [{**r, "item": i, **stamps} for i in items]
            segment_rows, customer_rows = self._documents(cik, rows)
            folder = common.parquet_dir(NAME) / f"cik={cik}"
            con = base.scratch_con()
            try:
                base.rows_table(con, "filings", FILING, filing_rows)
                out.append(base.write_parquet(con, "SELECT * FROM filings ORDER BY filing_date, accession, item",
                                              folder / "filings.parquet"))
                base.rows_table(con, "segments", SEGMENT, segment_rows)
                out.append(base.write_parquet(con, "SELECT * FROM segments ORDER BY axis, member",
                                              folder / "segments.parquet"))
                base.rows_table(con, "customers", CUSTOMER, customer_rows)
                out.append(base.write_parquet(con, "SELECT * FROM customers ORDER BY customer, benchmark",
                                              folder / "customers.parquet"))
                base.rows_table(con, "header", HEADER, [{**header(cik, body), **stamps}])
                out.append(base.write_parquet(con, "SELECT * FROM header", folder / "header.parquet"))
            finally:
                con.close()
        return out

    @staticmethod
    def _documents(cik: str, rows: list[dict]) -> tuple[list[dict], list[dict]]:
        """The annual report's segment and customer rows (its inline XBRL).

        No text row any more (#858): the documents are on disk for ``sec/forms`` to cut, and this layer reads them
        for their inline XBRL only. An exhibit carries none, so only the primary document is parsed. A segment row
        also names the tables of the filing's definition linkbase its member stands in (``report_tables``).
        """
        segments, customers = [], []
        f = pick(rows, ANNUAL_FORMS)
        if f is None:
            return segments, customers
        path = _doc_path(cik, f["accession"])
        if not path.exists():
            return segments, customers
        meta = base.read_raw_json(common.meta_path(path))
        html = base.read_raw(path).decode("utf-8", "replace")
        stamps = {"source_as_of": date.fromisoformat(meta["as_of"]),
                  "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
        filed = {k: f.get(k) for k in ("cik", "accession", "form", "filing_date")}
        found_segments, found_customers = ixbrl.parse(html)
        stored = stored_linkbase(cik, f["accession"])
        tables = linkbase.parse(base.read_raw(stored)) if stored is not None else {}
        segments += [{**filed, **r, "segment": r["label"], **stamps,
                      "report_tables": tables.get((r["axis"], r["label"]))} for r in found_segments]
        customers += [{**filed, **r, **stamps} for r in found_customers]
        return segments, customers

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        folder = common.parquet_dir(NAME)
        ciks = common.dirty_ciks(ctx, con)
        common.stage_glob(con, STAGING["filings"], FILING, folder, "cik=*/filings.parquet", ciks=ciks)
        common.stage_glob(con, STAGING["segments"], SEGMENT, folder, "cik=*/segments.parquet", ciks=ciks)
        common.stage_glob(con, STAGING["customers"], CUSTOMER, folder, "cik=*/customers.parquet", ciks=ciks)
        common.stage_glob(con, STAGING["header"], HEADER, folder, "cik=*/header.parquet", ciks=ciks)
        return {}

    dirty_keyed = True

    def dirty(self, ctx: base.RunContext):
        """The companies whose ``cik=<cik>`` partitions changed since the live file was built (#446)."""
        return dirty_set.keyed(ctx, self)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "accession", "item", "quality"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM filing_item", "filing_item", cols,
                                             dirty_only=common.dirty_ciks(ctx, con) is not None)
        # From the served table, not the staging: on a build over the live copy the staging holds only the dirty
        # companies, and every filing-list row is a ``kind = 'item'`` row of ``filing_item`` either way.
        as_of = con.execute("SELECT max(source_as_of) FROM filing_item WHERE kind = 'item'").fetchone()[0]
        # The table also holds the lists of blank checks and past companies, which are not Tier A (#3051).
        listed = con.execute("SELECT count(DISTINCT cik) FROM filing_item WHERE kind = 'item' "
                             "AND cik IN (SELECT cik FROM fundamental_company)").fetchone()[0]
        tier_a = con.execute("SELECT count(DISTINCT cik) FROM fundamental_company").fetchone()[0]
        recent = con.execute(f"""SELECT count(DISTINCT c.cik) FROM fundamental_company c
                                 WHERE c.submissions_as_of >= DATE '{(ctx.as_of or self.default_as_of())
                                 - timedelta(days=sec_index.LOOKBACK_DAYS)}'""").fetchone()[0]
        qualities = dict(con.execute("SELECT quality, count(*) FROM filing_item WHERE kind = 'document' "
                                     "GROUP BY 1").fetchall())
        ctx.notes.append(f"{listed} of {tier_a} Tier A companies have a filing list ({recent} read in the last "
                         f"{sec_index.LOOKBACK_DAYS} days); documents by quality: "
                         + (", ".join(f"{k} {v}" for k, v in sorted(qualities.items())) or "none"))
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": common.count(con, "filing_item", "kind = 'item'"), "added": added, "removed": removed,
                "coverage": round(listed / tier_a, 4) if tier_a else None}


DATASET = Filings()
