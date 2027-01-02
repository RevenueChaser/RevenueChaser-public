"""``sec/forms``: the sections and note blocks of the stored filings, the one dataset of the ``sec_forms`` kind.

No request leaves the box. ``sec/filings`` has already fetched every document this reads -- the newest annual
report of each company, its Annual Information Form exhibits, and the newest proxy -- so this dataset's ``fetch``
is the **cut**, and what it returns is the stale companies' documents for ``to_parquet_all`` to cut.

**Why one dataset and not two.** ``dirty.dataset_dir`` splits a name on the first ``/`` only and the build manifest
scans exactly those folders (``rcdata/build/dirty.py``), so two datasets writing into one ``parquet/sec/forms/``
would leave both manifests empty, every later build would read "nothing changed", and the served tables would
freeze after the first build with every test green. One dataset, one folder, two Parquet files -- as ``sec/filings``
holds five.

**When a company is re-cut.** ``dirty.py`` reloads Parquet into DuckDB; it does not cut. So the staleness rule is
``fetch``'s own (:func:`_stale`): a company is stale when the ``(accession, document)`` pairs on disk differ from
the ones its ``sections.parquet`` holds, or when any of its rows was written by another cutter version. That covers
the three cases nothing else triggers -- our own rule version changing, a new proxy or 40-F exhibit appearing, and
a document re-fetched under a new accession -- and a filing that legitimately yields **no** note rows (no inline
XBRL: 0.6% of the stored annual reports) does not read as stale on every run, which comparing expected rows
against stored rows would have done.

**Which cutter version.** :data:`SECTIONS_VERSION` is what this layer stores with today, and every row carries the
version that wrote it (``rules_version``). It is ``ours-2`` (#755, #756, #845): the 200,000-character cap is gone,
so a long section is stored whole and no row is ever labelled ``capped``, the five item defects are fixed, and a
40-F's business section is cut by ``ours-2``'s own rule. The suspect signals ride along, because
:func:`sec_sections.cut_flag` picks the set by version (S8, the length against the cap, is not in ``ours-2``'s).
Moving the pin again re-cuts every company in one build, with no re-fetch -- which is why it moved **before** the
first full cut rather than after it, so that pass is paid once (#845).

``module_value_chain/splitter.VERSION`` is a pin of its own, because its table carries no version column: it moved to
``ours-2`` with #847, by its own change and the owner's before/after look. ``filing_item`` holds no cut since #858.

**Which cutter.** The edgartools item cutter (``cutter.py``, #754; the owner's decision A of 12 Nov 2026, wired
on his word of 24 Nov 2026, pin 6.5.0) cuts the business section of a 10-K (Item 1) and of a 20-F (Item 4);
:mod:`cut` maps its answer file. A document it cannot cut, or whose section it does not find, gets our own
``ours-2`` cut as before, with ``method`` saying which one it is (``edgartools`` or ``header``). A 40-F and a
10-KT have no edgartools vocabulary and stay on ``ours-2``. ``RC_SEC_FORMS_CUTTER=header`` is the rollback: no
worker is started and the rows are labelled ``ours-2`` again. Every row carries :func:`rows_version`, so a
switch either way re-cuts every company, and the readers that pin the label refuse a half-done re-cut.
"""
from __future__ import annotations

import os
import queue
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
from pathlib import Path

import duckdb

from ... import sec_forms_label, sec_notes, sec_sections
from .. import base
from .. import dirty as dirty_set
from ..fundamentals import common, filings
from . import KIND, cut, cutter

NAME = "sec/forms"
#: The dataset whose stored documents this cuts. Its path rules are its own: the private helpers below are
#: imported from it rather than re-derived, so a change to where it stores a document cannot silently split them.
SOURCE = filings.NAME

SECTION_TABLE = "filing_section"
NOTE_TABLE = "filing_note"
SECTIONS_PARQUET = "sections.parquet"
NOTES_PARQUET = "notes.parquet"

