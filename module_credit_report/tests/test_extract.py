"""#63: a reading's cells are checked against the PDF's own page text; nothing in the reading is trusted.

The page texts here are invented, shaped like ``pdftotext -layout`` output of the R29-R33 format (step 0b).
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_credit_report import extract

PAGE_1 = "Kapak\nRapor tarihi 3 Ocak 2026\n"
PAGE_2 = """1  Kredi Risk Primleri
   Seri                         2 Oca kesiti    Son rapor (26 Ara)    Değişim
   Yüksek getirili risk primi   301 bp          290 bp                +11 bp
   CCC risk primi               1.012 bp        998 bp                +14 bp
   Yüksek getirili              %4,25'e geriledi ve 412,375 milyar
"""


def _cell(**kw):
    base = {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "2 Oca kesiti",
            "printed": "301", "unit": "bp", "asof_date": "2026-01-02", "page": 2,
            "snippet": "Yüksek getirili risk primi 301 bp"}
    base.update(kw)
    return base


def test_a_cell_on_its_page_is_stored_with_its_value():
    row = extract.check_cell(_cell(), [PAGE_1, PAGE_2])
    assert row["status"] == extract.OK and row["reason"] is None
    assert row["value"] == 301.0 and row["asof_date"] == date(2026, 1, 2) and row["col"] == "2 Oca kesiti"


def test_a_dot_thousands_value_is_found_and_read():
    row = extract.check_cell(_cell(item="CCC risk primi", printed="1.012", snippet="CCC risk primi 1.012 bp"),
                             [PAGE_1, PAGE_2])
    assert row["status"] == extract.OK and row["value"] == 1012.0


@pytest.mark.parametrize("change, reason", [
    ({"printed": "302"}, "token '302' not on page 2"),
    ({"printed": "30"}, "token '30' not on page 2"),            # part of 301 is not the token
    ({"printed": "99"}, "token '99' not on page 2"),            # digits inside 998 are not a token
    ({"printed": "412"}, "token '412' not on page 2"),          # 412,375 is one number
    ({"page": 1}, "snippet not on page 1"),
    ({"page": 3}, "page 3 is not in the PDF (2 pages)"),
    ({"page": "2"}, "page '2' is not in the PDF (2 pages)"),
    ({"snippet": "Yüksek getirili risk primi 999 bp"}, "snippet not on page 2"),
    ({"snippet": ""}, "snippet missing or too long"),
    ({"section": "thresholds"}, "unknown section 'thresholds'"),
    ({"unit": "percent"}, "unknown unit 'percent'"),
    ({"asof_date": "2 Ocak"}, "asof_date '2 Ocak' is not yyyy-mm-dd"),
    ({"item": ""}, "no item label"),
    ({"printed": None}, "cell has neither printed nor text"),
])
def test_a_cell_that_fails_a_check_keeps_its_reason_and_no_value(change, reason):
    row = extract.check_cell(_cell(**change), [PAGE_1, PAGE_2])
    assert row["status"] == extract.REJECTED and row["value"] is None
    assert row["reason"] == reason


def test_a_token_with_a_case_suffix_on_the_page_still_counts():
    row = extract.check_cell(_cell(printed="%4,25", unit="pct", snippet="Yüksek getirili %4,25'e geriledi"),
                             [PAGE_1, PAGE_2])
    assert row["status"] == extract.OK and row["value"] == 4.25


def test_a_snippet_wrapped_over_lines_matches_with_whitespace_collapsed():
    row = extract.check_cell(_cell(snippet="Değişim\n   Yüksek getirili risk primi"), [PAGE_1, PAGE_2])
    assert row["status"] == extract.OK


def test_a_prose_cell_must_stand_on_its_page():
    good = _cell(section="week_diff", column="Ne değişti", printed=None, unit=None, text="geriledi ve",
                 snippet="geriledi ve 412,375 milyar")
    assert extract.check_cell(good, [PAGE_1, PAGE_2])["status"] == extract.OK
    bad = dict(good, text="yükseldi")
    assert extract.check_cell(bad, [PAGE_1, PAGE_2])["reason"] == "text not on page 2"


def test_the_file_states_its_report_and_every_cell_becomes_a_row():
    report, rows = extract.check({"schema": 1, "report": {"run": "R1", "report_date": "2026-01-03",
                                                         "layout": "numbered"},
                                  "cells": [_cell(), _cell(printed="302"), "not a cell"]}, [PAGE_1, PAGE_2])
    assert report == {"run": "R1", "report_date": date(2026, 1, 3)}
    assert [r["status"] for r in rows] == [extract.OK, extract.REJECTED, extract.REJECTED]


def test_a_report_in_another_layout_is_refused_as_such():
    with pytest.raises(extract.OtherLayout, match="old_shape"):
        extract.check({"schema": 1, "report": {"report_date": "2026-01-03", "layout": "old_shape"}, "cells": []},
                      [PAGE_1])


_NUMBERED = {"layout": "numbered"}


@pytest.mark.parametrize("bad", [None, [], {"schema": 2, "cells": []}, {"schema": 1}, {"schema": 1, "cells": {}},
                                 {"schema": 1, "report": _NUMBERED, "cells": []},
                                 {"schema": 1, "report": dict(_NUMBERED, report_date="3 Oca"), "cells": []}])
def test_a_file_that_is_not_a_reading_is_refused(bad):
    with pytest.raises(ValueError):
        extract.check(bad, [PAGE_1])
