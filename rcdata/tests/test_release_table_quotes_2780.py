"""#2780: a release's table row whose cells are lines of their own can be quoted, and a list cut by its cap says so.

``strip_html`` ends a line at every ``</p>``, inside a table cell too, so AAOI's reconciliation rows stood as a label
line and a figure line. The model quoted both with our line tag between them, and every row was dropped.
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import against_read as ar, call_read as cr
from revenuechaser.rcdata.sec_sections import strip_html

HTML = ("<p>ACME reports its second quarter.</p><table>"
        "<tr><td><p>GAAP total gross profit (a)</p></td><td><p>$ 76,155</p></td></tr>"
        "<tr><td><p>Share-based compensation expense</p></td><td><p>1,204</p></td><td><p>1,150</p></td></tr>"
        "<tr><td><p>Net debt</p></td><td><p>$ 1.2 billion</p></td></tr>"
        "<tr><td><p>Backlog</p></td><td><p>$ 5.0 billion</p></td></tr>"
        "<tr><td><p>R &amp; D</p></td><td><p>310</p></td></tr></table>")
TURNS = [{"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO", "content": "Gross profit was up."}]
MESSAGE = cr.build_user("ACME", "2026Q2", TURNS, {"text": strip_html(HTML)})


def line(quote: str, amount: float = 76155, source: str = "R2") -> dict:
    return {"label": "GAAP total gross profit", "amount": amount, "unit": "USD thousand", "source": source,
            "quote": quote}


def read(*lines: dict) -> dict:
    return cr.check(cr.parse(json.dumps({"reconciliation": list(lines)})), MESSAGE)


def test_a_table_row_over_two_release_lines_is_kept_without_our_line_tag():
    assert cr.sources(MESSAGE)["R3"] == ("release", "$ 76,155"), "the label and its figure are two lines"
    got = read(line("GAAP total gross profit (a)\n[R3] $ 76,155"),
               line("GAAP total gross profit (a) $ 76,155", source="R3"),
               line("Share-based compensation expense 1,204 1,150", 1204, "R4"),      # its row's two columns
               line("GAAP total gross profit (a) ... 1,204", 1204),                   # an ellipsis into the next row
               line("GAAP total gross profit (a) $ 99,999", 99999),                   # not in the release
               line("Gross profit was up. $ 76,155"),                                 # a turn is not a release line
               line("$ 76,155 Share-based compensation expense", source="R4"),        # the figure of the row above
               line("GAAP total gross profit (a) $ 76,155 Share-based compensation expense 1,204", 1204),
               line("$ 1.2 billion Backlog", 1.2, "R9"),                              # the same, with a unit word
               line("GAAP total gross profit (a) $ 76,155", source="R9"),             # not in the lines it names
               line("GAAP total gross profit (a) $ 76,155", source="R1"),             # the line above the row
               line("$ 5.0 billion R & D", 5, "R11"),                                   # "R & D" is a label too
               line("."))                                                             # no word and no figure
    assert [r["quote"] for r in got["reconciliation"]] == ["GAAP total gross profit (a) $ 76,155"] * 2 + [
        "Share-based compensation expense 1,204 1,150"]
    assert [(d["index"], d["why"]) for d in got["dropped"]] == [(i, "quote not in its source") for i in range(3, 13)]


def test_only_the_lists_no_page_shows_take_a_quote_over_two_lines():
    row = {"source": "R2", "quote": "GAAP total gross profit (a) $ 76,155", "unit": "USD thousand"}
    one = {"source": "R3", "quote": "[R3] $ 76,155", "unit": "USD thousand"}            # one line, our tag taken out
    got = cr.check(cr.parse(json.dumps({
        "one_offs": [{**row, "item": "Gross profit", "amount": 76155}],
        "segment_kpis": [{**x, "name": "Gross profit", "value": 76155, "direction": "stated"}
                         for x in (row, one)]})), MESSAGE)
    assert [x["quote"] for x in got["one_offs"]] == ["GAAP total gross profit (a) $ 76,155"]
    assert [x["quote"] for x in got["segment_kpis"]] == ["$ 76,155"]
    assert [(d["field"], d["index"], d["why"]) for d in got["dropped"]] == [
        ("segment_kpis", 0, "quote not in its source")]
    against = ar.check(ar.parse(json.dumps({"against": [
        {**x, "kind": "other", "point": "Gross profit", "value": 76155} for x in (row, one)]})), MESSAGE)
    assert [x["quote"] for x in against["against"]] == ["$ 76,155"]
    assert [(d["index"], d["why"]) for d in against["dropped"]] == [(0, "quote not in its source")]


def test_a_whole_reconciliation_is_kept_and_a_cut_list_names_what_it_left_out():
    rows = [line("$ 76,155", source="R3")] * 27
    assert len(read(*rows)["reconciliation"]) == 27
    kpi = {"name": "Gross profit", "direction": "stated", "source": "T0", "quote": "Gross profit was up."}
    got = cr.check(cr.parse(json.dumps({"segment_kpis": [kpi] * (cr.MAX_ITEMS + 2)})), MESSAGE)
    assert len(got["segment_kpis"]) == cr.MAX_ITEMS
    assert got["dropped"] == [{"field": "segment_kpis", "index": i, "why": "over MAX_ITEMS"}
                              for i in (cr.MAX_ITEMS, cr.MAX_ITEMS + 1)]
    assert (got["checked"]["kept"], got["checked"]["dropped"]) == (cr.MAX_ITEMS, 0), "a cut item failed no check"


def test_a_long_list_is_kept_whole():
    """The longest lists measured on 24 Dec 2026: 29 segment lines (LEN) and 28 points against a quarter (DAVA)."""
    kpi = {"name": "Gross profit", "direction": "stated", "source": "T0", "quote": "Gross profit was up."}
    got = cr.check(cr.parse(json.dumps({"segment_kpis": [kpi] * 29})), MESSAGE)
    assert (len(got["segment_kpis"]), got["dropped"]) == (29, [])
    point = {"kind": "other", "point": "Gross profit", "source": "T0", "quote": "Gross profit was up."}
    against = ar.check(ar.parse(json.dumps({"against": [point] * 28})), MESSAGE)
    assert (len(against["against"]), against["dropped"]) == (28, [])


def test_an_item_that_fails_its_check_takes_no_place():
    """The cap counts checked items: invalid ones before them must not push valid ones out (#2799)."""
    kpi = {"name": "Gross profit", "direction": "stated", "source": "T0", "quote": "Gross profit was up."}
    got = cr.check(cr.parse(json.dumps({"segment_kpis": [{**kpi, "quote": "Not said."}] * cr.MAX_ITEMS + [kpi] * 2})),
                   MESSAGE)
    assert (len(got["segment_kpis"]), got["checked"]["dropped"]) == (2, cr.MAX_ITEMS)
    point = {"kind": "other", "point": "Gross profit", "source": "T0", "quote": "Gross profit was up."}
    against = ar.check(ar.parse(json.dumps({"against": [{**point, "quote": "Not said."}] * ar.MAX_ITEMS
                                            + [point] * 2})), MESSAGE)
    assert (len(against["against"]), against["checked"]["dropped"]) == (2, ar.MAX_ITEMS)
