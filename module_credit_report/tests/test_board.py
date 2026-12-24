"""#63: the Credit report page, rendered from the board file; a rejected cell shows its reason, never a value."""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_credit_report import board, ingest, reader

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


def _two_weeks():
    _store_one([_cell("301")], name="A.pdf", day="2026-01-03", run="X1")
    _store_one([dict(_cell("288"), asof_date="2026-01-08")], name="B.pdf", day="2026-01-10", run="X2")


def test_the_week_picker_shows_the_asked_week_and_an_unknown_one_shows_the_newest(rawstore_tmp_db):
    _two_weeks()
    page = board.render_html(board.payload("2026-01-03"), today=date(2026, 1, 12))
    assert ">301 bp</td>" in page and ">288 bp</td>" not in page
    assert '<option value="2026-01-03" selected>' in page and '<option value="2026-01-10">' in page
    assert "Last report: 2026-01-10 (X2), 2 days ago" in page          # the age line stays the newest report's
    assert board.payload("not-a-date")["shown"]["report_date"] == date(2026, 1, 10)


def test_the_weeks_table_runs_oldest_to_newest_and_leaves_a_dash_where_a_report_prints_nothing(rawstore_tmp_db):
    _two_weeks()
    data = board.payload()
    assert [str(w["report_date"]) for w in data["trend_weeks"]] == ["2026-01-03", "2026-01-10"]
    rows = {t["name"]: [c and c["value"] for c in t["cells"]] for t in data["trend"]}
    assert rows["High yield spread"] == [301.0, 288.0] and rows["BBB spread"] == [None, None]
    page = board.render_html(data, today=date(2026, 1, 12))
    assert 'title="as printed: 301, as of 2026-01-02">301</td>' in page and ">—</td>" in page


def test_the_weeks_table_takes_the_newest_day_when_a_layout_prints_the_older_one_first(rawstore_tmp_db):
    old = dict(_cell("301"), column="1 Ocak", asof_date="2026-01-01")
    new = dict(_cell("288"), column="2 Ocak", asof_date="2026-01-02", page=3)
    folder = ingest.inbox()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "A.pdf").write_bytes(b"%PDF-1.4 invented tables")
    sha = ingest._sha256(folder / "A.pdf")
    (folder / f"{sha}.extract.json").write_text(json.dumps(
        {"schema": 1, "report": {"report_date": "2026-01-03", "layout": "tables", "date_page": 1,
                                 "date_printed": "3 Ocak 2026"}, "cells": [old, new]}), encoding="utf-8")
    ingest.ingest(read_pages=lambda _pdf: [*PAGES["2026-01-03"], PAGES["2026-01-10"][1]])
    assert board.payload()["trend"][0]["cells"][0]["value"] == 288.0


PAGES["2026-01-24"] = ["Kapak\nRapor tarihi 24 Ocak 2026\n", "Yüksek getirili risk primi   295 bp   +7 bp\n"]


def _level_and_change(level, change):
    snippet = "Yüksek getirili risk primi 295 bp +7 bp"
    return [dict(_cell(level), column="kesit", snippet=snippet, asof_date="2026-01-22"),
            dict(_cell(change), column="fark", snippet=snippet, asof_date="2026-01-22")]


def test_the_previous_reports_level_never_stands_in_for_a_missing_one(rawstore_tmp_db):
    _store_one([dict(_level_and_change("295", "+7")[0], asof_date="2026-01-15")], day="2026-01-24")
    assert board.payload()["trend"][0]["cells"] == [None]


def test_a_change_never_stands_in_for_a_level_that_failed_its_check(rawstore_tmp_db):
    _store_one(_level_and_change("999", "+7"), day="2026-01-24")
    data = board.payload()
    assert data["trend"][0]["cells"][0]["status"] == "rejected"
    page = board.render_html(data, today=date(2026, 1, 25))
    table = page.split('<table class="cr-w">')[1].split("</table>")[0]
    assert "not shown" in table and ">7</td>" not in table and "999" not in table


def test_a_signed_change_without_its_level_leaves_a_dash(rawstore_tmp_db):
    _store_one(_level_and_change("295", "+7")[1:], day="2026-01-24")
    assert board.payload()["trend"][0]["cells"] == [None]


def test_a_level_is_shown_when_its_change_failed_its_check(rawstore_tmp_db):
    _store_one(_level_and_change("295", "+999"), day="2026-01-24")
    assert board.payload()["trend"][0]["cells"][0]["value"] == 295.0


def test_a_row_label_is_matched_by_what_it_is_about_and_not_by_its_wording():
    assert board._about("HY spread") == board._about("yüksek getirili tahvil") == {"hy"}
    assert board._about("on yıl / iki yıl") == {"10y", "2y"}
    assert board._about("CCC, BB") == {"ccc", "bb"}      # not the CCC spread row
    assert board._about("20 yıl") == frozenset()


def test_the_view_route_passes_the_week_to_the_board(rawstore_tmp_db):
    from revenuechaser.app import dashboard
    _two_weeks()
    page = dashboard.app.test_client().get("/view/module_credit_report?week=2026-01-03").get_data(as_text=True)
    assert '<option value="2026-01-03" selected>' in page


def test_a_skipped_report_says_why_and_when_it_is_tried_again_and_a_read_one_says_neither(rawstore_tmp_db):
    """#1834 N5: the line comes from the stored row and the inbox; a failed try alone changes the page."""
    _store_one([_cell("301")])
    assert "not shown. A reading pass" not in board.render_html(board.payload(), today=date(2026, 1, 5))
    folder = ingest.inbox()
    (folder / "R2.pdf").write_bytes(b"%PDF-1.4 invented, no reading")
    ingest.ingest(read_pages=lambda _pdf: PAGES["2026-01-03"])
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert "1 report not shown. A reading pass is started by hand and reads up to 4 reports." in page
    assert "R2.pdf: waiting for its reading · next try: the next reading pass" in page
    assert "R1.pdf: read, every cell checked · " not in page
    before = ingest.inbox_stamp()
    (folder / f"{ingest._sha256(folder / 'R2.pdf')}.reader.json").write_text(json.dumps(
        {"prompt_version": reader.PROMPT_VERSION, "failures": 2, "error": "the reading has no cells"}), encoding="utf-8")
    assert ingest.inbox_stamp() != before
    page = board.render_html(board.payload(), today=date(2026, 1, 5))
    assert ("R2.pdf: waiting for its reading (2 of 2 tries failed, the last: the reading has no cells) · "
            "no next try: it waits for a reading by hand or a new version of the reader") in page
