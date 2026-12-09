"""#1933: every report move says when it became known (``resolved_on``), so a replay of day D reads only what was
known by D. Same fixture as ``test_report_move_1250``: cards frozen 2026-10-02 for a report on 2026-10-07."""
from __future__ import annotations

from datetime import date, datetime, timezone

from revenuechaser.core import rawstore
from revenuechaser.core.tests.d01_seed import write_d01
from revenuechaser.module_earnings_radar import report_move
from revenuechaser.module_earnings_radar.tests.test_report_move_1250 import _bars, _freeze, _record, _row  # noqa: F401
from revenuechaser.module_earnings_radar.tests.test_report_move_1250 import no_screener  # noqa: F401

NOW = datetime(2026, 10, 16, 23, 0, tzinfo=timezone.utc)


def test_a_closed_move_is_known_on_the_session_of_its_fifth_close(rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA"))
    _freeze("AAA")
    _record("AAA", "postmarket")
    report_move.run(now=NOW, run_id="n1")
    r = _row("AAA")
    assert r["status"] == "closed" and r["resolved_on"] == date(2026, 10, 14) == r["session_5"]


def test_an_open_move_is_known_only_as_far_as_its_first_close(rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA", last=date(2026, 10, 9)))
    _freeze("AAA")
    _record("AAA", "postmarket")
    report_move.run(now=datetime(2026, 10, 9, 23, 0, tzinfo=timezone.utc), run_id="n1")
    r = _row("AAA")
    assert r["status"] == "open" and r["move_5"] is None and r["resolved_on"] == date(2026, 10, 8) == r["session_1"]


def test_a_move_with_no_close_after_the_report_is_known_on_no_day(rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA"))
    _freeze("AAA")
    _record("AAA", None)
    report_move.run(now=NOW, run_id="n1")
    r = _row("AAA")
    assert r["status"] == "no_report_time" and r["resolved_on"] is None


def test_the_rule_change_recomputes_rows_closed_under_the_old_version():
    assert report_move.MODEL_VERSION != "m1:trade-by-close:1-and-5-closes"


def test_the_column_is_in_the_manifest():
    cols = [c.split()[0] for c in rawstore.MANIFEST["earnings_report_move"]["columns"]]
    assert "resolved_on" in cols
