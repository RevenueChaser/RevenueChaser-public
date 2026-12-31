"""#63: a reading's cells are checked against the PDF's own page text; nothing in the reading is trusted.

The page texts here are invented, shaped like ``pdftotext -layout`` output of the numbered-section layout (step 0b).
The report label (``X9``) and every value are invented.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_credit_report import extract

PAGE_1 = "Kapak\nRapor X9\nRapor tarihi 3 Ocak 2026\n"
PAGE_2 = """1  Kredi Risk Primleri
   Seri                         2 Oca kesiti    Son rapor (26 Ara)    Değişim
   Yüksek getirili risk primi   301 bp          290 bp                +11 bp
   CCC risk primi               1.012 bp        998 bp                −14 bp
   Yatırım yapılabilir prim     87 bp           92 bp                 -5 bp
   Yüksek getirili              %1,75'e geriledi ve 123,456 milyar
   Faiz beklentisi -%0,25 oldu; oran %4.125 ve kat 1.250
   Toplam ihraç 1 234 bps ve 1\u00a0567 bps; fark - 11 bp
"""
PAGES = [PAGE_1, PAGE_2]
REPORT = {"run": "X9", "report_date": "2026-01-03", "layout": "numbered", "date_page": 1,
          "date_printed": "3 Ocak 2026"}


def _cell(**kw):
    base = {"section": "credit_spreads", "item": "Yüksek getirili risk primi", "column": "2 Oca kesiti",
            "printed": "301", "unit": "bp", "asof_date": "2026-01-02", "page": 2,
            "snippet": "Yüksek getirili risk primi 301 bp"}
    base.update(kw)
    return base


def test_a_cell_on_its_page_is_stored_with_its_value():
    row = extract.check_cell(_cell(), PAGES)
    assert row["status"] == extract.OK and row["reason"] is None
    assert row["value"] == 301.0 and row["asof_date"] == date(2026, 1, 2) and row["col"] == "2 Oca kesiti"


def test_a_dot_thousands_value_is_found_and_read():
    row = extract.check_cell(_cell(item="CCC risk primi", printed="1.012", snippet="CCC risk primi 1.012 bp"), PAGES)
    assert row["status"] == extract.OK and row["value"] == 1012.0


@pytest.mark.parametrize("printed, snippet", [
    ("+11", "290 bp +11 bp"),
    ("−14", "998 bp −14 bp"),
    ("-5", "92 bp -5 bp"),
])
def test_a_signed_change_is_read_with_its_sign(printed, snippet):
    row = extract.check_cell(_cell(printed=printed, snippet=snippet), PAGES)
    assert row["status"] == extract.OK and row["value"] == float(printed.replace("−", "-"))


@pytest.mark.parametrize("printed, snippet, unit", [
    ("11", "290 bp +11 bp", "bp"),            # the sign the page prints is not dropped
    ("14", "998 bp −14 bp", "bp"),
    ("5", "92 bp -5 bp", "bp"),
    ("%0,25", "Faiz beklentisi -%0,25 oldu", "pct"),
    ("0,25", "Faiz beklentisi -%0,25 oldu", "ratio"),   # the percent sign is part of the token too
])
def test_a_token_that_drops_the_pages_sign_is_rejected(printed, snippet, unit):
    row = extract.check_cell(_cell(printed=printed, snippet=snippet, unit=unit), PAGES)
    assert row["status"] == extract.REJECTED and row["value"] is None
    assert row["reason"] == f"token {printed!r} not in its snippet"


@pytest.mark.parametrize("printed, snippet", [
    ("234", "ihraç 1 234 bps"),                 # a space thousands group: 234 is the tail of 1 234
    ("567", "ve 1\u00a0567 bps"),               # the same with a no-break space
    ("11", "fark - 11 bp"),                     # a sign with a space before the number
])
def test_a_token_after_a_digit_or_sign_and_a_space_is_rejected(printed, snippet):
    row = extract.check_cell(_cell(printed=printed, snippet=snippet), PAGES)
    assert row["status"] == extract.REJECTED and row["reason"] == f"token {printed!r} not in its snippet"


@pytest.mark.parametrize("printed", ["9", "3", "2026"])
def test_a_value_found_on_the_page_but_outside_its_snippet_is_rejected(printed):
    # "9" stands in the report label X9, "3" and "2026" in the date: on the page, never in the quoted row.
    row = extract.check_cell(_cell(printed=printed), PAGES)
    assert row["status"] == extract.REJECTED and row["reason"] == f"token {printed!r} not in its snippet"


@pytest.mark.parametrize("change, reason", [
    ({"printed": "%1,75", "unit": "bp", "snippet": "Yüksek getirili %1,75'e geriledi"},
     "unit 'bp' does not fit a percent token"),
    ({"unit": "pct"}, "unit 'pct' needs a percent token"),
    ({"printed": "%4.125", "unit": "pct", "snippet": "oran %4.125 ve"}, "a dot group in a pct token is ambiguous"),
    ({"printed": "1.250", "unit": "ratio", "snippet": "kat 1.250"}, "a dot group in a ratio token is ambiguous"),
])
def test_a_unit_that_does_not_fit_the_token_is_rejected(change, reason):
    row = extract.check_cell(_cell(**change), PAGES)
    assert row["status"] == extract.REJECTED and row["reason"] == reason


@pytest.mark.parametrize("line, printed, unit, ok", [
    ("Hacim 4 milyar, piyasa 1,4 trilyon dolar", "4", "usd_bn", True),       # the end of the trillion's own number
    ("Fark 2 bp; toplam 2 trilyon dolar", "2", "bp", True),                  # the same number, once without the word
    ("Adet    12    trilyon dolar", "12", "count", True),                    # another table cell
    ("Yayılma 320 - 1,4 trilyon dolar", "320", "bp", True),                  # a dash is no range of two units
    ("Piyasa 1,4 TRİLYON dolar", "1,4", "usd_bn", False),
    ("Piyasa 1,4  trilyon dolar", "1,4", "usd_bn", False),                   # justified prose prints two spaces
    ("Piyasa 1,4 - 1,6 trilyon dolar", "1,4", "usd_bn", False),
])
def test_the_word_after_the_number_itself_says_whether_it_is_in_trillions(line, printed, unit, ok):
    row = extract.check_cell(_cell(printed=printed, unit=unit, snippet=line), [PAGES[0], line])
    assert (row["status"] == extract.OK) is ok, row["reason"]


def test_a_quote_that_stops_before_the_word_trillion_does_not_hide_it():
    row = extract.check_cell(_cell(printed="1,4", unit="usd_bn", snippet="Piyasa 1,4"), [PAGES[0], "Piyasa 1,4\ntrilyon dolar"])
    assert row["reason"] == "unit 'usd_bn' does not fit a trillion"


@pytest.mark.parametrize("unit, status, reason", [
    ("usd_tn", extract.OK, None),
    ("usd_bn", extract.REJECTED, "unit 'usd_bn' does not fit a trillion"),      # two cells of 14 Nov were stored so (#63)
])
def test_a_number_printed_in_trillions_has_its_own_unit(unit, status, reason):
    pages = [PAGES[0], "Piyasa büyüklüğü 1,4 trilyon dolar oldu"]
    row = extract.check_cell(_cell(printed="1,4", unit=unit, snippet="Piyasa büyüklüğü 1,4 trilyon dolar"), pages)
    assert (row["status"], row["reason"]) == (status, reason)


@pytest.mark.parametrize("change, reason", [
    ({"snippet": 5}, "snippet is not a string"),
    ({"snippet": ["a"]}, "snippet is not a string"),
    ({"printed": 301}, "printed is not a string"),
    ({"printed": None, "unit": None, "text": 7}, "text is not a string"),
    ({"printed": None, "unit": None, "text": "   "}, "text is empty"),
    ({"unit": ["bp"]}, "unknown unit ['bp']"),
    ({"asof_date": 20260102}, "asof_date 20260102 is not yyyy-mm-dd"),
])
def test_a_cell_of_the_wrong_type_is_rejected_not_raised(change, reason):
    row = extract.check_cell(_cell(**change), PAGES)
    assert row["status"] == extract.REJECTED and row["reason"] == reason


@pytest.mark.parametrize("change, reason", [
    ({"printed": "302"}, "token '302' not in its snippet"),
    ({"printed": "30"}, "token '30' not in its snippet"),       # part of 301 is not the token
    ({"printed": "123", "unit": "usd_bn", "snippet": "geriledi ve 123,456 milyar"},
     "token '123' not in its snippet"),                          # 123,456 is one number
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
    row = extract.check_cell(_cell(**change), PAGES)
    assert row["status"] == extract.REJECTED and row["value"] is None
    assert row["reason"] == reason


def test_a_snippet_cut_inside_a_longer_number_does_not_pass():
    # "01 bp" is on the page only as the tail of 301: the token's boundary is read on the page, not the snippet.
    row = extract.check_cell(_cell(printed="01", snippet="01 bp"), PAGES)
    assert row["status"] == extract.REJECTED


def test_a_token_with_a_case_suffix_on_the_page_still_counts():
    row = extract.check_cell(_cell(printed="%1,75", unit="pct", snippet="Yüksek getirili %1,75'e geriledi"), PAGES)
    assert row["status"] == extract.OK and row["value"] == 1.75


def test_a_snippet_wrapped_over_lines_matches_with_whitespace_collapsed():
    row = extract.check_cell(_cell(snippet="Değişim\n   Yüksek getirili risk primi   301 bp"), PAGES)
    assert row["status"] == extract.OK


def test_a_prose_cell_must_stand_on_its_page():
    good = _cell(section="week_diff", column="Ne değişti", printed=None, unit=None, text="geriledi ve",
                 snippet="geriledi ve 123,456 milyar")
    assert extract.check_cell(good, PAGES)["status"] == extract.OK
    bad = dict(good, text="yükseldi")
    assert extract.check_cell(bad, PAGES)["reason"] == "text not on page 2"


def test_a_text_cell_whose_snippet_is_elsewhere_on_the_page_is_rejected():
    """#2432 P-mc-B2: the text stood anywhere on the page, so a reading could pair it with another line's snippet."""
    bad = _cell(section="week_diff", printed=None, unit=None, text="geriledi ve", snippet="Toplam ihraç 1 234 bps")
    assert extract.check_cell(bad, PAGES)["reason"] == "text not at its snippet"


