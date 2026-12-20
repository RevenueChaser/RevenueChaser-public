"""#2571: the ``debt.note`` check rejected correct totals.

The R2 recheck of 20 Dec 2026 dropped about 15-20 right totals: a quote of the current-year column only of a
two-column table, a quote that joins two places of the note with "...", and a total the quote writes with its own
scale word ("$200.0 million") in a note whose table is in thousands. A prior-year column alone stays rejected.
"""
from __future__ import annotations

from revenuechaser.rcdata import sec_debt_note as note

from .test_sec_debt_note import block, reply

TABLE = ("(in millions)\nTerm loan due 2028 500.0 480.0\nRevolver — 150.0\nSenior notes 5.25% 300.0 300.0\n"
         "Total debt $ 800.0 $ 930.0")
#: The same table as the note store writes it: one cell per line (``sec_notes._BREAK_TAGS``), "$" glued to a cell.
CELLS = ("(in millions)\nTerm loan due 2028\n500.0\n480.0\nRevolver\n$—\n$150.0\nSenior notes 5.25%\n300.0\n300.0\n"
         "Total debt\n$\n800.0\n$\n930.0")


def _check(quote: str, total: float, *, text: str = TABLE, scale: int = 1_000_000, **over) -> dict:
    msg = note.build_user("ACME", "10-K", [block(text=text)])
    body = {"total_debt": total, "long_term": None, "current": None, "quote": quote, "scale": scale, **over}
    return note.check(note.parse(reply(**body)), msg)


def test_a_quote_of_the_current_year_column_only_is_kept_and_the_prior_year_alone_is_not():
    for text in (TABLE, CELLS):
        got = _check("Total debt $ 800.0", 800.0, text=text)
        assert "unsupported" not in got and got["total_usd"] == 800.0 * 1e6
        got = _check("Term loan due 2028 500.0 Revolver — Senior notes 5.25% 300.0", 800.0, text=text)
        assert "unsupported" not in got and got["total_usd"] == 800.0 * 1e6, text
        for quote in ("Total debt 930.0", "Term loan due 2028 480.0 Revolver 150.0 Senior notes 5.25% 300.0"):
            got = _check(quote, 930.0, text=text)
            assert got["total_usd"] is None and got["unsupported"] == "quote not in the note", quote
    # An empty current-year cell is never skipped, however the dash is written.
    for text in (TABLE, CELLS, "Revolver\u200b—\u200b150.0", "Revolver (—) 150.0"):
        assert _check("Revolver 150.0", 150.0, text=text)["unsupported"] == "quote not in the note", text
    # A label number or a footnote mark is not a column.
    for text, quote in (("Term loan B-2 500.0 480.0", "Term loan B-2 480.0"),
                        ("Total debt (1) 800.0 930.0", "Total debt (1) 930.0"),
                        ("Tranche 2 500.0 480.0", "Tranche 2 480.0"),
                        ("Total debt 1 800.0 930.0", "Total debt 1 930.0")):
        got = _check(quote, float(quote.split()[-1]), text=text)
        assert got["unsupported"] == "quote not in the note", quote


def test_ellipsis_joins_are_checked_part_by_part_in_order():
    for text in (TABLE, CELLS):
        for join in (" ... ", " . . . ", " [...] ", "…"):
            quote = f"Term loan due 2028 500.0{join}Total debt 800.0"
            got = _check(quote, 800.0, text=text)
            assert "unsupported" not in got, quote
        assert "unsupported" not in _check("Term loan due 2028 500.0 ... Total debt $ 800.0", 800.0, text=text)
        got = _check("Total debt 800.0 ... Term loan due 2028 500.0", 800.0, text=text)        # out of order
        assert got["unsupported"] == "quote not in the note"
        got = _check("Term loan due 2028 500.0 ... Total debt 800.0 at year end", 800.0, text=text)
        assert got["unsupported"] == "quote not in the note"


def test_a_total_the_quote_writes_with_its_own_scale_word_is_kept():
    text = ("(in thousands)\nDeferred financing costs 1,234 1,500\nOn December 31, 2025 the Company had borrowed "
            "$200.0 million under the revolving credit facility.")
    got = _check("the Company had borrowed $200.0 million under the revolving credit facility", 200.0, text=text)
    assert "unsupported" not in got and got["total_usd"] == 200.0 * 1e6
    got = _check("the Company had borrowed $200.0 million under the revolving credit facility", 200.0, text=text,
                 scale=1_000)
    assert got["unsupported"] == "the scale is not the note's"      # the quote's own word wins over the caption
    # Without a scale word in the quote the caption still decides.
    got = _check("Total debt $ 800.0", 800.0, text=TABLE.replace("(in millions)", "(in thousands)"))
    assert got["unsupported"] == "the scale is not the note's"
