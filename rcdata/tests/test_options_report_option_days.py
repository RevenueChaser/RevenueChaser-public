"""``thetadata/report_option_days`` (#2963): the lock on the load, the rows of its two files and the reader. Every number
and id below is invented (F38)."""
from __future__ import annotations

import hashlib
import json
from datetime import date

import duckdb
import pytest

from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import DATASETS, base, due
from revenuechaser.rcdata.build.options import report_option_days as rod
from revenuechaser.rcdata.build.options import tables

LEDGER = "2026-01-01 BT06 stopped at an invented gate"
R1, R2 = date(2025, 3, 14), date(2025, 6, 13)
A, B = "000001:01", "000002:01"
# sid, rdq, t0, d, state, close_t0
COVER = [(A, R1, "2025-03-13", "2025-03-12", "answered", True), (A, R1, "2025-03-13", "2025-03-13", "answered", True),
         (A, R1, "2025-03-13", "2025-03-11", "no data", True),
         (A, R2, "2025-06-12", "2025-06-12", "answered", True),
         (B, R1, "2025-03-13", "2025-03-13", "answered", False)]          # no close on t0: the whole report is not read
# sid, rdq, grp, d, up, down, s_up, s_down
DAYS = [(A, R1, "short", "2025-03-13", 30000.0, 0.0, 12000.0, 0.0),
        (A, R1, "leaps", "2025-03-13", 0.0, 45000.0, 0.0, 45000.0),
        (A, R2, "short", "2025-06-12", 11000.0, 22000.0, 11000.0, 0.0)]


@pytest.fixture(autouse=True)
def roots(market_roots):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)


def _parquet(path, columns: str, rows: list[tuple]) -> str:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t ({columns})")
    if rows:
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(rows[0]))})", rows)
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
    con.close()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _put(cover=COVER, days=DAYS, **load) -> None:
    rod.folder().mkdir(parents=True, exist_ok=True)
    shas = {"cover_sha256": _parquet(rod.folder() / rod.COVER_FILE, "sid TEXT, rdq DATE, t0 DATE, d DATE, state TEXT, "
                                     "close_t0 BOOLEAN", cover),
            "days_sha256": _parquet(rod.folder() / rod.DAYS_FILE, "sid TEXT, rdq DATE, grp TEXT, d DATE, up DOUBLE, "
                                    "down DOUBLE, s_up DOUBLE, s_down DOUBLE", days)}
    (rod.folder() / rod.LOAD_FILE).write_text(json.dumps({**shas, "ledger": LEDGER, **load}), encoding="utf-8")


def _run() -> dict:
    return base.run_request({"dataset": rod.NAME, "params": {}}, attended_ok=True, sleep=lambda s: None)


def _served() -> dict[str, list[tuple]]:
    """Both served tables without the columns that say when they were loaded."""
    with serving.open_read("options") as con:
        return {t: con.execute(f"SELECT * EXCLUDE (fetched_at, run_id) FROM {t} ORDER BY ALL").fetchall()
                for t in rod.OWNED}


# ── the lock ──

@pytest.mark.parametrize("why, load", [
    ("sha256", {"days_sha256": "0" * 64}), ("sha256", {"cover_sha256": "0" * 64}),
    ("ledger", {"ledger": ""}), ("ledger", {"ledger": "avo said so"}),
    ("ledger", {"ledger": "2026-01-01 BT060 stopped"}), ("needs", {"ledger": None})])
def test_a_wrong_file_or_no_ledger_row_writes_nothing(why, load):
    _put(**load)
    row = _run()
    assert row["result"] == "failed" and "refused" in row["note"] and why in row["note"], row["note"]
    assert not any(rod.partition(t).exists() for t in rod.OWNED) and not rod.typed_path().exists()
    assert not serving.live_path("options").exists()


def test_without_a_load_file_a_run_is_refused():
    _put()
    (rod.folder() / rod.LOAD_FILE).unlink()
    row = _run()
    assert row["result"] == "failed" and "no load.json" in row["note"]
    assert not rod.partition("report_option_day").exists()


def test_it_never_starts_by_itself():
    """Not before the first load, not after a refused one, and not after a good one, however long ago."""
    ds = DATASETS[rod.NAME]
    assert due.is_due(ds, "full") == (False, due.ATTENDED_WHY)
    _put(ledger="")
    assert _run()["result"] == "failed" and due.is_due(ds, "full") == (False, due.ATTENDED_WHY)
    _put()
    assert _run()["result"] == "changed" and ops.ever_built(rod.NAME)
    ops.record_check(rod.NAME, "unchanged", source_as_of="2025-06-12", checked_on="2025-06-13")
    assert due.is_due(ds, "full") == (False, due.ATTENDED_WHY)
    queued = base.run_request({"dataset": rod.NAME, "params": {}, "requested_by": "settings"}, sleep=lambda s: None)
    assert queued["result"] == "skipped"         # a Fetch press waits for a person's own run


