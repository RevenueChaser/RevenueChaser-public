"""The ``sec_forms`` serving kind (#757): the two tables, the four needs, and the staleness rule that decides
which company is cut again.

The build is driven the way production drives it -- ``sec/filings`` fetches the documents, then ``sec/forms`` cuts
what is on disk -- because the one trap this layer can fall into is invisible from a unit call: two datasets
writing into one ``parquet/sec/forms/`` folder would leave both build manifests empty, every later build would
read "nothing changed", and the served tables would freeze after the first build with every test green. So the
incremental test below adds a filing and asserts it **reaches the served table**.
"""
from __future__ import annotations

import shutil
from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build import base, dirty, due
from revenuechaser.rcdata.build.fundamentals import common, filings
from revenuechaser.rcdata.build.sec_forms import forms
from revenuechaser.rcdata.needs import serve

from . import fund_fixture as fx
from . import sec_notes_fixture as nf

AS_OF = "2026-10-28"
LATER = date(2026, 10, 29)
MSFT = "789019"
NEW_K = "0000789019-26-000100"


@pytest.fixture
def sec(monkeypatch, http_mock):
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    fx.spine()
    return http_mock


def q(sql: str, *params) -> list[tuple]:
    con = serving.open_read("sec_forms")
    try:
        return con.execute(sql, list(params)).fetchall()
    finally:
        con.close()


def annual(body_chars: int = 5_000) -> str:
    """A 10-K the item cutter can cut **and** the note reader can read: the note fixture's inline-XBRL header and
    its one continued debt note, then the item headings and the business body."""
    return nf.CONTINUED.replace("\n</body></html>", fx.ten_k(body_chars).split("<body>", 1)[1])


def _stored(sec, rows=None, documents=None, release_html=None) -> None:
    """The documents on disk, fetched by ``sec/filings`` as in production."""
    fx.filing_routes(sec, {MSFT: fx.submissions(789019, rows or fx.MSFT_FILINGS, "MICROSOFT CORP")},
                     {"msft-10k.htm": annual(), "msft-def14a.htm": fx.proxy(), **(documents or {})},
                     release_html=release_html)
    fx.run(filings.NAME, mode="backfill", to=AS_OF)


def _refiled(sec, rows, documents) -> None:
    """A later day's filing list and the documents it names, on disk.

    ``sec/filings`` keeps the list it already stored (``_subs_raws``), so running its backfill again re-reads the
    old one and a new filing never arrives. A later day's run is what fetches a new list, and this is that run's
    steps -- except that the **list is written rather than answered**: ``HttpMock`` serves the first route whose
    substring matches the URL, so a second route for the submissions URL can never win over the one the first run
    added. The documents are new URLs, so those are ordinary routes.
    """
    for name, html in documents.items():
        sec.add(f"/{name}", html)
    raw = filings._subs_dir(MSFT) / f"{LATER.isoformat()}.json.gz"
    base.write_raw_json(common.meta_path(raw), {"cik": MSFT, "as_of": LATER.isoformat(), "fetched_at": 2.0,
                                                "run_id": "t-refiled"})
    base.write_raw_json(raw, fx.submissions(789019, rows, "MICROSOFT CORP"))
    ctx = base.RunContext(run_id="t-refiled", dataset="test")
    filings.read_documents(ctx, MSFT, raw, LATER)
    filings.DATASET.to_parquet_all(ctx, [raw])


def _cut(**params) -> dict:
    check = fx.run(forms.NAME, AS_OF, **params)
    return check


# ── a fresh build ───────────────────────────────────────────────────────────────────────────────────────────────

def test_a_fresh_build_serves_the_sections_with_the_method_that_found_each(sec):
    _stored(sec)
    check = _cut()
    assert check["result"] != "failed", check.get("note")
    assert dict(q("SELECT section, method FROM filing_section WHERE cik = ? ORDER BY section", MSFT)) == {
        "business": forms.HEADER, "proxy": forms.UNCUT, "whole": forms.UNCUT,
        # The earnings press release of the stored 8-K item 2.02 filing, cut whole (#1214).
        "release": forms.UNCUT}
    # Every row says which rule wrote it, so a half-finished migration to ``ours-2`` is visible, not inferred.
    assert q("SELECT DISTINCT rules_version FROM filing_section") == [(forms.SECTIONS_VERSION,)]
    assert f"sections {forms.SECTIONS_VERSION} {check['rows']}" in check["note"], check["note"]


