"""#566: the Data/Health part that says which boards are behind (``freshness_tab.section``).

What the boards opened (``opens``, ``board_sources.snapshot``, ``history.record_run``) is tested where that code is
(``rcdata/tests/test_serving.py`` and beside it); this file holds the Health tab part only.
"""
from __future__ import annotations

from datetime import datetime, timezone

from revenuechaser.module_settings import freshness_tab

BUILT = datetime(2026, 11, 9, 8, 52, tzinfo=timezone.utc).timestamp()      # 09:52 Amsterdam
RUN = datetime(2026, 11, 9, 9, 10, tzinfo=timezone.utc).timestamp()
LATER = datetime(2026, 11, 9, 15, 1, tzinfo=timezone.utc).timestamp()
BOARD = "module_swing_potential"


REC = {"kind": "prices", "file": "prices.duckdb", "reads": "file", "build_id": "b1", "built_at": BUILT}


def test_the_part_lists_the_boards_to_look_at_first():
    boards = [{"board": "module_comovement", "run_at": RUN, "state": "current",
               "sources": [{**REC, "state": "current", "newest_day": "2026-11-06"}]},
              {"board": BOARD, "run_at": RUN, "state": "behind",
               "sources": [{**REC, "state": "behind", "live_built_at": LATER}]},
              {"board": "module_leaps", "run_at": RUN, "state": "not_recorded", "sources": []}]
    html = freshness_tab.section({"boards": boards}, {BOARD: "Swing Potential"})
    assert html.index("Swing Potential") < html.index("Leaps") < html.index("Comovement")
    assert "1 behind · 1 not recorded yet · 1 current" in html
    assert "live build now <b>9 Nov 16:01</b>" in html                  # Amsterdam, not UTC
    assert "read build <b>9 Nov 09:52</b>" in html and "newest day 6 Nov 2026" in html
    assert "The next Fetch of the board records them" in html


def test_the_part_says_what_it_could_not_read():
    assert "Could not be read: OSError: x" in freshness_tab.section({"error": "OSError: x"})
    assert "No board run is recorded yet" in freshness_tab.section({"boards": []})
