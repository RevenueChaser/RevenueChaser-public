"""#63: the Credit report page, rendered from the board file; a rejected cell shows its reason, never a value."""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_credit_report import board, ingest

PAGES = {"2026-01-03": ["Kapak\nRapor tarihi 3 Ocak 2026\n", "Yüksek getirili risk primi   301 bp\n"],
         "2026-01-10": ["Kapak\nRapor tarihi 10 Ocak 2026\n", "Yüksek getirili risk primi   288 bp\n"],
         "2026-01-17": ["Kapak\nRapor tarihi 17 Ocak 2026\n", "Risk primi değişimi   -%0,25\n"]}


@pytest.fixture(autouse=True)
def _no_settle(monkeypatch):
    monkeypatch.setattr(ingest, "SETTLE_SECONDS", 0)


def _store_one(cells, name="R1.pdf", day="2026-01-03", run="X1"):
    folder = ingest.inbox()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(f"%PDF-1.4 invented {day}".encode())
    sha = ingest._sha256(folder / name)
    printed = f"{int(day[-2:])} Ocak 2026"
    (folder / f"{sha}.extract.json").write_text(json.dumps(
        {"schema": 1, "report": {"run": run, "report_date": day, "layout": "numbered", "date_page": 1,
                                 "date_printed": printed}, "cells": cells}), encoding="utf-8")
    ingest.ingest(read_pages=lambda _pdf: PAGES[day])   # an earlier file's reading is unchanged, so not read again


def _cell(printed):
    return {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "kesit", "printed": printed,
            "unit": "bp", "asof_date": "2026-01-02", "page": 2, "snippet": f"Yüksek getirili risk primi {printed} bp"}


def test_no_report_is_an_explicit_empty_state(rawstore_tmp_db):
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert "No report has been read yet." in page and "<table" not in page


def test_the_newest_read_report_shows_its_values_and_its_rejected_cells_reason(rawstore_tmp_db):
    _store_one([_cell("301"), _cell("999")])
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert ">301 bp</td>" in page and "as printed: 999" not in page
    assert "not shown: snippet not on page 2" in page
    assert "Last report: 2026-01-03 (X1), 2 days ago" in page
    assert "This section is not in the reading." in page            # the two sections the reading does not cover
    assert "1 of 2 cells rejected" in page


def test_the_newest_report_is_the_latest_date_not_the_last_file_name(rawstore_tmp_db):
    _store_one([_cell("288")], name="A.pdf", day="2026-01-10", run="X2")
    _store_one([_cell("301")], name="Z.pdf", day="2026-01-03", run="X1")
    data = board.payload()
    assert [r["file_name"] for r in data["reports"]] == ["A.pdf", "Z.pdf"]
    page = board.render_html(data, today=date(2026, 1, 12))
    assert "Last report: 2026-01-10 (X2), 2 days ago" in page and ">288 bp</td>" in page and ">301 bp</td>" not in page


def test_a_late_report_says_so(rawstore_tmp_db):
    _store_one([_cell("301")])
    assert "a weekly report is overdue" in board.render_html(board.payload(), today=date(2026, 1, 20))


def test_two_files_of_one_report_date_show_the_one_stored_last(rawstore_tmp_db):
    # #2254 BC-CRED-F7: a tie on the report date was broken by the file name, so an older reading could win
    folder = ingest.inbox()
    folder.mkdir(parents=True, exist_ok=True)
    for name, printed in (("Z.pdf", "301"), ("A.pdf", "288")):
        (folder / name).write_bytes(f"%PDF-1.4 invented {name}".encode())
        sha = ingest._sha256(folder / name)
        (folder / f"{sha}.extract.json").write_text(json.dumps(
            {"schema": 1, "report": {"run": name[0], "report_date": "2026-01-03", "layout": "numbered",
                                     "date_page": 1, "date_printed": "3 Ocak 2026"}, "cells": [_cell(printed)]}),
            encoding="utf-8")
        ingest.ingest(read_pages=lambda _pdf: [PAGES["2026-01-03"][0], "Yüksek getirili risk primi 301 bp 288 bp\n"])
    data = board.payload()
    assert data["latest"]["file_name"] == "A.pdf"


def test_a_number_cell_is_shown_from_its_value_and_keeps_the_printed_token_as_its_title(rawstore_tmp_db):
    # #2412: the stored value in the unit's rule; the token as printed stays one hover away
    _store_one([dict(_cell("-%0,25"), item="Risk primi değişimi", unit="pct", snippet="Risk primi değişimi -%0,25")],
               day="2026-01-17", run="X3")
    page = board.render_html(board.payload(), today=date(2026, 1, 19))
    assert '<td title="as printed: -%0,25">−0.25%</td>' in page and "<th>Value</th>" in page


def test_two_files_of_one_date_stored_in_one_pass_show_the_newer_pdf(rawstore_tmp_db):
    # #2521: in one pass both got the same run_at and the file name chose, so Z.pdf won over a newer A.pdf
    folder = ingest.inbox()
    folder.mkdir(parents=True, exist_ok=True)
    for name, printed, age in (("A.pdf", "288", 120), ("Z.pdf", "301", 300)):
        (folder / name).write_bytes(f"%PDF-1.4 invented {name}".encode())
        sha = ingest._sha256(folder / name)
        (folder / f"{sha}.extract.json").write_text(json.dumps(
            {"schema": 1, "report": {"run": name[0], "report_date": "2026-01-03", "layout": "numbered",
                                     "date_page": 1, "date_printed": "3 Ocak 2026"}, "cells": [_cell(printed)]}),
            encoding="utf-8")
        mtime = time.time() - age
        os.utime(folder / name, (mtime, mtime))
    ingest.ingest(read_pages=lambda _pdf: [PAGES["2026-01-03"][0], "Yüksek getirili risk primi 301 bp 288 bp\n"])
    assert board.payload()["latest"]["file_name"] == "A.pdf"


def test_the_report_age_counts_from_new_york_today(rawstore_tmp_db, monkeypatch):
    """#2432 map-mc-H2: 03:00 UTC on 11 January is still 10 January in New York."""
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 1, 11, 3, 0, tzinfo=timezone.utc))
    _store_one([_cell("301")])
    assert "Last report: 2026-01-03 (X1), 7 days ago" in board.render_html(board.payload())