def test_the_press_release_is_one_uncut_row_and_the_item_cutter_never_sees_it(sec):
    """The release short-circuits the cut, so an exhibit that *looks* like an annual report is still one row.

    A press release is prose the filer wrote, not a form with items, and ``sec/forms`` cuts it whole
    (``sections_of(..., release=True)``). The trap this pins: the 8-K's own accession must not gain a ``business``
    or ``whole`` row, which is what would happen if the kind were ignored and the item cutter ran over the
    exhibit. The fixture's release therefore carries the very headings the item rule looks for -- and the 10-K's
    own rows, under its own accession, are untouched beside it.
    """
    _stored(sec, release_html="<html><body><p>Item 1. Business</p><p>PART I</p><p>Item 1. Business</p>"
                              "<p>Revenue grew 18%. " + "We remain confident in the year ahead. " * 200
                              + "</p><p>Item 1A. Risk Factors</p></body></html>")
    assert _cut()["result"] != "failed"
    # ``document`` is the stored file's name, as every row of this table carries it: ``<accession>.<name>.gz`` for
    # an exhibit, ``<accession>.html.gz`` for a filing's primary document. So the name itself is the evidence that
    # the row was cut from the typed exhibit and not from the 8-K's own document.
    rows = q("SELECT section, document, method, chars > 0 FROM filing_section "
             "WHERE cik = ? AND accession = ? ORDER BY section", MSFT, fx.EIGHT_K)
    assert rows == [("release", f"{fx.EIGHT_K}.{fx.RELEASE_EXHIBIT}.gz", forms.UNCUT, True)], rows
    (text,), = q("SELECT text FROM filing_section WHERE cik = ? AND accession = ?", MSFT, fx.EIGHT_K)
    assert "Revenue grew 18%" in text and "Item 1. Business" in text, "the exhibit is served whole"
    # The annual report's accession still gets both rows the cut gives it.
    assert sorted(r[0] for r in q("SELECT section FROM filing_section WHERE cik = ? AND accession = ?",
                                  MSFT, fx.K25)) == ["business", "whole"]


def test_the_business_row_is_the_item_and_its_span_in_the_whole_document(sec):
    _stored(sec)
    _cut()
    whole, = q("SELECT text FROM filing_section WHERE cik = ? AND section = 'whole'", MSFT)
    item, chars, start, end = q("SELECT text, chars, start_char, end_char FROM filing_section "
                                "WHERE cik = ? AND section = 'business'", MSFT)[0]
    assert "We develop software and cloud services." in item and chars == len(item)
    assert whole[0][start:end] == item, "the span points at the section inside the whole document"


def test_an_empty_cut_is_still_a_business_row_carrying_the_cutters_label(sec):
    """#843: a filing the item rule cannot cut gets the row anyway, with empty text and ``crossref``.

    HSBC, Barclays, America Movil and Vodafone file the annual report itself and map the form's items to it in a
    table, so there is no span to cut: 22 of the 5,131 stored annual reports (13 Nov 2026). Appending the row only
    ``if item`` dropped the label with the text, and a reader cannot tell "the section is in another document, do
    not look" from "no row" -- not cut yet, or a cut that failed. ``module_relatedness.locator.asks`` (#841) reads
    this label and pays for a locator call on the ``missing`` path that no row can answer.
    """
    # The index maps each item to a page and carries no item caption the start patterns could read as a heading,
    # which is why this filing's cut is empty and not a few characters of the table (McDonald's own index does
    # give a caption: ``test_sec_sections_ours_2`` holds that case).
    index = "Form 10-K Cross-Reference Index\nPage reference\nPart I\n1 Business 3\n1A Risk Factors 27\n"
    report = "<html><body>About the group.\n" + "This annual report describes the group. " * 200 + "\n" + index
    _stored(sec, documents={"msft-10k.htm": report + "</body></html>"})
    assert _cut()["result"] != "failed"
    rows = q("SELECT text, chars, quality, method, start_char, end_char FROM filing_section "
             "WHERE cik = ? AND section = 'business'", MSFT)
    assert rows == [("", 0, "crossref", forms.HEADER, None, None)], rows
    # And the other rows of the same filing are untouched: the whole document is still served whole.
    assert q("SELECT chars > 0 FROM filing_section WHERE cik = ? AND section = 'whole'", MSFT) == [(True,)]


