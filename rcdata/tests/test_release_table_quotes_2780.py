"""#2780: a quote of a release's table keeps no line tag of ours, and a list cut by its cap says so.

``strip_html`` ends a line at every ``</p>``, inside a table cell too, so AAOI's reconciliation rows stood as a label
line and a figure line. The lists that took a quote over both are gone since ``earnings.call-5`` (#2719).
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


def out(quote: str = "Gross profit was up.", source: str = "T0") -> dict:
    return {"item": "Gross profit", "source": source, "quote": quote}


def read(*items: dict) -> dict:
    return cr.check(cr.parse(json.dumps({"not_in_guide": list(items)})), MESSAGE)


def test_a_quote_takes_one_row_of_the_table_and_our_line_tag_is_no_part_of_it():
    assert cr.sources(MESSAGE)["R3"] == ("release", "$ 76,155"), "the label and its figure are two lines"
    row, one = "GAAP total gross profit (a) $ 76,155", "[R3] $ 76,155"
    got = cr.check(cr.parse(json.dumps({"key_numbers": [
        {"name": "Gross profit", "period": "quarter", "value": 76155, "unit": "USD thousand", "source": s, "quote": q}
        for s, q in (("R3", row), ("R3", one),
                     ("R3", "$ 76,155 Share-based compensation expense"),              # the figure of the row above
                     ("R2", f"{row} Share-based compensation expense 1,204"),          # two rows
                     ("T0", f"Gross profit was up. {row}"))]})), MESSAGE)              # a turn is no release line
    assert [(x["source"], x["quote"]) for x in got["key_numbers"]] == [("R2", row), ("R3", "$ 76,155")]
    assert [(d["index"], d["why"]) for d in got["dropped"]] == [(i, "quote not in its source") for i in (2, 3, 4)]
    against = ar.check(ar.parse(json.dumps({"against": [
        {"source": s, "quote": q, "kind": "other", "point": "Gross profit", "value": 76155}
        for s, q in (("R2", row), ("R3", one))]})), MESSAGE)
    assert [x["quote"] for x in against["against"]] == ["$ 76,155"]
    assert [(d["index"], d["why"]) for d in against["dropped"]] == [(0, "quote not in its source")]


def test_a_cut_list_names_what_it_left_out():
    """A list with a cap of its own (``risks``) and one with the common cap."""
    risk = {"risk": "Gross profit", "source": "T0", "quote": "Gross profit was up."}
    many = {"not_in_guide": ([out()], cr.MAX_ITEMS), "risks": ([risk], cr.CAPS["risks"])}
    got = cr.check(cr.parse(json.dumps({f: item * (cap + 2) for f, (item, cap) in many.items()})), MESSAGE)
    assert {f: len(got[f]) for f in many} == {f: cap for f, (_, cap) in many.items()}
    assert got["dropped"] == [{"field": f, "index": i, "why": "over MAX_ITEMS"}
                              for f, (_, cap) in many.items() for i in (cap, cap + 1)]
    assert (got["checked"]["kept"], got["checked"]["dropped"]) == (sum(cap for _, cap in many.values()), 0), \
        "a cut item failed no check"


def test_a_long_list_is_kept_whole():
    """The longest lists measured on 24 Dec 2026: 29 segment lines (LEN) and 28 points against a quarter (DAVA)."""
    got = read(*[out()] * 29)
    assert (len(got["not_in_guide"]), got["dropped"]) == (29, [])
    point = {"kind": "other", "point": "Gross profit", "source": "T0", "quote": "Gross profit was up."}
    against = ar.check(ar.parse(json.dumps({"against": [point] * 28})), MESSAGE)
    assert (len(against["against"]), against["dropped"]) == (28, [])


def test_an_item_that_fails_its_check_takes_no_place():
    """The cap counts checked items: invalid ones before them must not push valid ones out (#2799)."""
    got = read(*[out("Not said.")] * cr.MAX_ITEMS, *[out()] * 2)
    assert (len(got["not_in_guide"]), got["checked"]["dropped"]) == (2, cr.MAX_ITEMS)
    point = {"kind": "other", "point": "Gross profit", "source": "T0", "quote": "Gross profit was up."}
    against = ar.check(ar.parse(json.dumps({"against": [{**point, "quote": "Not said."}] * ar.MAX_ITEMS
                                            + [point] * 2})), MESSAGE)
    assert (len(against["against"]), against["checked"]["dropped"]) == (2, ar.MAX_ITEMS)
