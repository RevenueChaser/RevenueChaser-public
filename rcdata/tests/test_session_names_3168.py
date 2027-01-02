"""A store build says when a session brought far fewer names than the ones before (#3168)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.rcdata import ops, serving, session_names
from revenuechaser.rcdata.build import __main__ as cli
from revenuechaser.rcdata.build import base, due


def days(*names: int) -> list[tuple[date, int]]:
    """Sessions of the last weeks, the newest today, with a gap of three days after every fifth: weekend and holiday."""
    ends = [date.today() - timedelta(days=i + 3 * (i // 5)) for i in range(len(names))]
    return list(zip(reversed(ends), names))


@pytest.mark.parametrize("names, drop", [
    ([4765] * 12 + [4230], (4230, 4765)),                     # iv_daily on 17 Dec 2026
    ([4765] * 12 + [4230] + [4240] * 20, (4230, 4765)),        # it stays named although the level is the usual one now
    ([4765] * 12 + [4230, 4700], None),                       # back
    ([4765] * 12 + [4500], None),                             # an ordinary day
    ([4765] * 9 + [1000], None),                              # a new table: too few sessions to judge
    ([12] * 12 + [3], None),                                  # a source of a dozen names
    ([4765] * 12 + [0], (0, 4765)),                           # a source that went away
])
def test_a_drop_is_named_until_a_session_is_back(names, drop):
    got = session_names.dropped(days(*names))
    assert (got and got[1:]) == drop


def _serve(rows: dict[tuple[str, str], list[int]]) -> None:
    """A live ``options`` file: ``{(table, source): names per session}``."""
    with serving.build("options") as b:
        for table in {t for t, _ in rows}:
            b.con.execute(f"CREATE TABLE {table} (session_date DATE, ticker TEXT, source TEXT)")
        for (table, source), names in rows.items():
            for day, n in days(*names):
                b.con.execute(f"INSERT INTO {table} SELECT ?, 'T' || range, ? FROM range({n})", [day, source])
        b.con.execute("CREATE TABLE no_session (ticker TEXT)")
        held = [t for t, in b.con.execute("SELECT table_name FROM duckdb_tables()").fetchall()]
        b.swap({t: b.con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in held})


def test_every_table_with_a_session_is_counted_per_source_and_the_row_closes():
    before = {("iv_daily", "ibkr"): [300] * 13, ("option_eod", "thetadata"): [90] * 13}
    _serve({("iv_daily", "thetadata"): [100] * 12 + [80], **before, ("option_eod", "thetadata"): [90] * 12 + [40],
            ("report_option_day", "thetadata"): [460] * 12 + [400],      # the names near a report (2 Jan 2027)
            ("a_table_of_tomorrow", "x"): [100] * 12 + [80], ("iv_daily", "uw"): [100] * 5 + [0] * 8})
    assert session_names.after_build("options") == 2
    found = {(d["table"], d["source"], d["session"], d["names"], d["before"]) for d in session_names.named()}
    today = date.today().isoformat()                          # the watch list's table and an ended source are not judged
    assert found == {("iv_daily", "thetadata", today, 80, 100), ("a_table_of_tomorrow", "x", today, 80, 100)}
    serving.live_path("options").unlink()                     # the next build holds other tables: not its shrink check
    _serve({("iv_daily", "thetadata"): [100] * 13, **before})
    assert session_names.after_build("options") == 0 and session_names.named() == []


def test_a_source_that_lands_a_session_later_is_not_a_drop_until_the_next_one():
    """``price_bar_daily`` holds the index bar of a session before the equity bars of it are in."""
    _serve({("price_bar_daily", "index"): [1] * 13, ("price_bar_daily", "bars"): [100] * 12 + [0]})
    assert session_names.after_build("options") == 0
    serving.live_path("options").unlink()
    _serve({("price_bar_daily", "index"): [1] * 14, ("price_bar_daily", "bars"): [100] * 12 + [0, 0]})
    assert session_names.after_build("options") == 1 and session_names.named()[0]["names"] == 0


def test_a_build_of_the_queue_is_counted_and_a_skipped_one_is_not(monkeypatch):
    from revenuechaser.rcdata.build import DATASETS
    name = next(n for n, d in DATASETS.items() if d.kind == "options")
    counted = []
    monkeypatch.setattr(base, "run_batch", lambda batch, **k: [
        ops.finish_request(r["id"], "done") or {"dataset": r["dataset"], "result": result[0]} for r in batch])
    monkeypatch.setattr(base, "format_check", lambda row: "")
    monkeypatch.setattr(session_names, "after_build", counted.append)
    for result in (["changed"], ["skipped"]):
        ops.enqueue(name, by=due.REQUESTED_BY)
        cli._run_queue(name, once=True)
    assert counted == ["options"]                              # a fetch-only or skipped run built nothing


def test_a_count_that_fails_is_a_line_in_the_log(caplog):
    assert session_names.after_build("options") == 0           # no file here
    assert "session names of options not counted" in caplog.text


def test_the_tables_without_a_line_say_why():
    assert all(session_names.NO_LINE.values()) and all(session_names.ENDED.values())
    assert all(0 < line < 1 for line in session_names.LINES.values())