@pytest.mark.parametrize("what, cover, days", [
    ("unknown state", [*COVER, (B, R2, "2025-06-12", "2025-06-12", "maybe", True)], DAYS),
    ("cover keys twice", [*COVER, COVER[0]], DAYS),
    ("day keys twice", COVER, [*DAYS, DAYS[0]]),
    ("unknown group", COVER, [*DAYS, (A, R1, "year", "2025-03-13", 1.0, 0.0, 1.0, 0.0)]),
    ("no day at all for 3 read sessions", COVER, []), ("the cover is empty", [], DAYS),
    ("without a key", [*COVER, (None, R2, "2025-06-12", "2025-06-12", "answered", True)], DAYS),
    ("without a key", [*COVER, (" ", R2, "2025-06-12", "2025-06-12", "answered", True)], DAYS),
    ("without a key", [*COVER, (B, R2, None, "2025-06-12", "answered", True)], DAYS),
    ("after t0", [*COVER, (B, R2, "2025-06-12", "2025-06-13", "answered", True)], DAYS),
    ("missing or below zero", COVER, [*DAYS, (A, R1, "short", "2025-03-12", 1.0, None, 1.0, 0.0)]),
    ("missing or below zero", COVER, [*DAYS, (A, R1, "short", "2025-03-12", 1.0, 0.0, -1.0, 0.0)]),
    ("does not call read", COVER, [*DAYS, (B, R2, "short", "2025-06-12", 1.0, 0.0, 1.0, 0.0)]),
    ("does not call read", COVER, [*DAYS, (A, R1, "short", "2025-03-11", 1.0, 0.0, 1.0, 0.0)]),
    ("does not call read", COVER, [*DAYS, (B, R1, "short", "2025-03-13", 1.0, 0.0, 1.0, 0.0)])])
def test_a_file_that_contradicts_itself_writes_nothing(what, cover, days):
    _put(cover, days)
    row = _run()
    assert row["result"] == "failed" and what in row["note"], row["note"]
    assert not any(rod.partition(t).exists() for t in rod.OWNED)


def test_a_file_changed_after_its_check_writes_nothing(monkeypatch):
    _put()
    real = rod._read

    def swapped(con):
        _parquet(rod.folder() / rod.DAYS_FILE, "sid TEXT, rdq DATE, grp TEXT, d DATE, up DOUBLE, down DOUBLE, "
                 "s_up DOUBLE, s_down DOUBLE", DAYS[:1])
        real(con)

    monkeypatch.setattr(rod, "_read", swapped)
    row = _run()
    assert row["result"] == "failed" and "sha256" in row["note"], row["note"]
    assert not any(rod.partition(t).exists() for t in rod.OWNED)


def test_a_load_without_its_build_is_refused():
    _put()
    row = base.run_request({"dataset": rod.NAME, "params": {"no_duckdb": True}}, attended_ok=True, sleep=lambda s: None)
    assert row["result"] == "failed" and "runs whole" in row["note"], row["note"]
    assert not any(rod.partition(t).exists() for t in rod.OWNED)


# ── the rows ──

def test_the_files_become_the_two_tables_and_the_same_pair_gives_the_same_rows():
    _put()
    row = _run()
    assert row["result"] == "changed", row["note"]
    first = _served()
    assert len(first["report_option_day"]) == 3 and len(first["report_option_cover"]) == 5
    with serving.open_read("options") as con:
        assert con.execute("SELECT DISTINCT ledger, source, observed FROM report_option_day").fetchall() == [
            (LEDGER, "thetadata", False)]
        assert con.execute("SELECT security_id, session_date, read, reason FROM report_option_cover WHERE NOT read "
                           "ORDER BY ALL").fetchall() == [(A, date(2025, 3, 11), False, "no data"),
                                                          (B, date(2025, 3, 13), False, "no close on t0")]
    assert _run()["result"] == "unchanged"
    rod.typed_path().unlink()                    # typed again from the same files
    assert _run()["result"] == "changed" and _served() == first


def test_a_corrected_pair_replaces_every_row():
    """Also a much smaller one: it needs no ``allow_shrink``, and it does not hold back the kind's other tables."""
    _put()
    _run()
    _put(COVER[:2], [(A, R1, "short", "2025-03-13", 5.0, 6.0, 5.0, 6.0)])
    row = _run()
    assert row["result"] == "changed", row["note"]
    got = _served()
    assert len(got["report_option_cover"]) == 2 and [r[4:6] for r in got["report_option_day"]] == [(5.0, 6.0)]


