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


def test_a_scale_the_note_contradicts_loses_its_total():
    msg = note.build_user("ACME", "10-K", [block(text="(in thousands)\nTotal debt 5,442")])
    for scale in (1_000_000, 1):                    # millions for a thousands note, and an unscaled reading (IPGP)
        got = note.check(note.parse(reply(scale=scale, quote="Total debt 5,442")), msg)
        assert got["total_usd"] is None and got["unsupported"] == "the scale is not the note's", scale
    for caption in ("(in 000's)", "($MM)", "(US$ million)"):
        msg = note.build_user("ACME", "10-K", [block(text=f"{caption}\nTotal debt 5,442")])
        got = note.check(note.parse(reply(scale=1, quote="Total debt 5,442")), msg)
        assert got["unsupported"] == "the scale is not the note's", caption


def test_a_note_that_names_no_scale_says_nothing_either_way():
    msg = note.build_user("ACME", "10-K", [block(text="Total debt 5,442")])
    assert "unsupported" not in note.check(note.parse(reply(quote="Total debt 5,442")), msg)


def test_another_column_than_the_balance_sheet_date_loses_its_total():
    got = _checked(balance_date="2024-12-31")
    assert got["total_usd"] is None and got["unsupported"] == "another column than the balance sheet date"


def test_a_stated_answer_with_nothing_owed_is_none_stated():
    got = note.parse(reply(total_debt=0, long_term=0, current=None))
    assert got == {"status": "none_stated", "total_usd": None}


def test_the_question_runs_the_check():
    assert debt_note.DEBT_NOTE.check is note.check


# ── the review's cases (Fable 5.2 high, 17 Dec 2026: B1, B2, S2, S3) ──────────────────────────────────────────────

def test_a_total_summed_from_the_lines_the_quote_writes_is_kept():
    msg = note.build_user("ACME", "10-K", [block(text="(in millions)\nTerm loan due 2028 500\nRevolver 120\n"
                                                      "Senior notes 300")])
    got = note.check(note.parse(reply(total_debt=920, long_term=None, current=None,
                                      quote="Term loan due 2028 500 Revolver 120 Senior notes 300")), msg)
    assert got["total_usd"] == 920 * 1e6 and "unsupported" not in got


def test_a_stated_reply_without_a_total_is_unusable_not_none_stated():
    assert note.parse(reply(total_debt=None, long_term=None, current=None)) is None
    assert note.parse(reply(total_debt=None, long_term=None, current=None, finance_leases=300)) is None


def test_a_scale_only_in_the_header_is_not_a_scale_the_note_states():
    msg = note.build_user("Thousand Oaks Corp", "10-K", [block(text="(in millions)\nTotal debt 5,442")])
    got = note.check(note.parse(reply(scale=1_000, quote="Total debt 5,442")), msg)
    assert got["unsupported"] == "the scale is not the note's"


def test_the_ifrs_thousands_marks_state_a_scale():
    for mark in ("US$'000", "(000's omitted)", "USD'000", "£000"):
        msg = note.build_user("ACME", "10-K", [block(text=f"{mark}\nTotal debt 5,442")])
        got = note.check(note.parse(reply(scale=1_000, quote="Total debt 5,442")), msg)
        assert "unsupported" not in got, mark
        got = note.check(note.parse(reply(scale=1_000_000, quote="Total debt 5,442")), msg)
        assert got["unsupported"] == "the scale is not the note's", mark


def test_a_respaced_quote_and_a_52_week_year_end_are_kept():
    got = _checked(balance_date="2025-12-28")
    assert "unsupported" not in got
    msg = note.build_user("ACME", "10-K", [block(text="(in millions)\nTotal debt $5,379.3")])
    got = note.check(note.parse(reply(total_debt=5379.3, long_term=None, current=None,
                                      quote="Total debt $ 5,379.3")), msg)
    assert "unsupported" not in got


def test_a_rate_is_never_a_part_of_a_summed_total():
    msg = note.build_user("ACME", "10-K", [block(text="(in millions)\nTerm loan 500 480\nRevolver 120 150\n"
                                                      "Senior notes 5.25% 300 300")])
    quote = "Term loan 500 480 Revolver 120 150 Senior notes 5.25% 300 300"
    assert "unsupported" not in note.check(note.parse(reply(total_debt=920, long_term=None, current=None,
                                                            quote=quote)), msg)
    got = note.check(note.parse(reply(total_debt=925.25, long_term=None, current=None, quote=quote)), msg)
    assert got["unsupported"] == "the total is not in the quote"     # a rate is never a part


def test_a_facility_limit_in_millions_does_not_contradict_a_whole_dollar_table():
    msg = note.build_user("ACME", "10-K", [block(text="Notes payable 1,250,000\nLine of credit 400,000\nThe line "
                                                      "provides for borrowings of up to $2.0 million.")])
    got = note.check(note.parse(reply(scale=1, total_debt=1_650_000, long_term=1_250_000, current=400_000,
                                      quote="Notes payable 1,250,000 Line of credit 400,000")), msg)
    assert "unsupported" not in got and got["total_usd"] == 1_650_000


def test_a_quote_is_found_in_a_note_with_zero_width_spaces_2327():
    zw = note.build_user("ACME", "10-K", [block(text=NOTE.replace("Total debt", "Total\u200b debt\u200b"))])
    got = note.check(note.parse(reply(total_debt=5379.3, long_term=4687.6, current=691.7,
                                      quote="Total debt 5,379.3 4,390.9")), zw)
    assert got["total_usd"] == 5379.3 * 1e6 and "unsupported" not in got