WHOLE, PROXY, BUSINESS = "whole", "proxy", "business"
#: The earnings press release: the EX-99.1 exhibit of an 8-K item 2.02 filing, stored whole as its own
#: section (#1214). It is management's own words about the quarter, which is what the Earnings board's R8
#: reads; nothing is cut out of it, so its ``method`` is ``uncut`` and its span is the whole document.
RELEASE = "release"
#: How a section was found, so a weak method can be withdrawn on its own: the document uncut, the line-start item
#: header, or a 40-F's Annual Information Form.
UNCUT, HEADER, AIF = "uncut", "header", "aif"
#: A business section cut by edgartools (:mod:`cut`).
EDGARTOOLS = "edgartools"
#: An edgartools cut shorter than 1/SHORT_RATIO of a clean cut of ours is not served (see :func:`sections_of`).
SHORT_RATIO = 10
#: Companies cut at once, each with its own edgartools worker process (avo, 1 Dec 2026: the 6.5.0 recut on ci-box's
#: 4 vCPU). Threads are enough: the cut itself runs in the worker process. 1, the default, is the one loop as before.
WORKERS_ENV = "RC_SEC_FORMS_WORKERS"
SECTIONS = (WHOLE, PROXY, BUSINESS, RELEASE)

#: The cutter version this layer stores sections with, and the note reader's own version. Both ride on every row.
SECTIONS_VERSION = sec_sections.OURS_2
NOTES_VERSION = sec_notes.NOTES_VERSION


def rows_version() -> str:
    """The label on every section row this run writes: :data:`sec_sections.FORMS_ROWS_VERSION` with the
    edgartools cutter on, :data:`SECTIONS_VERSION` on the ``header`` rollback."""
    cutter.mode()                           # an unknown mode fails the run here, before any row is labelled
    return sec_forms_label.forms_rows_version()

