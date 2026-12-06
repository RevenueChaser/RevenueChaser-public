"""#63: the Credit report page, rendered from the board file; a rejected cell shows its reason, never a value."""
from __future__ import annotations

import json
from datetime import date

from revenuechaser.module_credit_report import board, ingest

PAGES = ["Kapak", "Yüksek getirili risk primi   301 bp\n"]


def _store_one(cells):
    folder = ingest.inbox()
    folder.mkdir(parents=True)
    (folder / "R1.pdf").write_bytes(b"%PDF-1.4 invented")
    sha = ingest._sha256(folder / "R1.pdf")
    (folder / f"{sha}.extract.json").write_text(json.dumps(
        {"schema": 1, "report": {"run": "R1", "report_date": "2026-01-03", "layout": "numbered"}, "cells": cells}), encoding="utf-8")
    ingest.ingest(read_pages=lambda _pdf: PAGES)


def _cell(printed):
    return {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "kesit", "printed": printed,
            "unit": "bp", "asof_date": "2026-01-02", "page": 2, "snippet": "Yüksek getirili risk primi"}


def test_no_report_is_an_explicit_empty_state(rawstore_tmp_db):
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert "No report has been read yet." in page and "<table" not in page


def test_the_newest_read_report_shows_its_values_and_its_rejected_cells_reason(rawstore_tmp_db):
    _store_one([_cell("301"), _cell("999")])
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert "<td>301 " in page and "<td>999" not in page
    assert "not shown: token &#x27;999&#x27; not on page 2" in page
    assert "Last report: 2026-01-03 (R1), 2 days ago" in page
    assert "This section is not in the reading." in page            # the two sections the reading does not cover
    assert "1 of 2 cells rejected" in page


def test_a_late_report_says_so(rawstore_tmp_db):
    _store_one([_cell("301")])
    assert "a weekly report is overdue" in board.render_html(board.payload(), today=date(2026, 1, 20))