def test_the_note_blocks_of_the_annual_report_are_served_with_their_chain_joined(sec):
    _stored(sec)
    _cut()
    rows = q("SELECT local_name, taxonomy, kind, seq, top_level, text FROM filing_note WHERE cik = ? "
             "ORDER BY seq", MSFT)
    assert [(r[0], r[1], r[2], r[4]) for r in rows] == [("DebtDisclosureTextBlock", "us-gaap", "disclosure", True)]
    # The chain is the text: the block and the two continuations it names, in order.
    assert "We borrowed money." in rows[0][5] and "The revolver is undrawn." in rows[0][5]
    assert "belongs to no block" not in rows[0][5]
    assert q("SELECT DISTINCT rules_version FROM filing_note") == [(forms.NOTES_VERSION,)]


def test_a_proxy_is_never_read_for_notes(sec):
    """The proxy has no inline XBRL and is not an annual report: a note row keyed to it would be a cut of the
    wrong document."""
    _stored(sec)
    _cut()
    assert q("SELECT count(*) FROM filing_note WHERE form = 'DEF 14A'") == [(0,)]


# ── the staleness rule ──────────────────────────────────────────────────────────────────────────────────────────

def test_a_second_run_cuts_nothing(sec):
    _stored(sec)
    _cut()
    again = _cut()
    assert "0 of" in (again.get("note") or ""), again.get("note")


def test_a_new_filing_reaches_the_served_table(sec):
    """The one-dataset trap: with two datasets in one Parquet folder both manifests stay empty and this row never
    arrives, with every other test still green."""
    _stored(sec)
    _cut()
    assert q("SELECT count(*) FROM filing_section WHERE accession = ?", NEW_K) == [(0,)]

    _refiled(sec, [(NEW_K, "10-K", "2026-07-30", "2026-06-30", "msft-10k-26.htm", ""), *fx.MSFT_FILINGS],
             {"msft-10k-26.htm": annual(6_000)})
    assert filings._doc_path(MSFT, NEW_K).exists(), "sec/filings stored the new document before anything is cut"
    check = _cut()
    assert "1 of" in (check.get("note") or ""), check.get("note")
    assert check["result"] != "failed", check.get("note")
    assert q("SELECT section FROM filing_section WHERE accession = ? ORDER BY section", NEW_K) == [
        ("business",), ("whole",)]
    assert q("SELECT count(*) FROM filing_note WHERE accession = ?", NEW_K) == [(1,)]


def test_a_newer_annual_report_not_yet_fetched_keeps_last_years_rows(sec):
    """#2431 SC050-P6i-I2: the list names a new 10-K whose document is not on disk (the archive answered 404). The
    company was then cut from its proxy and release alone, which dropped last year's ``whole`` and ``business``."""
    _stored(sec)
    _cut()
    rows = [(NEW_K, "10-K", "2026-07-30", "2026-06-30", "msft-10k-26.htm", ""), *fx.MSFT_FILINGS]
    _refiled(sec, rows, {})
    assert not filings._doc_path(MSFT, NEW_K).exists()
    assert fx.K25 in {f["accession"] for f, _, _ in forms.targets(MSFT)}
    forms.DATASET.to_parquet_all(base.RunContext(run_id="t", dataset=forms.NAME),
                                 [p for _, p, _ in forms.targets(MSFT)])
    docs, _ = forms.held()
    assert fx.K25 in {accession for accession, _ in docs[MSFT]}, "a cut keeps last year's report"
    assert "0 of" in (_cut().get("note") or ""), "and the company is not cut again on every run"

    _refiled(sec, rows, {"msft-10k-26.htm": annual(6_000)})
    assert _cut()["result"] != "failed"
    assert q("SELECT DISTINCT accession FROM filing_section WHERE cik = ? AND form = '10-K'", MSFT) == [(NEW_K,)]


def _two_40fs(exhibit_of: str) -> tuple[str, str, str]:
    """Two years of 40-F on one list; on disk is only the Annual Information Form of the one named."""
    cik, new, old = "1094517", "0001193125-26-150000", "0001193125-25-150000"
    base.write_raw_json(filings._subs_dir(cik) / f"{AS_OF}.json.gz", fx.submissions(1094517, [
        (new, "40-F", "2026-06-25", "2026-03-31", "tm-40f.htm", ""),
        (old, "40-F", "2025-06-25", "2025-03-31", "tm-40f-25.htm", "")]))
    stored = {"new": new, "old": old}[exhibit_of]
    base.write_raw_json(filings._exhibit_path(cik, stored, "index.json"),
                        {"directory": {"item": [{"name": "ex99-1aif.htm", "size": "500000"}]}})
    base.write_raw(filings._exhibit_path(cik, stored, "ex99-1aif.htm"), fx.ten_k().encode())
    return cik, new, old


