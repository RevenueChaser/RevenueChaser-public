"""#63: one inbox pass stores each PDF once, and its reading's cells checked, in ``boards/credit_report.duckdb``.

The PDFs are invented bytes and their page text comes from a fake reader: no real report and no ``pdftotext`` here.
"""
from __future__ import annotations

import json

from revenuechaser.core import rawstore
from revenuechaser.module_credit_report import ingest

PAGES = ["Kapak", "Seri  2 Oca kesiti\nYüksek getirili risk primi   301 bp   +11 bp\n"]


def _pages(_pdf):
    return PAGES


def _cell(printed="301"):
    return {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "2 Oca kesiti",
            "printed": printed, "unit": "bp", "asof_date": "2026-01-02", "page": 2,
            "snippet": "Yüksek getirili risk primi"}


def _drop(folder, name="R1.pdf", data=b"%PDF-1.4 invented report one"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return ingest._sha256(folder / name)


def _read(folder, sha, cells, **report):
    report = {"run": "R1", "report_date": "2026-01-03", "layout": "numbered", **report}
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
    assert (report["status"], report["cells"], report["rejected"], report["run"]) == (ingest.ISSUES, 2, 1, "R1")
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


def test_pdftotext_pages_drop_the_trailing_form_feed(monkeypatch, tmp_path):
    class Done:
        stdout = "page one\fpage two\f".encode("utf-8")

    monkeypatch.setattr(ingest.subprocess, "run", lambda *a, **k: Done())
    assert ingest.page_texts(tmp_path / "x.pdf") == ["page one", "page two"]