@pytest.mark.parametrize("text, snippet", [
    ("geriledi ve", "%1,75'e geriledi ve 123,456 milyar"),          # the text inside its snippet
    ("%1,75'e geriledi ve 123,456 milyar", "geriledi ve"),          # a sentence quoted in part
    ("%1,75'e geriledi ve", "geriledi ve 123,456 milyar"),          # the two overlap
])
def test_a_text_cell_that_overlaps_its_snippet_is_accepted(text, snippet):
    cell = _cell(section="week_diff", printed=None, unit=None, text=text, snippet=snippet)
    assert extract.check_cell(cell, PAGES)["status"] == extract.OK


def test_the_file_states_its_report_and_every_cell_becomes_a_row():
    report, rows = extract.check({"schema": 1, "report": REPORT,
                                  "cells": [_cell(), _cell(printed="302"), "not a cell"]}, PAGES)
    assert report == {"run": "X9", "report_date": date(2026, 1, 3)}
    assert [r["status"] for r in rows] == [extract.OK, extract.REJECTED, extract.REJECTED]


@pytest.mark.parametrize("printed", ["3 Ocak 2026", "03.01.2026", "2026-01-03"])
def test_the_report_date_is_read_from_the_pdfs_own_page(printed):
    page_1 = f"Kapak\nRapor tarihi {printed}\n"
    report, _ = extract.check({"schema": 1, "report": dict(REPORT, date_printed=printed), "cells": []},
                              [page_1, PAGE_2])
    assert report["report_date"] == date(2026, 1, 3)