def test_a_40f_with_only_its_exhibit_stored_is_not_replaced(sec):
    """The newest 40-F has something on disk (its Annual Information Form), so last year's does not stand in."""
    cik, new, old = _two_40fs("new")
    base.write_raw(filings._doc_path(cik, old), fx.ten_k().encode())
    assert [(f["accession"], kind) for f, _, kind in forms.targets(cik)] == [(new, forms.AIF_DOC)]


def test_last_years_40f_kept_only_as_its_exhibit_stands_in_too(sec):
    cik, _new, old = _two_40fs("old")
    assert [(f["accession"], kind) for f, _, kind in forms.targets(cik)] == [(old, forms.AIF_DOC)]


def _age_the_stored_rows(version: str = "ours-0") -> None:
    """Rewrite the stored sections partition as if an older rule had cut it.

    Not ``monkeypatch`` on :data:`forms.SECTIONS_VERSION`: that constant is handed to ``sec_sections``, which
    refuses a version it cannot cut with, so a made-up one fails the run instead of ageing the rows.
    """
    part = common.parquet_dir(forms.NAME) / f"cik={MSFT}" / forms.SECTIONS_PARQUET
    con = duckdb.connect()
    try:
        cols = ", ".join(f"'{version}' AS rules_version" if c == "rules_version" else f'"{c}"'
                         for c, _ in forms.SECTION)
        # Into a table first: the write goes through a tmp file and a rename over the one being read.
        con.execute(f"CREATE TABLE aged AS SELECT {cols} FROM read_parquet({base.sql_path(part)})")
        base.write_parquet(con, "SELECT * FROM aged", part)
    finally:
        con.close()


def test_a_company_whose_rows_hold_another_cutter_version_is_cut_again(sec):
    """What nothing else triggers: the documents on disk did not change, our own rule did."""
    _stored(sec)
    _cut()
    _age_the_stored_rows()
    assert MSFT in forms.held()[1], "the company holds a row of another version"
    check = _cut()
    assert "1 of" in (check.get("note") or ""), check.get("note")
    assert q("SELECT DISTINCT rules_version FROM filing_section") == [(forms.SECTIONS_VERSION,)]


def test_a_request_that_names_a_company_cuts_it_again_whatever_it_holds_2273(sec):
    """#2273 item 16: a rule fix reaches two companies' stored rows only on a targeted re-cut. Before this, the one way
    was to move their ``sections.parquet`` aside by hand. A request's ``names`` now cut those companies again; a name
    the universe does not hold is a skipped row, not a whole cut."""
    _stored(sec)
    _cut()
    assert "0 of" in (_cut().get("note") or ""), "nothing changed, so a plain request cuts nothing"
    check = _cut(names=["MSFT"])
    assert check["result"] != "failed", check.get("note")
    assert "1 of 1 companies to cut" in (check.get("note") or ""), check.get("note")
    assert q("SELECT DISTINCT rules_version FROM filing_section") == [(forms.SECTIONS_VERSION,)]
    assert _cut(names=["NOPE"])["result"] == "skipped"


def _msft_leaves_the_universe() -> None:
    """Out of Tier A, not out of the spine: its swap refuses a ``security`` table that loses a row."""
    fx.spine([{**r, "tier": "B"} if r["ticker"] == "MSFT" else r for r in fx.COMPANIES])
    assert MSFT not in common.ciks(common.universe())


def test_a_company_that_left_the_universe_is_brought_to_the_current_rules_too_2273(sec):
    """#2273 item 22: the build serves every partition, but only the universe's companies were ever cut again, so 40
    companies kept rows of an older cutter for good."""
    _stored(sec)
    _cut()
    before = q("SELECT count(*) FROM filing_section WHERE cik = ?", MSFT)
    _age_the_stored_rows()
    _msft_leaves_the_universe()
    assert _cut()["result"] != "failed"
    assert q("SELECT DISTINCT rules_version FROM filing_section WHERE cik = ?", MSFT) == [(forms.SECTIONS_VERSION,)]
    assert q("SELECT count(*) FROM filing_section WHERE cik = ?", MSFT) == before
    assert "0 of" in (_cut().get("note") or ""), "cut once, not every night"


