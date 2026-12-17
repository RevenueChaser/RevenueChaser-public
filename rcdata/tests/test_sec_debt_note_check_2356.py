"""#2356 (LA2-I1), #2266 LA2-F1, LA2-F2, LA2-M1-r, LA2-F4: ``debt.note`` answers are checked against the note sent.

Muse's audit found stated totals the note does not carry: a prior-year column (cik 937966: 4390.9 against the 2025
column's 4,687.6), a total whose quote holds only a discount (cik 102109), and a scale the note never states. Such an
answer keeps its fields and its reason but loses ``total_usd``, the one value the Fundamentals board reads.
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import sec_debt_note as note
from revenuechaser.rcdata.build.sec_reads import debt_note

from .test_sec_debt_note import block, reply

NOTE = ("(in millions)\nLong-term debt 4,687.6 3,699.2\nCommercial paper 691.7 -\n"
        "Total debt 5,379.3 4,390.9")
MESSAGE = note.build_user("ACME", "10-K", [block(text=NOTE)])


def _checked(**over) -> dict:
    body = {"total_debt": 5379.3, "long_term": 4687.6, "current": 691.7, "quote": "Total debt 5,379.3 4,390.9"}
    return note.check(note.parse(reply(**{**body, **over})), MESSAGE)


def test_a_total_the_note_writes_in_the_right_column_is_kept():
    got = _checked()
    assert got["total_usd"] == 5379.3 * 1e6 and "unsupported" not in got


def test_a_quote_that_is_not_in_the_note_loses_its_total():
    got = _checked(quote="Total debt 5,379.3 at year end")
    assert got["total_usd"] is None and got["unsupported"] == "quote not in the note"


def test_a_total_the_quote_does_not_write_loses_its_total():
    got = _checked(total_debt=4390.9, long_term=3699.2, current=691.7, quote="Long-term debt 4,687.6 3,699.2")
    assert got["total_usd"] is None and got["unsupported"] == "the total is not in the quote"


def test_a_scale_the_note_never_states_loses_its_total():
    msg = note.build_user("ACME", "10-K", [block(text="Total debt 5,442")])
    got = note.check(note.parse(reply(quote="Total debt 5,442")), msg)
    assert got["total_usd"] is None and got["unsupported"] == "the scale is not stated in the note"


def test_another_column_than_the_balance_sheet_date_loses_its_total():
    got = _checked(balance_date="2024-12-31")
    assert got["total_usd"] is None and got["unsupported"] == "another column than the balance sheet date"


def test_a_stated_answer_with_nothing_owed_is_none_stated():
    got = note.parse(reply(total_debt=0, long_term=0, current=None))
    assert got == {"status": "none_stated", "total_usd": None}


def test_the_question_runs_the_check():
    assert debt_note.DEBT_NOTE.check is note.check