_STAMPS = [("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
#: One row per (filing, document, section). ``document`` is in the key because one accession can hold more than
#: one document this cuts: a 40-F's AIF exhibit is a second one, and its ``business`` row is not the primary
#: document's.
SECTION = [("cik", "TEXT"), ("accession", "TEXT"), ("document", "TEXT"), ("form", "TEXT"), ("filing_date", "DATE"),
           ("report_date", "DATE"), ("section", "TEXT"), ("text", "TEXT"), ("chars", "INTEGER"),
           ("quality", "TEXT"), ("start_char", "INTEGER"), ("end_char", "INTEGER"), ("method", "TEXT"),
           ("rules_version", "TEXT")] + _STAMPS
#: One row per (filing, document, text block). The columns after ``filing_date`` are ``sec_notes.Note.row``'s own.
NOTE = [("cik", "TEXT"), ("accession", "TEXT"), ("document", "TEXT"), ("form", "TEXT"), ("filing_date", "DATE"),
        ("concept", "TEXT"), ("taxonomy", "TEXT"), ("local_name", "TEXT"), ("kind", "TEXT"), ("seq", "INTEGER"),
        ("top_level", "BOOLEAN"), ("parent_seq", "INTEGER"), ("context_ref", "TEXT"), ("period_end", "DATE"),
        ("text", "TEXT"), ("chars", "INTEGER"), ("rules_version", "TEXT")] + _STAMPS
SCHEMAS = {SECTION_TABLE: SECTION, NOTE_TABLE: NOTE}


# ── the documents on disk ───────────────────────────────────────────────────────────────────────────────────────

#: What a stored document is, for :func:`sections_of`: the filing's own document, a 40-F's Annual Information
#: Form exhibit, or an earnings press release. Falsy for the primary document, so "is this an exhibit" still reads
#: as a truth test.
PRIMARY, AIF_DOC, RELEASE_DOC = "", "aif", "release"


def _documents(cik: str, f: dict) -> list[tuple[dict, Path, str]]:
    """One annual or proxy filing's stored documents: its primary one, and a 40-F's stored exhibits."""
    primary = filings._doc_path(cik, f["accession"])
    out = [(f, primary, PRIMARY)] if primary.exists() else []
    if f["form"] == "40-F":
        out += [(f, p, AIF_DOC) for p in filings.stored_exhibits(cik, f["accession"], f.get("primary_document"))]
    return out


def targets(cik: str) -> list[tuple[dict, Path, str]]:
    """``(filing, document, kind)`` for every stored document of ``cik`` this layer cuts (:data:`PRIMARY`,
    :data:`AIF_DOC`, :data:`RELEASE_DOC`).

    The same choice ``sec/filings`` fetched them with (its ``pick`` and ``pick_release``: the newest annual
    report, the newest proxy and the newest 8-K item 2.02 press release, an amendment never counting), read from
    the newest stored submissions list. The dates come from that list and
    not from a document's ``.meta.json``, which carries only ``cik``, ``accession``, ``form``, ``as_of``, ``url``
    and the run stamps -- no ``filing_date`` and no ``report_date``.

    When nothing of the newest annual report (or proxy) is on disk yet, the newest one that is stands in for it: a
    company is cut whole, so leaving it out would drop the rows it already serves (#2431 SC050-P6i-I2).
    """
    raws = filings._subs_raws(cik)
    if not raws:
        return []
    rows = filings.parse(cik, base.read_raw_json(raws[-1]))
    out: list[tuple[dict, Path, str]] = []
    for forms in (filings.ANNUAL_FORMS, filings.PROXY_FORMS):
        f = filings.pick(rows, forms)
        if f is None:
            continue
        found = _documents(cik, f)
        if not found:
            f = filings.pick([r for r in rows if r["form"] in forms and _documents(cik, r)], forms)
            found = _documents(cik, f) if f is not None else []
        out += found
    release = filings.pick_release(rows)
    if release is not None:
        path = filings.stored_release(cik, release["accession"])
        if path is not None:
            out.append((release, path, RELEASE_DOC))
    return out


#: What every Annual Information Form says of itself; the 87 genuine by-number exhibits of the 13 Dec copy all do.
_AIF_TITLE = re.compile(r"annual\s+information\s+form", re.I)


def _quality(text: str) -> str:
    """A whole document's or an exhibit's quality: its length is the filer's, so only "is there text" is judged."""
    if not text:
        return "missing"
    return "ok" if len(text) >= sec_sections.MIN_ITEM_CHARS else "short"


def _span(whole: str, part: str) -> tuple[int | None, int | None]:
    """Where ``part`` sits in ``whole``, or ``(None, None)``.

    shortcut: found by searching for the cut text, so a cut the rule altered -- a capped one -- has no span;
    upgrade when ``ours-2`` returns the offsets of its own cut.
    """
    # An empty cut sits nowhere, and ``find("")`` answers 0: without this the row of a cut that found no section
    # (#843) would claim the document's first character.
    if not part:
        return (None, None)
    i = whole.find(part)
    return (i, i + len(part)) if i >= 0 else (None, None)


def _flag(quality: str, text: str, item: str | None, form: str, *, aif: bool = False) -> str:
    """``quality`` with :data:`SECTIONS_VERSION`'s own ``;suspect`` flags (#835).

    Every business row carries them, not the 40-F's alone: ``module_relatedness.locator.asks`` and Value Chain
    read this column, and a 10-K whose cut is wrong but labelled ``ok`` is the case the flags exist for -- 24 of
    the 29 wrong cuts of the 10-K reading report were labelled ``ok``. Which signals a version defines is
    :attr:`sec_sections.Rule.item_signals` and :attr:`sec_sections.Rule.aif_signals`, so the row's
    ``rules_version`` says what was computed -- for a row written after #838, which is what split the two.

    ``aif`` is True for the one row this layer cuts with :func:`sec_sections.cut_aif_business`, because which
    cutter made the text is what picks the set and the form string does not say it (#838).
    """
    return sec_sections.cut_flag(quality, text, item, form, version=SECTIONS_VERSION, aif=aif)


def sections_of(html: str, form: str, *, exhibit: bool = False, by_name: object = None,
                release: bool = False, edgartools: tuple[str, str] | None = None) -> list[tuple]:
    """``(section, text, quality, method, start_char, end_char)`` per section of one document.

    An exhibit is the business description on its own, so its whole text is the section and the 10-K item cuts do
    not apply to it (as ``sec/filings`` reads it today). A press release is likewise one uncut row, of its own
    section (#1214): it is not a periodic report, so neither the item cuts nor the note reader have anything to
    say about it. A proxy is one uncut ``proxy`` row; every other form gives
    the uncut ``whole`` row plus the business row its own rule cuts -- empty text and the cutter's label when the
    rule found no section (#843), so ``method`` names the cutter that ran and not a cut that was made.

    ``edgartools`` is edgartools' ``(text, quality)`` for this document's business section (:func:`cut.business`),
    when it found one; it replaces our own cut of a 10-K or a 20-F, unless it is doubtful and ours is clean. Its text
    is edgartools' own and not a substring of ``strip_html``'s, so it has no span.
    """
    text = sec_sections.strip_html(html)
    if release:
        return [(RELEASE, text, _quality(text), UNCUT, None, None)]
    if exhibit:
        if by_name is False and not _AIF_TITLE.search(text):
            # #2273 item 16 (MR01 P6-F3): an exhibit chosen by its number that never names an Annual Information
            # Form is not one. 2 of 89 such rows on the 13 Dec copy, both officer certifications (Galiano, TELUS),
            # and one company profile was read from one. An empty row with the cutter's label, as for a cut that
            # found nothing (#843): the profile then reads the 40-F itself.
            return [(BUSINESS, "", "missing", AIF, None, None)]
        # Chosen by its number alone, which is one filer's layout: say so on the row rather than letting a guess
        # read like a real Annual Information Form (``sec/filings`` carries the same flag).
        quality = "by_number" if by_name is False else _quality(text)
        return [(BUSINESS, text, quality, AIF, None, None)]
    if str(form) in filings.PROXY_FORMS:
        return [(PROXY, text, _quality(text), UNCUT, None, None)]
    out: list[tuple] = [(WHOLE, text, _quality(text), UNCUT, None, None)]
    if str(form).upper() == "40-F":
        # The item rules know a 10-K's Item 1 and a 20-F's Item 4; a Canadian 40-F has neither, so its business
        # section is the Annual Information Form block when the primary document keeps one.
        aif = sec_sections.cut_aif_business(text, version=SECTIONS_VERSION)
        if aif:
            out.append((BUSINESS, aif, _flag("ok", text, aif, form, aif=True), AIF, *_span(text, aif)))
        return out
    item, quality = sec_sections.cut_item(text, form, version=SECTIONS_VERSION)
    # An empty cut is a row too, with the cutter's own label -- as ``filing_item`` writes it (#843). ``crossref``
    # says "the section is in another document, do not look" and ``missing`` "nothing was found here"; with no row
    # at all a reader cannot tell either from "not cut yet", and ``module_relatedness.locator.asks`` takes the
    # ``missing`` path and pays for a locator call that cannot find anything (#841). 22 of the 42 ``crossref``
    # cuts of the 5,131 stored annual reports have an empty body (13 Nov 2026), so they are all of them that
    # reach a reader. The text is "" and not NULL, because ``chars`` is its length and the readers concatenate.
    item = item or ""
    ours = _flag(quality, text, item, form)
    # A doubtful edgartools cut (low confidence or a warning) never replaces a clean cut of our own: the 24 Nov 2026
    # full pass found confidence-0.5 cuts that were a table of contents or a pointer.
    # A ``crossref`` cut says "the section is in another document": that is what a reader must see, and edgartools'
    # text of this one is the pointer (the review of #1492 named MCD, HSBC and VOD among the 42 such documents).
    # And a cut under a tenth of a clean cut of ours is not the section: the 24 Nov 2026 re-cut served AstraZeneca's
    # 20-F Item 4 as 3,820 chars of its cash-flow statement (ours 114,937) at confidence 0.95, with no warning.
    short = len(edgartools[0]) * SHORT_RATIO < len(item) if edgartools is not None else False
    if edgartools is not None and not (ours.startswith("crossref")
                                       or (ours == "ok" and (cut.SUSPECT in edgartools[1] or short))):
        out.append((BUSINESS, edgartools[0], edgartools[1], EDGARTOOLS, None, None))
        return out
    out.append((BUSINESS, item, ours, HEADER, *_span(text, item)))
    return out


# ── what the Parquet tree already holds ─────────────────────────────────────────────────────────────────────────

def _glob(name: str) -> str | None:
    """The ``read_parquet`` glob over every company's ``name`` partition, or None when none exists yet."""
    folder = common.parquet_dir(NAME)
    pattern = f"cik=*/{name}"
    if not any(folder.glob(pattern)):
        return None
    return f"read_parquet({base.sql_path(folder / pattern)}, union_by_name = true)"


def held() -> tuple[dict[str, set[tuple[str, str]]], set[str]]:
    """``({cik: {(accession, document)}}, the CIKs holding a row of another cutter version)``.

    One query per Parquet file over the whole tree, not one read per company.
    """
    docs: dict[str, set[tuple[str, str]]] = {}
    old: set[str] = set()
    current = rows_version()
    retry = current == sec_sections.FORMS_ROWS_VERSION
    con = base.scratch_con()
    try:
        src = _glob(SECTIONS_PARQUET)
        if src:
            for cik, accession, document, version, section, method, form in con.execute(
                    f"SELECT cik, accession, document, rules_version, section, method, form FROM {src}").fetchall():
                docs.setdefault(str(cik), set()).add((str(accession), str(document)))
                if str(version) != current:
                    old.add(str(cik))
                elif (retry and section == BUSINESS and method == HEADER and str(form).upper() in cut.BUSINESS_ITEM
                      and cutter.pending(str(accession))):
                    old.add(str(cik))       # the cutter still has attempts at it: our own cut is a stand-in
        src = _glob(NOTES_PARQUET)
        if src:
            for cik, version in con.execute(
                    f"SELECT DISTINCT cik, rules_version FROM {src}").fetchall():
                if str(version) != NOTES_VERSION:
                    old.add(str(cik))
    finally:
        con.close()
    return docs, old


#: How many company partitions one ``INSERT`` of :meth:`Forms.build` loads (#1177). A whole build loaded every
#: partition in one statement, so one sort carried the whole corpus' texts: a ``filing_section`` row holds the
#: document's own text, the business section cut out of it, or a proxy, none of them capped since ``ours-2``, and
#: the stored annual reports alone are ~2.7 GB of text. DuckDB pins a sort's string blocks, so there is nothing
#: for it to evict and the spill folder does not save it -- the build of 20 Nov 2026 07:05 CET ended on
#: ``failed to pin block of size 612.0 KiB (4.5 GiB/4.5 GiB used)`` after 6,590 s. In runs of this many the peak
#: is a batch of companies' filings, whatever the corpus grows to, and the rows land in the same order.
LOAD_BATCH = 100


def _batches(files: list[Path]) -> list[list[Path]]:
    """``files`` in ``cik`` order, in runs of at most :data:`LOAD_BATCH`.

    The order is the ``cik`` column's own -- it is TEXT, so ``'100'`` comes before ``'99'`` -- and each batch is
    then sorted by the same three columns, so the rows reach the table in exactly the order the one global
    ``ORDER BY cik, accession, document`` gave them. ``_partitions``' own order is not that one (it sorts the
    named CIKs by number), which is why the key is read from the partition folder here.
    """
    ordered = sorted(files, key=lambda p: p.parent.name.split("=", 1)[-1])
    return [ordered[i:i + LOAD_BATCH] for i in range(0, len(ordered), LOAD_BATCH)]


def _partitions(name: str, ciks: frozenset[str] | None) -> list[Path]:
    folder = common.parquet_dir(NAME)
    if ciks is None:
        return sorted(folder.glob(f"cik=*/{name}"))
    return [p for c in sorted(ciks, key=int) if (p := folder / f"cik={c}" / name).exists()]


def _predecessor_rows(con: duckdb.DuckDBPyConnection, table: str, ciks: frozenset[str] | None) -> int:
    """A predecessor's annual-report rows of ``table``, served under its successor's CIK (#749); how many rows.

    A reorganised company files its first annual report under the new CIK only a year later (ExxonMobil Holdings:
    its FY2025 10-K is under CIK 34088), so until then its newest annual report is the predecessor's. **The guard:**
    only while the successor holds no annual-report row of its own in ``table``; a proxy is never copied. The copy
    keeps the predecessor's accession, form and filing date, which say who filed it. On a dirty build only a dirty
    successor reaches here, whose rows were just cleared (``dirty_ciks`` adds a successor whose predecessor changed).
    """
    pairs = common.predecessor_ciks()
    if ciks is not None:
        pairs = {c: p for c, p in pairs.items() if c in ciks}
    links = [(cik, pre) for cik, pres in pairs.items() for pre in pres]
    if not links:
        return 0
    cols = ", ".join(f't."{c}"' for c, _ in SCHEMAS[table] if c != "cik")
    annual = ", ".join(f"'{f}'" for f in filings.ANNUAL_FORMS)
    before = con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
    con.execute(f"""
        INSERT INTO "{table}"
        SELECT m.cik, {cols}
        FROM "{table}" t JOIN (SELECT unnest(?) AS cik, unnest(?) AS pre) m ON t.cik = m.pre
        WHERE t.form IN ({annual})
          AND m.cik NOT IN (SELECT cik FROM "{table}" WHERE form IN ({annual}))""",
                [[c for c, _ in links], [p for _, p in links]])
    return con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] - before


def dirty_ciks(ctx: base.RunContext) -> frozenset[str] | None:
    """The companies a build on the live copy reloads; None for a whole build.

    This layer's own, not ``fundamentals/common.dirty_ciks``: that one is hard-wired to ``fundamental_company``
    and to the fundamentals sources' keys.
    """
    plan = getattr(ctx, "incremental", None)
    if plan is None:
        return None
    d = plan.dirty.get(NAME)
    if d is None or d.all:
        return None
    keys = set(d.keys)
    # A successor serves its predecessor's cut (``_predecessor_rows``), so a changed predecessor rebuilds it (#749).
    keys |= {cik for cik, pres in common.predecessor_ciks().items() if keys & set(pres)}
    return frozenset(keys)


def _by_version(con: duckdb.DuckDBPyConnection, table: str) -> dict[str, int]:
    return {str(v): int(n) for v, n in con.execute(
        f"SELECT rules_version, count(*) FROM {table} GROUP BY 1 ORDER BY 1").fetchall()}


def _counts(by_version: dict[str, int]) -> str:
    return ", ".join(f"{v} {n}" for v, n in by_version.items()) or "none"


def workers() -> int:
    """``RC_SEC_FORMS_WORKERS`` as a count of at least 1; unset or not a number is 1."""
    try:
        return max(1, int(os.environ.get(WORKERS_ENV, "1")))
    except ValueError:
        return 1


class _Edgartools:
    """The edgartools cutter for one ``to_parquet`` call, started on the first document it has a vocabulary for.

    Off (``on`` False, the ``header`` rollback) it answers None for every document and starts nothing. On, a
    :class:`cutter.CutterUnusable` -- no venv, the wrong pin, five failures in a row -- fails the run, as the cutter
    is built to: a missing venv must not quietly label every row ``ours-2`` cut as an edgartools one.
    """

    def __init__(self, on: bool):
        self.on = on
        self.cutter: cutter.Cutter | None = None
        self.fallback = 0         # 10-K / 20-F documents served with our own cut: not cut, or no business section

    def __enter__(self) -> "_Edgartools":
        return self

    def __exit__(self, *exc: object) -> None:
        if self.cutter is not None:
            self.cutter.close()

    def business(self, accession: str, path: Path, form: str) -> tuple[str, str] | None:
        if not self.on or str(form).upper() not in cut.BUSINESS_ITEM:
            return None
        if self.cutter is None:
            # The corpus root: ``<documents>/<cik>/<accession>...``, read only to tell a gone mount from one file.
            self.cutter = cutter.Cutter(corpus_root=path.parents[1])
        answer = self.cutter.cut(accession, path, form)
        found = cut.business(answer, form) if answer is not None else None
        if found is None:
            self.fallback += 1
        return found


class Forms:
    name = NAME
    kind = KIND
    providers = (common.SEC,)
    tables: tuple[str, ...] = (SECTION_TABLE, NOTE_TABLE)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True
    dirty_keyed = True
    honours_scope = True              # a request's ``names``: those companies are cut again, whatever they hold

    def default_as_of(self) -> date:
        from ....core import calendar
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        """The stale companies' documents. No network: see the module docstring."""
        rows = common.universe()
        companies = common.ciks(rows)
        if not companies:
            ctx.notes.append("no companies yet (no spine file)")
            return []
        forced: set[str] = set()
        scope = getattr(ctx, "scope", None)
        if scope and scope.names:
            # A request that names tickers cuts those companies again even when their Parquet looks current
            # (#2273 item 16): a targeted re-cut after a rule fix, with no file moved by hand. Tiers narrow nothing.
            asked = set(scope.names)
            rows = [r for r in rows if str(r.get("ticker") or "").upper() in asked]
            companies = common.ciks(rows)
            if not companies:
                raise base.NothingInScope(f"no company of the universe for {scope.text()}")
            if missing := asked - {str(r.get("ticker") or "").upper() for r in rows}:
                ctx.notes.append(f"not in the universe: {', '.join(sorted(missing))}")
        companies = common.with_predecessors(ctx, rows, companies)
        if scope and scope.names:
            forced = set(companies)       # a named successor's predecessors too, whose cut it serves (#749)
        docs, old = held()
        # The build serves every partition, so a company that left the universe is brought to the current rules too
        # (#2273 item 22), but only from every document its rows came from: its rows are never dropped here.
        left = set() if forced else old - set(companies)
        companies = companies + sorted(left, key=int)
        out: list[Path] = []
        stale = kept = 0
        for cik in companies:
            ctx.check_pause()
            found = targets(cik)
            have = {(f["accession"], p.name) for f, p, _ in found}
            if cik in left and not (found and docs.get(cik, set()) <= have):
                kept += 1
                continue
            if not found:
                continue
            if have == docs.get(cik, set()) and cik not in old and cik not in forced:
                continue
            out += [p for _, p, _ in found]
            stale += 1
        ctx.notes.append(f"{stale} of {len(companies)} companies to cut, {len(out)} documents "
                         f"(sections {rows_version()}, notes {NOTES_VERSION})")
        if kept:
            ctx.notes.append(f"{kept} companies outside the universe keep an older cut: "
                             "their rows came from a document that is gone or no longer picked")
        return out

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        """Cut every company that has a stored document, whatever its Parquet holds."""
        out: list[Path] = []
        rows = common.universe()
        for cik in common.with_predecessors(ctx, rows, common.ciks(rows)):
            ctx.check_pause()
            out += [p for _, p, _ in targets(cik)]
        ctx.notes.append(f"backfill: {len(out)} documents")
        self.to_parquet_all(ctx, out)

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        """Cut every document of each company ``raws`` names and write its two partitions.

        A company's partition is rewritten whole from its documents on disk, not merged: the cut is a pure function
        of the document and the rule version, so there is nothing of an older run to keep.
        """
        counts: dict = {}
        out: list[Path] = []
        version = rows_version()
        ciks = sorted({Path(r).parent.name for r in raws}, key=int)
        on = version == sec_sections.FORMS_ROWS_VERSION
        n = max(1, min(workers(), len(ciks)))
        with ExitStack() as stack:
            pool = [stack.enter_context(_Edgartools(on)) for _ in range(n)]
            if n == 1:
                for cik in ciks:
                    out += self._cut_company(ctx, cik, counts, version, pool[0])
            else:
                out += self._cut_parallel(ctx, ciks, counts, version, pool)
        started = [items.cutter for items in pool if items.cutter is not None]
        if started:
            ctx.notes.append(f"edgartools: {sum(c.cut_now for c in started)} cut, "
                             f"{sum(c.cached for c in started)} cached, {sum(c.empty for c in started)} empty, "
                             f"{sum(len(c.failed) for c in started)} failed, "
                             f"{sum(i.fallback for i in pool)} on ours-2"
                             + (f" ({n} workers)" if n > 1 else ""))
        if counts:
            ctx.notes.append("note reader: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        return out

    def _cut_parallel(self, ctx: base.RunContext, ciks: list[str], counts: dict, version: str,
                      pool: list["_Edgartools"]) -> list[Path]:
        """``_cut_company`` for ``len(pool)`` companies at once. Each company is one partition of its own and each
        document one answer file of its own, so no two threads write the same file. A cutter is lent to one
        thread at a time; the pause is read here, in the run's own thread, and stops what has not started."""
        free: queue.Queue = queue.Queue()
        for items in pool:
            free.put(items)

        def one(cik: str) -> tuple[list[Path], dict]:
            items, mine = free.get(), {}
            try:
                return self._cut_company(ctx, cik, mine, version, items, pause=False), mine
            finally:
                free.put(items)

        out: list[Path] = []
        ex = ThreadPoolExecutor(len(pool), thread_name_prefix="sec-forms-cut")
        try:
            for paths, mine in ex.map(one, ciks):
                ctx.check_pause()
                out += paths
                for k, v in mine.items():
                    counts[k] = counts.get(k, 0) + v
        finally:
            ex.shutdown(wait=True, cancel_futures=True)   # a pause or a failure: no new company starts
        return out

    def _cut_company(self, ctx: base.RunContext, cik: str, counts: dict, version: str,
                     items: "_Edgartools", pause: bool = True) -> list[Path]:
        """One company's two partitions, rewritten whole from its documents on disk."""
        out: list[Path] = []
        if pause:
            ctx.check_pause()
        sections, notes = [], []
        for f, path, kind in targets(cik):
            meta = base.read_raw_json(common.meta_path(path))
            stamps = {"source_as_of": date.fromisoformat(meta["as_of"]),
                      "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            filed = {"cik": cik, "accession": f["accession"], "document": path.name, "form": f["form"],
                     "filing_date": f["filing_date"]}
            html = base.read_raw(path).decode("utf-8", "replace")
            et = items.business(f["accession"], path, f["form"]) if kind == PRIMARY else None
            for section, text, quality, method, start, end in sections_of(
                    html, f["form"], exhibit=kind == AIF_DOC, by_name=meta.get("by_name"),
                    release=kind == RELEASE_DOC, edgartools=et):
                sections.append({**filed, "report_date": f.get("report_date"), "section": section,
                                 "text": text, "chars": len(text), "quality": quality, "start_char": start,
                                 "end_char": end, "method": method, "rules_version": version,
                                 **stamps})
            if kind == PRIMARY and f["form"] in filings.ANNUAL_FORMS:
                for n in sec_notes.parse(html, counts)[0]:
                    # ``Note.row`` keys its row by an int CIK; this layer stores TEXT, as ``filing_item`` does,
                    # so ``filed`` overwrites that one column and adds the form and the filing date.
                    notes.append({**n.row(cik, f["accession"], path.name), **filed, **stamps})
        folder = common.parquet_dir(NAME) / f"cik={cik}"
        con = base.scratch_con()
        try:
            base.rows_table(con, "sections", SECTION, sections)
            out.append(base.write_parquet(con, "SELECT * FROM sections ORDER BY accession, document, section",
                                          folder / SECTIONS_PARQUET))
            base.rows_table(con, "notes", NOTE, notes)
            out.append(base.write_parquet(con, "SELECT * FROM notes ORDER BY accession, document, seq",
                                          folder / NOTES_PARQUET))
        finally:
            con.close()
        return out

    def rules_state(self) -> str:
        """The predecessor pairs: a successor with no document of its own has no partition that could mark it, so a
        new pair reloads the two tables (#2950: SYY's annual-report text would have stayed under its old CIK)."""
        return common.pairs_state()

    def dirty(self, ctx: base.RunContext):
        """The companies whose ``cik=<cik>`` partitions changed since the live file was built (#446)."""
        return dirty_set.keyed(ctx, self)

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        ciks = dirty_ciks(ctx)
        rows: dict[str, int] = {}
        for table, schema, partition in ((SECTION_TABLE, SECTION, SECTIONS_PARQUET),
                                         (NOTE_TABLE, NOTE, NOTES_PARQUET)):
            cols = ", ".join(f'"{c}"' for c, _ in schema)
            if ciks is None:
                # None is a fresh file **or** a recode on the live copy (``dirty.ALL``, this file's own code changed):
                # the live copy already holds the table, so it is reloaded whole rather than CREATEd over (#2173).
                con.execute(f"DROP TABLE IF EXISTS {table}")
                con.execute("CREATE TABLE {} ({})".format(
                    table, ", ".join(f'"{c}" {t}' for c, t in schema)))
            elif ciks:
                con.execute(f"DELETE FROM {table} WHERE cik IN "
                            f"({', '.join(repr(c) for c in sorted(ciks, key=int))})")
            # One statement per batch of companies, not one over the whole tree: see :data:`LOAD_BATCH`.
            for files in _batches(_partitions(partition, ciks)):
                src = f"read_parquet([{', '.join(base.sql_path(f) for f in files)}], union_by_name = true)"
                con.execute(f"INSERT INTO {table} SELECT {cols} FROM {base.with_all(con, schema, src)} "
                            "ORDER BY cik, accession, document")
            _predecessor_rows(con, table, ciks)
            rows[table] = con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
        return rows

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        """The build's own report.

        The rows per ``rules_version`` go in the **note**, not in a field of their own: a ``dataset_check`` row
        carries only ``ops.CHECK_FIELDS``, so a dict key here would be dropped on the way to the screen. They are
        what makes a half-migrated table visible rather than inferred -- after ``ours-2`` lands, two versions in
        that line means the re-cut has not finished.
        """
        keys = ["cik", "accession", "document", "section", "rules_version"]
        added, removed = base.compare_with_live(con, KIND, SECTION_TABLE, keys)
        by_version = _by_version(con, SECTION_TABLE)
        notes_by_version = _by_version(con, NOTE_TABLE)
        companies = con.execute(f"SELECT count(DISTINCT cik) FROM {SECTION_TABLE}").fetchone()[0]
        as_of = con.execute(f"SELECT max(source_as_of) FROM {SECTION_TABLE}").fetchone()[0]
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": sum(by_version.values()), "added": added, "removed": removed,
                "note": f"{companies} companies; sections {_counts(by_version)}; "
                        f"notes {_counts(notes_by_version)}"}


DATASET = Forms()