def test_a_company_that_left_keeps_its_old_rows_when_a_document_is_gone(sec):
    _stored(sec)
    _cut()
    _age_the_stored_rows()
    _msft_leaves_the_universe()
    next(p for f, p, _ in forms.targets(MSFT) if f["form"] == "10-K").unlink()
    check = _cut()
    assert "1 companies outside the universe keep an older cut" in (check.get("note") or ""), check.get("note")
    assert forms.held()[0][MSFT] and MSFT in forms.held()[1]


def test_a_build_after_this_files_own_code_changed_reloads_the_live_copy_whole(sec):
    """A deploy that changes ``forms.py`` makes the next build a recode on the live copy (``dirty.ALL``, #2173). That
    build used to CREATE the section table over the one the live copy holds and fail, so no fix reached the board."""
    _stored(sec)
    _cut()
    before = q("SELECT count(*) FROM filing_section")
    with duckdb.connect(str(serving.live_path("sec_forms"))) as con:
        con.execute(f"UPDATE {dirty.RULES_TABLE} SET fingerprint = 'the code of a deploy ago' WHERE dataset = ?",
                    (forms.NAME,))
    check = _cut()
    assert check["result"] != "failed", check.get("note")
    assert "restated for new build code" in (check.get("note") or ""), check.get("note")
    assert q("SELECT count(*) FROM filing_section") == before


def test_a_pair_added_later_serves_the_old_ciks_annual_report_under_the_new_one(sec, monkeypatch):
    """#2950: SYY's annual report would have stayed under its old CIK, because a new pair touches no partition."""
    successor = "1341439"
    _stored(sec)
    _cut()
    assert q("SELECT count(*) FROM filing_section WHERE cik = ?", successor) == [(0,)]
    assert not due.rules_moved(forms.DATASET)
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {successor: [MSFT]})
    assert due.rules_moved(forms.DATASET), "the build pass starts this build with nothing staged (#3093)"
    check = _cut()
    assert check["result"] != "failed", check.get("note")
    assert q("SELECT DISTINCT form FROM filing_section WHERE cik = ?", successor) == [("10-K",)]
    assert not due.rules_moved(forms.DATASET), "and only once"


# ── the swap's own checks ───────────────────────────────────────────────────────────────────────────────────────

def test_a_gone_partition_is_cut_again_rather_than_shrinking_the_file(sec):
    """The company's Parquet is gone but its documents are not, so the staleness rule cuts it again and the
    served table is whole. This is the one place a serving kind can quietly lose rows -- its own ``fetch``
    rebuilding what was removed is what stops the shrink guard from ever being the thing that notices."""
    _stored(sec)
    _cut()
    before = q("SELECT count(*) FROM filing_section WHERE cik = ?", MSFT)[0][0]
    shutil.rmtree(common.parquet_dir(forms.NAME) / f"cik={MSFT}")
    check = _cut()
    assert check["result"] != "failed", check.get("note")
    assert q("SELECT count(*) FROM filing_section WHERE cik = ?", MSFT)[0][0] == before


def test_an_exhibits_business_row_is_served_with_the_aif_method(sec):
    """The row the fundamentals layer drops: ``filings.py`` keeps an exhibit's text under the item name ``aif``
    and skips every other section of it, so no board can ask for "the business section" and reach a 40-F filer's
    Annual Information Form. Here it is a ``business`` row whose ``method`` says how it was found.
    """
    fx.filing_routes(sec, {"1094517": fx.submissions(1094517, [
        ("0001193125-25-150000", "40-F", "2025-06-25", "2025-03-31", "tm-40f.htm", "")])})
    sec.add("tm-40f.htm", fx.ten_k(20_000))
    sec.add("index.json", {"directory": {"item": [{"name": "tm-40f.htm", "size": "900000"},
                                                  {"name": "ex99-1aif.htm", "size": "500000"}]}})
    sec.add("ex99-1aif.htm", fx.ten_k(9_000))
    fx.run(filings.NAME, mode="backfill", to=AS_OF)
    _cut()
    rows = q("SELECT section, method, document FROM filing_section WHERE cik = '1094517' ORDER BY section, document")
    assert ("business", forms.AIF, "0001193125-25-150000.ex99-1aif.htm.gz") in rows, rows
    assert ("whole", forms.UNCUT, "0001193125-25-150000.html.gz") in rows


