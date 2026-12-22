"""#63: one inbox pass stores each PDF once, and its reading's cells checked, in ``boards/credit_report.duckdb``.

The PDFs are invented bytes and their page text comes from a fake reader: no real report and no ``pdftotext`` here.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_credit_report import extract, ingest

PAGES = ["Kapak\nRapor tarihi 3 Ocak 2026\n", "Seri  2 Oca kesiti\nYüksek getirili risk primi   301 bp   +11 bp\n"]


@pytest.fixture(autouse=True)
def _no_settle(monkeypatch):
    """The files here are written a moment before the pass; the settle wait has its own test."""
    monkeypatch.setattr(ingest, "SETTLE_SECONDS", 0)


def _pages(_pdf):
    return PAGES


def _cell(printed="301", **kw):
    return {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "2 Oca kesiti",
            "printed": printed, "unit": "bp", "asof_date": "2026-01-02", "page": 2,
            "snippet": "Yüksek getirili risk primi 301 bp", **kw}


def _drop(folder, name="R1.pdf", data=b"%PDF-1.4 invented report one"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return ingest._sha256(folder / name)


def _read(folder, sha, cells, **report):
    report = {"run": "X1", "report_date": "2026-01-03", "layout": "numbered", "date_page": 1,
              "date_printed": "3 Ocak 2026", **report}
    (folder / f"{sha}.extract.json").write_text(json.dumps(
        {"schema": 1, "report": report, "cells": cells}), encoding="utf-8")


def _reports():
    return {r["sha256"]: r for r in rawstore.query(f"SELECT * FROM {ingest.REPORTS}", db=ingest.DB)}


def _fields(sha):
    return rawstore.query(f"SELECT * FROM {ingest.FIELDS} WHERE sha256 = ? ORDER BY seq", [sha], db=ingest.DB)


def test_the_inbox_is_the_weekly_folder_under_the_store(rawstore_tmp_db):
    assert ingest.inbox() == rawstore_tmp_db / "inbox" / "credit_report" / "01_kredi_haftalik"


def test_no_inbox_folder_is_an_empty_pass_and_writes_nothing(isolate_rawstore):
    assert ingest.ingest(read_pages=_pages)["waiting"] == 0
    assert not rawstore.board_db_path(ingest.DB).exists()


def test_a_pdf_without_its_reading_waits(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    assert ingest.ingest(read_pages=_pages)["waiting"] == 1
    assert _reports()[sha]["status"] == ingest.WAITING and _fields(sha) == []
    assert ingest.ingest(read_pages=_pages)["unchanged"] == 1


def test_a_reading_is_checked_and_stored_and_a_rejected_cell_marks_the_report(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell(), _cell(printed="302")])
    assert ingest.ingest(read_pages=_pages)["issues"] == 1
    report = _reports()[sha]
    assert (report["status"], report["cells"], report["rejected"], report["run"]) == (ingest.ISSUES, 2, 1, "X1")
    assert [(f["status"], f["value"]) for f in _fields(sha)] == [("ok", 301.0), ("rejected", None)]


def test_the_same_pdf_twice_is_one_report_and_an_unchanged_reading_is_not_read_again(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _drop(folder, name="copy of R1.pdf")
    _read(folder, sha, [_cell()])
    calls = []
    counts = ingest.ingest(read_pages=lambda pdf: calls.append(pdf) or PAGES)
    assert len(_reports()) == 1 and counts["ok"] + counts["unchanged"] == 2
    assert ingest.ingest(read_pages=lambda pdf: calls.append(pdf) or PAGES)["unchanged"] == 2
    assert len(calls) == 1


def test_a_changed_reading_replaces_the_reports_cells(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell(), _cell(printed="302")])
    ingest.ingest(read_pages=_pages)
    _read(folder, sha, [_cell()])
    assert ingest.ingest(read_pages=_pages)["ok"] == 1
    assert _reports()[sha]["status"] == ingest.OK and len(_fields(sha)) == 1


def test_a_reading_that_cannot_be_parsed_is_unreadable_with_its_reason(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    (folder / f"{sha}.extract.json").write_text("{not json", encoding="utf-8")
    assert ingest.ingest(read_pages=_pages)["unreadable"] == 1
    report = _reports()[sha]
    assert report["status"] == ingest.UNREADABLE and report["reason"].startswith("JSONDecodeError")


def test_a_report_in_another_layout_is_listed_unread_with_no_cells(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell()], layout="midweek_cut")
    assert ingest.ingest(read_pages=_pages)[ingest.OTHER_LAYOUT] == 1
    report = _reports()[sha]
    assert report["status"] == ingest.OTHER_LAYOUT and "midweek_cut" in report["reason"]
    assert _fields(sha) == []


def test_a_reading_without_a_report_date_is_unreadable_because_the_date_is_the_key(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell()], report_date=None)
    assert ingest.ingest(read_pages=_pages)["unreadable"] == 1
    assert "report_date" in _reports()[sha]["reason"] and _fields(sha) == []


def test_an_unreadable_report_is_tried_again_on_the_next_pass(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell()])

    def broken(_pdf):
        raise OSError("pdftotext missing")

    assert ingest.ingest(read_pages=broken)["unreadable"] == 1
    assert ingest.ingest(read_pages=_pages)["ok"] == 1            # same reading bytes, read again
    assert _reports()[sha]["status"] == ingest.OK and len(_fields(sha)) == 1


@pytest.mark.parametrize("reading", [
    {"schema": 1, "report": ["not", "a", "dict"], "cells": []},
    {"schema": 1, "report": "X1", "cells": []},
])
def test_a_reading_of_the_wrong_shape_is_unreadable_and_the_pass_goes_on(rawstore_tmp_db, reading):
    folder = ingest.inbox()
    sha = _drop(folder)
    other = _drop(folder, name="R2.pdf", data=b"%PDF-1.4 invented report two")
    (folder / f"{sha}.extract.json").write_text(json.dumps(reading), encoding="utf-8")
    _read(folder, other, [_cell()])
    counts = ingest.ingest(read_pages=_pages)
    assert counts["unreadable"] == 1 and counts["ok"] == 1


def test_cells_of_the_wrong_type_are_rejected_and_the_report_is_stored(rawstore_tmp_db):
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell(), _cell(snippet=5), _cell(printed=None, unit=None, text=["x"]), _cell(printed=301)])
    assert ingest.ingest(read_pages=_pages)["issues"] == 1
    assert [f["status"] for f in _fields(sha)] == ["ok", "rejected", "rejected", "rejected"]


def test_a_file_still_being_copied_is_left_for_the_next_pass(rawstore_tmp_db, monkeypatch):
    monkeypatch.setattr(ingest, "SETTLE_SECONDS", 60)
    folder = ingest.inbox()
    sha = _drop(folder)
    counts = ingest.ingest(read_pages=_pages)
    assert counts["settling"] == 1 and _reports() == {}
    old = time.time() - 120
    os.utime(folder / "R1.pdf", (old, old))
    assert ingest.ingest(read_pages=_pages)["waiting"] == 1 and sha in _reports()


def test_pdftotext_pages_drop_the_trailing_form_feed(monkeypatch, tmp_path):
    class Done:
        stdout = "page one\fpage two\f".encode("utf-8")

    argv = []
    monkeypatch.setattr(ingest.subprocess, "run", lambda a, **k: argv.append(a) or Done())
    assert ingest.page_texts(tmp_path / "x.pdf") == ["page one", "page two"]
    assert argv == [["pdftotext", "-layout", "-enc", "UTF-8", str(tmp_path / "x.pdf"), "-"]]  # text to stdout


def test_a_reading_with_no_cells_is_unreadable_not_read(rawstore_tmp_db):
    # #2254 BC-CRED-F6: an empty reading was stored "issues", read, and hid the last report that had cells
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [])
    assert ingest.ingest(read_pages=_pages)["unreadable"] == 1
    got = _reports()[sha]
    assert got["status"] == ingest.UNREADABLE and "no cells" in got["reason"]


def test_a_stored_reading_is_checked_again_once_after_a_firewall_change(rawstore_tmp_db, monkeypatch):
    # #2520: a change in what the firewall passes re-checks the stored readings, though their bytes are the same
    folder = ingest.inbox()
    sha = _drop(folder)
    _read(folder, sha, [_cell()])
    assert ingest.ingest(read_pages=_pages)["ok"] == 1
    assert _reports()[sha]["extract_sha256"] == f"{ingest._sha256(folder / f'{sha}.extract.json')}:fw{extract.FIREWALL}"
    monkeypatch.setattr(extract, "FIREWALL", 99)
    calls = []
    assert ingest.ingest(read_pages=lambda pdf: calls.append(pdf) or PAGES)["ok"] == 1
    assert ingest.ingest(read_pages=lambda pdf: calls.append(pdf) or PAGES)["unchanged"] == 1
    assert len(calls) == 1 and _reports()[sha]["extract_sha256"].endswith(":fw99")


def test_reports_stored_in_one_pass_get_run_at_in_pdf_mtime_order(rawstore_tmp_db):
    # #2521: one pass stamped one time on every report, so two files of one report date tied
    folder = ingest.inbox()
    old, new = time.time() - 300, time.time() - 120
    shas = {}
    for name, mtime in (("A.pdf", new), ("Z.pdf", old)):
        shas[name] = _drop(folder, name, f"%PDF-1.4 invented {name}".encode())
        _read(folder, shas[name], [_cell()])
        os.utime(folder / name, (mtime, mtime))
    assert ingest.ingest(read_pages=_pages)["ok"] == 2
    reports = _reports()
    assert reports[shas["A.pdf"]]["run_at"] > reports[shas["Z.pdf"]]["run_at"]
    for sha in shas.values():
        assert {f["run_at"] for f in _fields(sha)} == {reports[sha]["run_at"]}


def test_one_unreadable_pdf_does_not_stop_the_pass(rawstore_tmp_db, monkeypatch):
    """#2352 F11: a PDF whose bytes cannot be read is left for the next pass, and the others are still stored."""
    folder = ingest.inbox()
    _drop(folder, name="A.pdf", data=b"%PDF-1.4 invented report one")
    good = _drop(folder, name="B.pdf", data=b"%PDF-1.4 invented report two")
    os.utime(folder / "A.pdf", (1_700_000_000, 1_700_000_000))                       # the older file is taken first
    real = ingest._sha256

    def refused(path):
        if path.name == "A.pdf":
            raise PermissionError(13, "Permission denied")
        return real(path)
    monkeypatch.setattr(ingest, "_sha256", refused)
    counts = ingest.ingest(read_pages=_pages)
    assert (counts["could_not_read"], counts["waiting"]) == (1, 1)
    assert list(_reports()) == [good]


def test_a_pdf_that_vanished_is_skipped(rawstore_tmp_db):
    folder = ingest.inbox()
    good = _drop(folder)
    (folder / "gone.pdf").symlink_to(folder / "no such file")                        # listed, but nothing to stat
    counts = ingest.ingest(read_pages=_pages)
    assert (counts["could_not_read"], counts["waiting"]) == (1, 1)
    assert list(_reports()) == [good]