@pytest.mark.parametrize("change, match", [
    ({"date_printed": "4 Ocak 2026"}, "not on page 1"),                         # not printed there
    ({"report_date": "2026-01-10"}, "does not match"),                          # printed, but another day
    ({"date_page": 2}, "not on page 2"),
    ({"date_page": 9}, "not in the PDF"),
    ({"date_printed": None}, "date_printed"),
    ({"date_printed": "Ocak"}, "not a date"),
])
def test_a_report_date_the_pdf_does_not_print_is_refused(change, match):
    with pytest.raises(ValueError, match=match):
        extract.check({"schema": 1, "report": dict(REPORT, **change), "cells": []}, PAGES)


def test_a_hand_reading_of_another_layouts_tables_is_checked_like_any_other():
    """avo, 23 Dec 2026: the two reports in another shape are read too; the firewall still checks every cell."""
    report, rows = extract.check({"schema": 1, "report": dict(REPORT, layout="tables"),
                                  "cells": [{"section": "credit_spreads", "item": "x", "printed": "1", "unit": "bp",
                                             "page": 1, "snippet": "not on the page"}]}, PAGES)
    assert str(report["report_date"]) == "2026-01-03" and rows[0]["status"] == extract.REJECTED


def test_a_report_in_another_layout_is_refused_as_such():
    with pytest.raises(extract.OtherLayout, match="old_shape"):
        extract.check({"schema": 1, "report": dict(REPORT, layout="old_shape"), "cells": []}, PAGES)