# ── the needs ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_business_need_answers_and_each_section_need_counts_only_its_own_rows(sec):
    _stored(sec)
    _cut()
    answer = serve.ask("sec.business", ciks=[MSFT])
    assert len(answer.rows) == 1 and answer.rows[0]["section"] == "business"

    # Without the need's ``where`` each of the four would count the whole table and read its state off another
    # section's rows.
    assert serve.summary("sec.proxy")["row_count"] == 1
    assert serve.summary("sec.whole")["row_count"] == 1
    assert serve.summary("sec.business")["row_count"] == 1
    assert serve.summary("sec.release")["row_count"] == 1
    assert q("SELECT count(*) FROM filing_section")[0][0] == 4


def test_the_note_need_answers_by_local_name_across_taxonomies(sec):
    _stored(sec)
    _cut()
    assert serve.ask("sec.note", ciks=[MSFT], local_name="DebtDisclosureTextBlock").rows
    assert not serve.ask("sec.note", ciks=[MSFT], local_name="SegmentReportingDisclosureTextBlock").rows


# ── the suspect flag on the business row (#835) ─────────────────────────────────────────────────────────────────

def _k_ending_in_a_cross_reference() -> str:
    """A 10-K whose Item 1 ends on a bare "See" in front of the Item 1A heading -- the shape the 10-K reading
    report found labelled ``ok`` while the cut was wrong (``_TAIL_REF``/S4, the shared
    ``suspect_tail_cross_reference`` case). Built on the note fixture's header, as :func:`annual` is, so the build
    still reads its one note."""
    paragraph = "<p>We develop software and cloud services. Our customers include enterprises.</p>"
    k = ("<html><body><p>Item 1. Business</p><p>Item 1A. Risk Factors</p>"
         "<p>PART I</p><p>Item 1. Business</p>" + paragraph * 80
         + "<p>See</p><p>Item 1A. Risk Factors</p><p>Risks.</p></body></html>")
    return nf.CONTINUED.replace("\n</body></html>", k.split("<body>", 1)[1])


def test_the_business_row_carries_the_suspect_flag_when_the_cut_ends_in_a_reference(sec):
    """#835: ``sec_forms`` wrote the 10-K/20-F business row with the cutter's bare label and no ``;suspect`` flag,
    so a wrong-but-``ok`` cut reached Relatedness and Value Chain with nothing telling them to look again. The row
    now carries :data:`forms.SECTIONS_VERSION`'s own flags; a cut that ends on a cross-reference is ``ok;suspect:S4``.
    """
    _stored(sec, documents={"msft-10k.htm": _k_ending_in_a_cross_reference()})
    _cut()
    quality, = q("SELECT quality FROM filing_section WHERE cik = ? AND section = 'business'", MSFT)[0]
    assert quality.startswith("ok;suspect:"), quality
    assert "S4" in quality, quality
    # The flag rides in the label text; the cut itself is unchanged, so a reader that only wants the cut strips it.
    assert forms.sec_sections.base(quality) == "ok"

    # The guard that a clean cut stays a bare ``ok`` lives here, not in a test of its own: on the merge-base a
    # clean cut is bare before and after, so a standalone guard would pass there and ``red-on-base`` would refuse
    # it (as PR 827 found). A short, well-formed 10-K has no signal to raise (S2 needs a huge filing).
    clean = [r for r in forms.sections_of(fx.ten_k(), "10-K") if r[0] == forms.BUSINESS][0]
    assert clean[2] == "ok", clean[2]


# ── the AIF business row carries the AIF cutter's flags, not the item cutter's (#838) ───────────────────────────

def test_the_aif_business_row_of_a_long_40_f_is_not_flagged_suspect():
    """The layer cuts a 40-F's business row with :func:`sec_sections.cut_aif_business` and flagged it from the
    ITEM signal set, so S3 -- does the slice carry a 10-K's own section headings -- was asked of a Canadian
    Annual Information Form, which NI 51-102 never asks for one. Together with S2 (an AIF is a small share of a
    long 40-F) that tripped the flag, and ``module_relatedness.locator.asks`` fires on any ``;suspect``, so a
    correct business row went to the writer model: a paid call per 40-F where the board runs a paid provider.

    The call site is what says which cutter made the text (``_flag(..., aif=True)``), so this reads the layer
    rather than :func:`sec_sections.cut_flag`, whose own cases are in ``test_sec_sections_ours_2``.
    """
    from .test_sec_sections_ours_2 import _LONG_40F

    rows = {r[0]: r for r in forms.sections_of(_LONG_40F, "40-F")}
    business = rows[forms.BUSINESS]
    assert business[3] == forms.AIF, business[3]
    assert business[2] == "ok", business[2]


