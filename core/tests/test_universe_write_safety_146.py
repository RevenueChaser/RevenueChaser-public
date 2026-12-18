"""#146 (U4 / D6): a partial pull is flagged on the board's provenance line.

The write lock and the Yahoo partial/full pull this file once covered went with ``core/universe_fetch.py``; the
provenance line is what is left (#2248 xs3-35-I9).
"""
from __future__ import annotations


# ── the visible flag ──────────────────────────────────────────────────────────

def test_the_provenance_line_says_partial_fetch_and_escapes_the_board_name():
    from revenuechaser.core.reporting_common import universe_provenance_html
    plain = universe_provenance_html("2026-10-03T00:00:00+00:00", "Swing Potential")
    flagged = universe_provenance_html("2026-10-03T00:00:00+00:00", "Swing Potential", partial=True)
    assert "partial fetch" not in plain and "partial fetch" in flagged
    hostile = universe_provenance_html("2026-10-03T00:00:00+00:00", "<img src=x>", partial=True)
    assert "<img src=x>" not in hostile