@pytest.mark.parametrize("bad", [None, [], {"schema": 2, "cells": []}, {"schema": 1}, {"schema": 1, "cells": {}},
                                 {"schema": 1, "report": ["not", "a", "dict"], "cells": []},
                                 {"schema": 1, "report": {"layout": "numbered"}, "cells": []},
                                 {"schema": 1, "report": dict(REPORT, report_date="3 Oca"), "cells": []}])
def test_a_file_that_is_not_a_reading_is_refused(bad):
    with pytest.raises(ValueError):
        extract.check(bad, PAGES)


@pytest.mark.parametrize("printed, snippet", [("12", "Endeks HY12 301 bp")])
def test_a_token_glued_to_a_letter_is_not_a_token(printed, snippet):
    # #2254 BC-CRED-F4: "12" inside "HY12" is part of a word, not the printed number
    pages = [PAGE_1, PAGE_2 + snippet + "\n"]
    row = extract.check_cell(_cell(printed=printed, snippet=snippet), pages)
    assert row["status"] == extract.REJECTED and row["reason"] == f"token {printed!r} not in its snippet"


# #2520: pdftotext -layout parts table cells with a run of spaces; a run of two or more is a column gap, not the
# single space of a thousands group or a spaced sign. The row is invented.
GAP_PAGES = [PAGE_1, "2  Hazine getirileri\n   Vade      2 Oca     Son rapor    Fark     FRED\n"
                     "   10 yıl      %5,00    %5,09    -9    %4,96\n"
                     "   Toplam 1\n   234 bps;  işaret -     11 bp; fark -\n11 bp\n   oran %   12 bp\n"]


@pytest.mark.parametrize("printed, value", [("%5,09", 5.09), ("-9", -9.0), ("%4,96", 4.96)])
def test_a_cell_a_column_gap_from_its_neighbour_is_read(printed, value):
    unit = "pct" if "%" in printed else "bp"
    row = extract.check_cell(_cell(item="10 yıl", printed=printed, unit=unit, page=2,
                                   snippet="10 yıl %5,00 %5,09 -9 %4,96"), GAP_PAGES)
    assert row["status"] == extract.OK and row["value"] == value


@pytest.mark.parametrize("text", [
    PAGE_2, GAP_PAGES[1], "  lead  and\ttrail  \n", "a b  c\n\n   d \t e", "",
])
def test_the_marked_page_lines_up_with_the_squashed_page(text):
    assert extract._gaps(text).replace("\t", " ") == extract._squash(text)


@pytest.mark.parametrize("printed, snippet", [
    ("234", "Toplam 1 234 bps"),                # a line break between a number and its thousands group
    ("11", "işaret - 11 bp"),                   # a sign a column gap before its number
    ("11", "fark - 11 bp"),                     # a sign a line break before its number
    ("12", "oran % 12 bp"),                     # a percent sign a column gap before its number
])
def test_a_line_break_or_a_sign_before_a_gap_is_still_rejected(printed, snippet):
    row = extract.check_cell(_cell(printed=printed, snippet=snippet), GAP_PAGES)
    assert row["status"] == extract.REJECTED and row["reason"] == f"token {printed!r} not in its snippet"