def test_an_exhibit_chosen_by_number_that_is_no_annual_information_form_is_an_empty_row_2273():
    """#2273 item 16 (MR01 P6-F3, 13 Dec copy): 2 of the 89 exhibits chosen by their number alone were officer
    certifications (Galiano, TELUS) stored whole as the business section, and a company profile was read from one.
    Such an exhibit gives an empty ``missing`` row; a genuine one keeps its ``by_number`` flag and its text."""
    cert = "<html><body><p>CERTIFICATION REQUIRED BY RULE 13a-14(a)</p><p>I, A. Officer, certify that:</p>" \
           + "<p>I have reviewed this annual report on Form 40-F.</p>" * 40 + "</body></html>"
    aif = "<html><body><h1>ANNUAL INFORMATION FORM</h1>" + "<p>We mine copper in Chile.</p>" * 200 + "</body></html>"
    assert forms.sections_of(cert, "40-F", exhibit=True, by_name=False) == [
        (forms.BUSINESS, "", "missing", forms.AIF, None, None)]
    section, text, quality, *_ = forms.sections_of(aif, "40-F", exhibit=True, by_name=False)[0]
    assert (section, quality) == (forms.BUSINESS, "by_number") and "We mine copper" in text
    # Named an AIF by its file name: kept as before, whatever its text says.
    assert forms.sections_of(cert, "40-F", exhibit=True, by_name=True)[0][1] != ""


# ── the cutter version this layer stores with (#845) ─────────────────────────────────────────────────────────────

def test_the_layer_stores_its_sections_at_ours_2(sec):
    """#845: the pin moved before the first full cut, not after it.

    ``forms._stale`` makes a company stale when its rows hold another ``rules_version``, so a full pass cut at
    ``ours-1`` would be re-cut whole the moment the pin moved -- 5,131 annual reports, paid twice. The behaviour
    that proves the version rather than reading the constant back is the cap: ``ours-1`` stops the business
    section at :data:`sec_sections.MAX_ITEM_CHARS` and labels it ``capped``, ``ours-2`` stores it whole.
    """
    assert forms.SECTIONS_VERSION == forms.sec_sections.OURS_2
    cap = forms.sec_sections.MAX_ITEM_CHARS
    _stored(sec, documents={"msft-10k.htm": annual(cap + 40_000)})
    check = _cut()
    assert check["result"] != "failed", check.get("note")
    chars, quality = q("SELECT chars, quality FROM filing_section WHERE cik = ? AND section = 'business'", MSFT)[0]
    assert chars > cap, f"the section is stored whole, not cut at the cap: {chars}"
    assert forms.sec_sections.base(quality) == "ok" and "capped" not in quality, quality
    assert q("SELECT DISTINCT rules_version FROM filing_section") == [("ours-2",)]


# ── #858: the one cutter, read through the three readers that used to serve ``filing_item`` ──────────────────────

def test_the_document_readers_serve_the_one_cutters_rows_under_their_old_names(sec):
    """``sec/filings`` cut the same documents a second time and stored them as ``filing_item``'s
    ``kind = 'document'`` rows. Since #858 it cuts nothing, and ``read.filing_text`` / ``filing_documents`` /
    ``filing_texts`` read ``filing_section`` instead, keeping the names and the row shape their callers read, so
    the boards move to ``form_business`` in their own changes (#856, #841) rather than in this one."""
    from revenuechaser.rcdata import read

    _stored(sec)
    fx.run(forms.NAME, AS_OF)

    row = read.filing_text(MSFT)
    assert row is not None
    # The row shape of the ``filing_item`` days: ``item`` for the section and ``primary_document`` for the file.
    # The value is **the stored file**, not the SEC's primary-document name the filing list carries: the form
    # reader keeps the document it cut, and a caller that needs the name for an EDGAR link reads the filing list
    # (``filing_item``, ``kind = 'item'``). Value Chain is the only such caller and moves in #856.
    assert row["item"] == "business" and row["primary_document"] == f"{fx.K25}.html.gz"
    assert row["accession"] == fx.K25 and row["form"] == "10-K"
    assert row["rules_version"] == forms.SECTIONS_VERSION, "the version is on the row now"
    assert row["status"] == ops.latest_check(forms.NAME)["result"]

    assert read.filing_text(MSFT, "proxy")["form"] == "DEF 14A"
    whole = read.filing_text(MSFT, "whole")
    assert len(whole["text"]) > len(row["text"]), "the whole document is longer than its business section"

    (doc,) = read.filing_documents(MSFT, "business")
    assert doc["accession"] == fx.K25
    (one,) = read.filing_texts([MSFT], "business")
    assert one["text"] == row["text"]
    (light,) = read.filing_texts([MSFT], "business", text=False)
    assert "text" not in light and light["chars"] == row["chars"]