@pytest.mark.parametrize("writes", [1, 2])
def test_a_corrected_load_that_dies_on_the_way_reads_as_not_read(monkeypatch, writes):
    """Died after the first or the second file: a build in between never shows a quiet session or old dollars."""
    _put()
    _run()
    _put([(A, R1, "2025-03-13", "2025-03-13", "no data", True), *COVER[3:]], DAYS[2:])
    real, done = base.write_parquet, []

    def dies(con, select, final):
        if len(done) == writes:
            raise RuntimeError("killed")
        done.append(real(con, select, final))
        return done[-1]

    with monkeypatch.context() as m:
        m.setattr(base, "write_parquet", dies)
        assert _run()["result"] == "failed"
    with monkeypatch.context() as m:             # another run builds the kind from what lies there
        m.setattr(rod.ReportOptionDays, "fetch", lambda self, ctx, as_of: [])
        assert _run()["result"] != "failed"
    rows = read.report_option_days([A, B])
    assert {(r["read"], r["reason"], r["short_up"], r["leaps_down"]) for r in rows} == {
        (False, rod.UNFINISHED, None, None)}
    assert _run()["result"] == "changed"         # the next run does it whole
    assert [(r["read"], r["reason"], r["short_up"]) for r in read.report_option_days(A)] == [
        (False, "no data", None), (True, None, 11000.0)]


def test_a_load_whose_build_failed_is_named_by_the_run_that_builds_it(monkeypatch):
    _put()
    with monkeypatch.context() as m:
        m.setattr(tables, "build_tables", lambda *a, **k: 1 / 0)
        assert _run()["result"] == "failed"
    assert not serving.live_path("options").exists()
    row = _run()
    assert (row["result"], row["added"], row["removed"]) == ("changed", 8, 0), row["note"]
    assert _run()["result"] == "unchanged"


# ── the reader ──

def test_the_reader_tells_a_quiet_session_from_one_not_read_and_keeps_to_its_security():
    _put()
    _run()
    rows = read.report_option_days([A], start=R1, end=R1)
    assert [(r["session_date"].day, r["read"], r["reason"], r["short_up"], r["short_s_up"], r["leaps_down"])
            for r in rows] == [(11, False, "no data", None, None, None), (12, True, None, None, None, None),
                               (13, True, None, 30000.0, 12000.0, 45000.0)]
    for span, want in (({}, {R1, R2}), ({"start": R1}, {R1, R2}), ({"end": R2}, {R1, R2}), ({"end": R1}, {R1}),
                       ({"start": R2}, {R2}), ({"start": date(2025, 3, 15), "end": date(2025, 6, 12)}, set())):
        assert {r["report_day"] for r in read.report_option_days(A, **span)} == want, span
    assert [(r["read"], r["reason"]) for r in read.report_option_days([B])] == [(False, "no close on t0")]
    assert read.report_option_days([]) == [] == read.report_option_days(["000003:01"])


def test_the_reader_joins_its_tables_on_equalities_only(monkeypatch):
    """A join on anything else compares every row with every row: 85 s a panel once the tables held the real rows, and
    nothing to see on a handful of them. So the plan is read, not the clock."""
    _put()
    _run()
    asked, real = [], read._rows
    monkeypatch.setattr(read, "_rows", lambda table, sql, params, **k: asked.append((sql, params)) or real(table, sql, params, **k))
    assert len(read.report_option_days([A, B], start=R1, end=R2)) == 5
    (sql, params), = asked
    with serving.open_read("options") as con:
        plan = "\n".join(r[1] for r in con.execute(f"EXPLAIN {sql}", params).fetchall())
    assert plan.count("HASH_JOIN") == 2 and "NL_JOIN" not in plan and "NESTED_LOOP" not in plan, plan


def test_a_file_built_before_the_tables_reads_as_no_rows():
    assert read.report_option_days([A]) == []                                # no options file at all
    con = duckdb.connect(str(serving.live_path("options")))
    con.execute("CREATE TABLE option_flow_daily (x INTEGER)")
    con.close()
    assert read.report_option_days([A]) == []


def test_the_tables_are_registered():
    assert DATASETS[rod.NAME].tables == rod.OWNED
    for name in rod.OWNED:
        assert tables.TABLES[name].sources == (rod.NAME,)
        assert read.DATASET_OF_TABLE[name] == rod.NAME and read.KIND_OF_TABLE[name] == "options"