def test_the_filing_list_stays_sec_filings_and_carries_no_text(sec):
    """What this layer keeps: the list and the 8-K items. ``filing_item`` has only ``kind = 'item'`` rows, and a
    build that wrote a document row would now be refused by the table's CHECK (#858)."""
    _stored(sec)
    assert fx.q("SELECT DISTINCT kind FROM filing_item") == [("item",)]
    assert fx.q("SELECT count(*) FROM filing_item WHERE text IS NOT NULL OR quality IS NOT NULL") == [(0,)]


# ── a company with a new CIK (#749) ─────────────────────────────────────────────────────────────────────────────

NEWCO = "2000001"


@pytest.fixture
def moved(monkeypatch, http_mock):
    """MSFT's filings now belong to a successor CIK that has filed only its 8-K12B and a proxy, as ExxonMobil
    Holdings had (its FY2025 10-K is under CIK 34088). MSFT itself is no longer in the universe. A spine of its own
    (not ``sec``'s): a second spine build that drops five of six names is refused as a shrink."""
    from revenuechaser.rcdata.build import cik_history
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec_edgar, "SEC_DATA_BASE", "https://data.sec.test")
    monkeypatch.setattr(cik_history, "seed", lambda: {MSFT: NEWCO})
    fx.spine(rows=[{**fx.COMPANIES[0], "cik": NEWCO}])
    sec = http_mock
    own = [("0002000001-26-000001", "8-K12B", "2026-07-01", "2026-07-01", "newco-8k12b.htm", "8.01"),
           ("0002000001-26-000002", "DEF 14A", "2026-09-01", "2026-10-20", "newco-def14a.htm", "")]
    fx.filing_routes(sec, {NEWCO: fx.submissions(int(NEWCO), own, "NEWCO"),
                           MSFT: fx.submissions(789019, fx.MSFT_FILINGS, "MICROSOFT CORP")},
                     {"msft-10k.htm": annual(), "msft-def14a.htm": fx.proxy(), "newco-def14a.htm": fx.proxy()})
    fx.run(filings.NAME, mode="backfill", to=AS_OF)
    return sec


def test_a_successor_with_no_annual_report_of_its_own_serves_its_predecessors(moved):
    assert _cut()["result"] != "failed"
    notes = q("SELECT accession, local_name FROM filing_note WHERE cik = ?", NEWCO)
    assert notes == [(fx.K25, "DebtDisclosureTextBlock")], "the debt note is the predecessor's 10-K, by its own accn"
    sections = q("SELECT section, form, accession FROM filing_section WHERE cik = ?", NEWCO)
    assert {s for s, f, _ in sections if f == "10-K"} == {"business", "whole"}
    assert {a for s, f, a in sections if f == "DEF 14A"} == {"0002000001-26-000002"}, "its own proxy, never MSFT's"
    # Nothing is moved: the predecessor's rows stay under its own CIK.
    assert q("SELECT count(*) FROM filing_note WHERE cik = ?", MSFT) == [(1,)]


def test_the_predecessors_annual_report_is_not_copied_once_the_successor_files_its_own(monkeypatch):
    monkeypatch.setattr(common, "predecessor_ciks", lambda *a, **k: {NEWCO: [MSFT]})
    row = {c: None for c, _ in forms.NOTE}
    con = duckdb.connect()
    try:
        base.rows_table(con, forms.NOTE_TABLE, forms.NOTE, [
            {**row, "cik": MSFT, "accession": fx.K25, "form": "10-K"},
            {**row, "cik": NEWCO, "accession": "0002000001-27-000001", "form": "10-K"}])
        assert forms._predecessor_rows(con, forms.NOTE_TABLE, None) == 0
        con.execute(f"DELETE FROM {forms.NOTE_TABLE} WHERE cik = ?", [NEWCO])
        assert forms._predecessor_rows(con, forms.NOTE_TABLE, frozenset({"1"})) == 0, "a clean successor is kept"
        assert forms._predecessor_rows(con, forms.NOTE_TABLE, None) == 1
    finally:
        con.close()
