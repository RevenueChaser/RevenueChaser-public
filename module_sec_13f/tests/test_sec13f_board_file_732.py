"""The 13F board's own file, ``boards/sec_13f.duckdb`` (#732, owner 12 Nov 2026).

"13F panosu sonuclarini kendi pano duckdb sine yazmali, taki update etmesi gerekene kadar da oradan okumalali":
the board writes what it shows to its own file and reads it until the ownership build or the day changes. "Çeyrek SEC
o 3 ayı kapsayan zip dosyasini yazdiginda tam sayılsin ve uzerinde daha degisiklik almayacak sekilde kapansin": a
quarter the file holds as closed keeps its rows whatever a later build says.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core import ownership, prices, rawstore
from revenuechaser.module_sec_13f import engine, report, store

Q1, Q2, Q3 = "2026-03-31", "2026-06-30", "2026-09-30"
P1 = "2025-12-31"
P0 = "2018-12-31"                                   # before engine.START_QUARTER: the board does not show it
_BREAKS = ownership.sec13f_filer_breaks           # the real reader, before a fixture replaces it
_SPLITS = ownership.split_factors_13f


def _cell(shares, complete=True, closed=None):
    c = {m: None for m in ownership.SEC13F_METRICS}
    c.update(shares=shares, holders=3, complete=complete)
    if closed is not None:
        c["closed"] = closed
    return c


def _brk(period, shares, cik="1", kind="stopped"):
    return {"period": period, "kind": kind, "shares": shares, "cik": cik, "filer_name": f"Fund {cik}"}


@pytest.fixture
def builder(monkeypatch):
    """The builder's rows and the live build's stamp, set per test."""
    state = {"totals": {}, "breaks": {}, "stamp": "build-1", "reads": 0, "breaks_read": 0}

    def totals(tickers=None):
        state["reads"] += 1
        return {t: p for t, p in state["totals"].items() if tickers is None or t in tickers}
    monkeypatch.setattr(ownership, "sec13f_totals", totals)

    def breaks(tickers, strict=False, periods=None, kind=None):
        got = {t: [b for b in rows if (periods is None or b["period"] in periods) and kind in (None, b["kind"])]
               for t, rows in state["breaks"].items() if t in set(tickers)}
        state["breaks_read"] += sum(map(len, got.values()))
        return {t: rows for t, rows in got.items() if rows}
    monkeypatch.setattr(ownership, "sec13f_filer_breaks", breaks)
    monkeypatch.setattr(store, "source_stamp", lambda: state["stamp"])
    # The prices can be read, and hold none of the names of these tests (#3149).
    monkeypatch.setattr(prices, "quarter_end_closes", lambda tickers, quarters: {"PX": {Q1: 1.0}})
    monkeypatch.setattr(ownership, "split_factors_13f", lambda periods, misdated=None: {"PX": {Q1: 1.0}})
    return state


def test_the_file_lives_beside_the_other_board_files():
    assert "sec_13f" in rawstore.BOARD_DBS
    assert {rawstore._db_of(t) for t in (store.CELLS, store.BREAKS, store.META)} == {"sec_13f"}


def test_a_sync_writes_the_builders_rows_and_the_board_then_reads_the_file(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True), Q2: _cell(110.0, closed=False)}}
    builder["breaks"] = {"AAA": [_brk(Q2, 5.0)]}

    totals, breaks, written = store.sync()
    assert written and totals == builder["totals"] and breaks == builder["breaks"]
    assert store.stored_totals() == builder["totals"] and store.stored_breaks() == builder["breaks"]

    reads = builder["reads"]
    assert engine.load_totals() == builder["totals"]
    assert builder["reads"] == reads                      # current: the board asked the builder nothing
    assert store.sync()[2] is False                       # and a second Refresh writes nothing


def test_a_new_build_is_taken_but_a_closed_quarter_keeps_its_rows(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True), Q2: _cell(110.0, closed=False)}}
    builder["breaks"] = {"AAA": [_brk(Q1, 4.0), _brk(Q2, 5.0)]}
    store.sync()

    # A later build restates the closed quarter, adds a ticker to it, and moves the open one.
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0, closed=True), Q2: _cell(120.0, closed=True)},
                         "BBB": {Q1: _cell(7.0, closed=True), Q2: _cell(8.0, closed=True)}}
    builder["breaks"] = {"AAA": [_brk(Q1, 99.0, cik="9"), _brk(Q2, 6.0)]}
    totals, breaks, written = store.sync()

    assert written
    assert totals["AAA"][Q1]["shares"] == 100.0 and totals["AAA"][Q2]["shares"] == 120.0
    assert totals["BBB"][Q1]["shares"] == 7.0              # a cell the closed quarter lacked (#2152, avo's "A")
    assert sorted((b["period"], b["shares"]) for b in breaks["AAA"]) == [(Q1, 4.0), (Q2, 6.0)]
    assert store.stored_totals() == totals


def test_a_stale_file_is_read_through_without_a_write(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(5.0, closed=True), Q2: _cell(6.0)}}
    assert engine.load_totals() == {"AAA": {Q1: _cell(100.0, closed=True), Q2: _cell(6.0)}}
    assert store.stored_stamp() == "build-1"              # the chart route reads; only a Refresh writes


def test_with_no_ownership_store_nothing_is_written(builder):
    builder["stamp"] = None
    builder["totals"] = {"AAA": {Q1: _cell(1.0)}}
    totals, _breaks, written = store.sync()
    assert written is False and totals == builder["totals"] and store.stored_totals() == {}


def test_an_empty_or_missing_file_reads_as_no_rows():
    assert store.stored_totals() == {} and store.stored_breaks() == {} and store.stored_stamp() is None


def _cells_read_fails(monkeypatch):
    """The board file's cells cannot be read (a lock held past the retries, an IO error); every other read works."""
    real = rawstore.query

    def query(sql, *args, **kwargs):
        if f"FROM {store.CELLS}" in sql:
            raise RuntimeError("locked")
        return real(sql, *args, **kwargs)
    monkeypatch.setattr(rawstore, "query", query)


def test_a_failed_read_of_the_file_writes_nothing_and_keeps_the_closed_quarter(builder, monkeypatch):
    """#2180: the read error itself reaches the caller (it says so on the board); the file keeps its closed quarter
    and its stamp, where a read that came back as no rows used to rewrite every period from the builder."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0, closed=True)}}
    with monkeypatch.context() as m:
        _cells_read_fails(m)
        with pytest.raises(RuntimeError, match="locked"):
            store.sync()
    assert store.stored_totals()["AAA"][Q1]["shares"] == 100.0
    assert store.stored_stamp() == "build-1"


def test_a_failed_read_of_the_builders_breaks_writes_nothing(builder, monkeypatch):
    """#2180 R3: ``sec13f_filer_breaks`` reads as no breaks when its store fails, which is right for a page and wrong
    for the write, which would then drop the open quarter's stored breaks."""
    from revenuechaser.rcdata import read as rcread
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True), Q2: _cell(110.0, closed=False)}}
    builder["breaks"] = {"AAA": [_brk(Q2, 5.0)]}
    store.sync()
    builder["stamp"] = "build-2"
    monkeypatch.setattr(ownership, "sec13f_filer_breaks", _BREAKS)

    def boom(*_a, **_k):
        raise RuntimeError("ownership store locked")
    monkeypatch.setattr(rcread, "filer_breaks_13f", boom)
    with pytest.raises(RuntimeError, match="ownership store locked"):
        store.sync()
    assert store.stored_breaks() == {"AAA": [_brk(Q2, 5.0)]} and store.stored_stamp() == "build-1"


def test_a_file_whose_table_does_not_read_raises_on_the_write_path(builder):
    """#2180 S3: a table that is there but cannot be read (here: no ``period`` column) is an error on the write path,
    not an empty file; the page read stays lenient. A table that is not there at all is still no rows (the first sync,
    ``test_a_sync_writes_the_builders_rows_and_the_board_then_reads_the_file``)."""
    path = rawstore.board_db_path(store.DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(f"CREATE TABLE {store.CELLS} (ticker TEXT, shares DOUBLE)")
    con.close()
    with pytest.raises(duckdb.Error, match="period"):
        store.stored_totals(strict=True)
    assert store.stored_totals() == {}


def test_a_write_that_would_delete_a_closed_quarter_writes_nothing(builder):
    """#2180 S3 (b): the write itself checks, in its transaction, that every closed quarter of the file is kept, so a
    short read or an overlapping sync's older read can never delete one."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    with pytest.raises(RuntimeError, match="not kept"):
        store.write({"AAA": {Q1: _cell(999.0, closed=True)}}, {}, "build-2", keep=set())
    assert store.stored_totals()["AAA"][Q1]["shares"] == 100.0 and store.stored_stamp() == "build-1"


def _stored_at(ticker, period):
    return [r["stored_at"] for r in rawstore.query(
        f"SELECT stored_at FROM {store.CELLS} WHERE ticker = ? AND period = CAST(? AS DATE)", [ticker, period],
        db=store.DB)]


def test_a_closed_quarter_takes_a_cell_it_lacks_once_and_then_keeps_it(builder):
    """#2152 (avo, 13 Dec 2026, "A"): a fund the spine named after its quarter closed gets that quarter's cell and
    breaks from the next build, once; a later build that restates it changes nothing. Before ``START_QUARTER`` (the
    range the board shows) nothing is added (avo, 13 Dec 2026)."""
    builder["totals"] = {"AAA": {P0: _cell(50.0, closed=True), Q1: _cell(100.0, closed=True)}}
    builder["breaks"] = {"AAA": [_brk(Q1, 4.0)]}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"]["BBB"] = {P0: _cell(3.0, closed=True), Q1: _cell(7.0, closed=True)}
    builder["breaks"] = {"BBB": [_brk(P0, 1.0), _brk(Q1, 2.0)]}
    store.sync()
    builder["stamp"] = "build-3"
    builder["totals"]["BBB"] = {P0: _cell(3.0, closed=True), Q1: _cell(70.0, closed=True)}
    builder["breaks"] = {"BBB": [_brk(Q1, 2.0), _brk(Q1, 9.0, cik="9")]}
    store.sync()

    stored = store.stored_totals()
    assert stored["BBB"][Q1]["shares"] == 7.0 and P0 not in stored["BBB"]
    assert stored["AAA"][Q1]["shares"] == 100.0
    assert store.stored_breaks()["BBB"] == [_brk(Q1, 2.0)]


def _not_retaken():
    rawstore.atomic(lambda tx: tx.execute(f"DELETE FROM {store.META} WHERE key = ?", [store.RETAKE_KEY]), db=store.DB)


def test_the_closed_quarters_are_taken_again_once_2860(builder):
    """SPY's closed quarter was stored with twice its shares, a day before the build was right. The next sync takes every
    closed quarter the board shows from the build again, on the same build too; a name the build no longer has and a
    quarter before the board's range stay. Then the quarters are closed again."""
    builder["totals"] = {"SPY": {P0: _cell(50.0, closed=True), Q1: _cell(200.0, closed=True), Q2: _cell(9.0)},
                         "OLD": {Q1: _cell(3.0, closed=True)}}
    builder["breaks"] = {"SPY": [_brk(P0, 1.0), _brk(Q1, 40.0)], "OLD": [_brk(Q1, 2.0)]}
    store.sync()
    _not_retaken()
    builder["totals"] = {"SPY": {P0: _cell(5.0, closed=True), Q1: _cell(100.0, closed=True), Q2: _cell(9.0)}}
    builder["breaks"] = {"SPY": [_brk(P0, 7.0), _brk(Q1, 20.0), _brk(Q1, 4.0, cik="2")]}
    totals, breaks, _ = store.sync()
    assert totals == store.stored_totals() and breaks == store.stored_breaks()
    assert {p: c["shares"] for p, c in totals["SPY"].items()} == {P0: 50.0, Q1: 100.0, Q2: 9.0}
    assert totals["OLD"][Q1]["shares"] == 3.0 and breaks["OLD"] == [_brk(Q1, 2.0)]
    assert breaks["SPY"] == [_brk(P0, 1.0), _brk(Q1, 20.0), _brk(Q1, 4.0, cik="2")]

    builder["stamp"] = "build-2"
    builder["totals"]["SPY"][Q1] = _cell(999.0, closed=True)
    store.sync()
    assert store.stored_totals()["SPY"][Q1]["shares"] == 100.0


@pytest.mark.parametrize("before", ["#2850", "#3149"])
def test_a_file_that_was_taken_again_before_is_taken_once_more_2997(builder, before):
    builder["totals"] = {"SPY": {Q1: _cell(200.0, closed=True), Q2: _cell(9.0)}}
    store.sync()
    rawstore.atomic(lambda tx: tx.write_rows(store.META, [{"key": store.RETAKE_KEY, "value": f'"{before}"',
                                                           "updated_at": 1.0}]), db=store.DB)
    builder["totals"] = {"SPY": {Q1: _cell(100.0, closed=True), Q2: _cell(9.0)}}
    store.sync()
    assert store.stored_totals()["SPY"][Q1]["shares"] == 100.0


def test_a_retake_waits_for_the_build_that_has_the_fix_2997(builder):
    """The code is deployed before the build is made: a draw in between must not use up the one retake, in a new file
    too. The open quarter does not wait, and the page is not drawn again at every load."""
    ticker, quarter, _ = store.RETAKE_WAITS

    def build(stamp, shares, dollars, open_shares):
        builder.update(stamp=stamp, totals={ticker: {
            quarter: {**_cell(shares, closed=True), "value": dollars}, Q3: _cell(open_shares, closed=False)}})
        store.sync()
        assert store.is_current()
        return [store.stored_totals()[ticker][q]["shares"] for q in (quarter, Q3)]
    assert build("build-1", 10.0, 2e6, 5.0) == [10.0, 5.0] and store.stored_stamp(key=store.RETAKE_KEY) is None
    assert build("build-2", 11.0, 2e6, 6.0) == [10.0, 6.0] and store.stored_stamp(key=store.RETAKE_KEY) is None
    assert build("build-3", 700.0, 1321e6, 7.0) == [700.0, 7.0]
    assert store.stored_stamp(key=store.RETAKE_KEY) == store.RETAKE


def test_a_retake_with_no_build_to_read_changes_nothing_2860(builder):
    builder["totals"] = {"SPY": {Q1: _cell(200.0, closed=True)}}
    store.sync()
    _not_retaken()
    builder["totals"] = {}
    assert store.sync()[2] is False
    assert store.stored_totals()["SPY"][Q1]["shares"] == 200.0 and store.stored_stamp(key=store.RETAKE_KEY) is None


def test_a_retake_from_a_build_without_breaks_leaves_the_file_as_it_was_2860(builder):
    builder["totals"] = {"SPY": {Q1: _cell(200.0, closed=True)}}
    builder["breaks"] = {"SPY": [_brk(Q1, 40.0)]}
    store.sync()
    _not_retaken()
    builder["totals"] = {"SPY": {Q1: _cell(100.0, closed=True)}}
    builder["breaks"] = {}
    with pytest.raises(RuntimeError, match="no breaks"):
        store.sync()
    assert store.stored_totals()["SPY"][Q1]["shares"] == 200.0 and store.stored_breaks() == {"SPY": [_brk(Q1, 40.0)]}
    assert store.stored_stamp(key=store.RETAKE_KEY) is None


def test_a_retake_takes_a_break_the_build_has_twice_once_2860(builder):
    builder["totals"] = {"SPY": {Q1: _cell(200.0, closed=True)}}
    store.sync()
    _not_retaken()
    builder["breaks"] = {"SPY": [_brk(Q1, 20.0), _brk(Q1, 20.0)]}
    store.sync()
    assert store.stored_breaks() == {"SPY": [_brk(Q1, 20.0)]} and store.stored_stamp(key=store.RETAKE_KEY) == store.RETAKE


def test_a_retake_that_loses_breaks_is_rolled_back_2860(builder, monkeypatch):
    """DuckDB 1.1 dropped a key that was deleted and inserted again in one transaction, without an error."""
    builder["totals"] = {"SPY": {Q1: _cell(200.0, closed=True)}}
    builder["breaks"] = {"SPY": [_brk(Q1, 40.0)]}
    store.sync()
    _not_retaken()
    builder["totals"] = {"SPY": {Q1: _cell(100.0, closed=True)}}
    monkeypatch.setattr(rawstore._Tx, "insert_new", lambda self, name, rows: 0)
    with pytest.raises(RuntimeError, match="0 of 1 breaks"):
        store.sync()
    assert store.stored_totals()["SPY"][Q1]["shares"] == 200.0 and store.stored_breaks() == {"SPY": [_brk(Q1, 40.0)]}


def test_a_retake_that_breaks_off_is_done_again_2860(builder, monkeypatch):
    builder["totals"] = {"SPY": {P1: _cell(20.0, closed=True), Q1: _cell(200.0, closed=True)}}
    builder["breaks"] = {"SPY": [_brk(P1, 4.0), _brk(Q1, 40.0)]}
    store.sync()
    _not_retaken()
    builder["totals"] = {"SPY": {P1: _cell(10.0, closed=True), Q1: _cell(100.0, closed=True)}}
    builder["breaks"] = {"SPY": [_brk(P1, 2.0), _brk(Q1, 20.0)]}
    read = ownership.sec13f_filer_breaks

    def fails(tickers, strict=False, periods=None, kind=None):
        if Q1 in periods:
            raise OSError("the store went away")
        return read(tickers, strict=strict, periods=periods, kind=kind)

    with monkeypatch.context() as m:
        m.setattr(ownership, "sec13f_filer_breaks", fails)
        with pytest.raises(OSError):
            store.sync()
    assert {p: c["shares"] for p, c in store.stored_totals()["SPY"].items()} == {P1: 10.0, Q1: 200.0}
    assert store.stored_breaks() == {"SPY": [_brk(P1, 2.0), _brk(Q1, 40.0)]}
    store.sync()
    assert store.stored_totals()["SPY"][Q1]["shares"] == 100.0
    assert store.stored_breaks() == {"SPY": [_brk(P1, 2.0), _brk(Q1, 20.0)]}


def test_a_closed_cell_the_build_moved_away_from_is_named_in_the_log_2860(builder, caplog):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}, "SPY": {Q1: _cell(200.0, closed=True)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(105.0, closed=True)}, "SPY": {Q1: _cell(100.0, closed=True)}}
    with caplog.at_level("WARNING", logger=store.__name__):
        store.sync()
    assert [r.getMessage() for r in caplog.records] == [
        f"13F board file: 1 closed cell(s) are over 10 % from the ownership build, e.g. SPY {Q1}"]


def test_the_sync_that_adds_a_cell_leaves_the_stored_cells_alone(builder):
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    before = _stored_at("AAA", Q1)
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0, closed=True)}, "BBB": {Q1: _cell(7.0, closed=True)}}
    store.sync()
    assert len(before) == 1 and _stored_at("AAA", Q1) == before
    assert len(_stored_at("BBB", Q1)) == 1


def test_two_writes_from_the_same_old_read_keep_the_first_value(builder):
    """Plan R1/S2: a Fetch and the background re-render can both read the file before either writes. The second
    write must not restate the cell the first one added to the closed quarter."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    for shares in (7.0, 70.0):
        store.write({"AAA": {Q1: _cell(100.0, closed=True)}, "BBB": {Q1: _cell(shares, closed=True)}}, {},
                    "build-2", keep={Q1})
    assert store.stored_totals()["BBB"][Q1]["shares"] == 7.0


def test_a_stale_file_shows_the_cell_a_closed_quarter_lacks(builder):
    """The board and the chart route agree while the file is stale: both show the builder's cell for a
    ``(ticker, period)`` the closed quarter lacks, and the file's for one it holds; neither writes."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0, closed=True)}, "BBB": {Q1: _cell(7.0, closed=True)}}
    totals = engine.load_totals()
    assert totals["AAA"][Q1]["shares"] == 100.0 and totals["BBB"][Q1]["shares"] == 7.0
    assert store.read_ticker("BBB")[Q1]["shares"] == 7.0
    assert store.stored_stamp() == "build-1"


def test_a_stored_break_without_its_cell_is_never_restated(builder):
    """Plan S1: a closed quarter takes a builder break only with its cell; a break the file already holds by its key
    ``(ticker, period, kind, cik)`` (here one with no cell) keeps its stored numbers."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    rawstore.write_rows(store.BREAKS, [{"ticker": "CCC", **_brk(Q1, 5.0), "stored_at": 1.0}])
    builder["stamp"] = "build-2"
    builder["totals"]["CCC"] = {Q1: _cell(8.0, closed=True)}
    builder["breaks"] = {"CCC": [_brk(Q1, 50.0), _brk(Q1, 6.0, cik="2", kind="started")]}
    want = [_brk(Q1, 6.0, cik="2", kind="started"), _brk(Q1, 5.0)]
    assert store.read_breaks(["CCC"])["CCC"] == want      # stale: read through, stored break first
    store.sync()
    assert store.stored_totals()["CCC"][Q1]["shares"] == 8.0
    assert store.stored_breaks()["CCC"] == want


def test_a_closed_quarter_takes_a_builder_break_only_with_its_cell(builder):
    """Plan S1 (Grok review of PR 2205, finding 2): a builder break enters a closed quarter only with the cell this
    sync adds for its ``(ticker, period)``; a break whose ticker has no builder cell there stays out, on the write and
    on the stale read alike."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"]["DDD"] = {Q1: _cell(8.0, closed=True)}
    builder["breaks"] = {"DDD": [_brk(Q1, 3.0)], "EEE": [_brk(Q1, 4.0)]}      # EEE has no cell in Q1
    assert store.read_breaks(["DDD", "EEE"]) == {"DDD": [_brk(Q1, 3.0)]}
    store.sync()
    assert store.stored_breaks() == {"DDD": [_brk(Q1, 3.0)]}


def test_a_second_write_adds_no_break_to_a_cell_the_first_one_inserted(builder):
    """Fable review of PR 2205, finding 4: two writes from the same old read both offer BBB's new Q1 cell; the first
    inserts it with its break, and the second, whose cell insert does nothing, adds none of its own breaks to it."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    for shares, cik in ((7.0, "1"), (70.0, "9")):
        store.write({"AAA": {Q1: _cell(100.0, closed=True)}, "BBB": {Q1: _cell(shares, closed=True)}},
                    {"BBB": [_brk(Q1, shares, cik=cik)]}, "build-2", keep={Q1})
    assert store.stored_breaks()["BBB"] == [_brk(Q1, 7.0)]


def test_a_sync_reads_only_the_breaks_it_can_take_2782(builder, monkeypatch):
    """The builder's 2.7 million breaks were all read and prepared for the write on every new build, though a closed
    quarter's are in the file already: only a new cell's, the open quarter's and the ``reportable`` marks are taken."""
    builder["totals"] = {"AAA": {P0: _cell(1.0, closed=True), Q1: _cell(100.0, closed=True), Q2: _cell(1.0)}}
    builder["breaks"] = {"AAA": [_brk(Q1, 5.0, cik=str(n)) for n in range(50)] + [_brk(Q2, 6.0)]}
    store.sync()
    builder["stamp"], builder["breaks_read"] = "build-2", 0
    builder["totals"]["BBB"] = {Q1: _cell(7.0, closed=True), Q2: _cell(8.0)}
    mark = _brk(Q1, 100.0, cik="", kind=store.REPORTABLE)
    builder["breaks"]["AAA"] += [mark]
    builder["breaks"]["BBB"] = [_brk(Q1, 3.0)]
    builder["totals"]["CCC"], builder["breaks"]["CCC"] = {P0: _cell(9.0, closed=True)}, [_brk(P0, 9.0)]    # never taken
    offered = []
    insert = rawstore._Tx.insert_new
    monkeypatch.setattr(rawstore._Tx, "insert_new",
                        lambda tx, name, rows: offered.append(len(rows)) or insert(tx, name, rows))
    totals, breaks, written = store.sync()
    assert written and builder["breaks_read"] == 3 and offered == [3]       # Q2's, BBB's and the mark
    assert len(breaks["AAA"]) == 52 and mark in breaks["AAA"] and breaks["BBB"] == [_brk(Q1, 3.0)]
    assert store.stored_breaks() == breaks and store.stored_totals() == totals


def test_without_a_build_the_sync_returns_what_the_page_reads_2694(builder):
    """The draw shows what ``sync`` returns: an open quarter of a build that is gone is not shown, as in the chart."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True), Q2: _cell(110.0, closed=False)}}
    store.sync()
    builder.update(totals={}, stamp=None)
    totals, breaks, written = store.sync()
    assert (list(totals["AAA"]), breaks, written) == ([Q1], {}, False)
    assert totals == store.read_totals()
    assert list(store.stored_totals()["AAA"]) == [Q1, Q2]         # the file itself is left as it is


def test_one_draw_reads_each_store_once_2694(builder, monkeypatch):
    """A draw read the totals four times and the closes behind the recorded splits three times. The prices of every
    quarter stay: v2's charts show them all."""
    from revenuechaser.app import runners
    from revenuechaser.module_sec_13f import enrich, report
    from revenuechaser.rcdata import read
    quarters = [q for q in engine.quarter_ends("2023-03-31") if q <= "2026-06-30"]
    assert len(quarters) > report.WINDOW_QUARTERS          # more than the board's columns
    builder["totals"] = {t: {q: _cell(100.0, closed=True) for q in quarters} for t in ("BBB", "AAA")}
    builder["breaks"] = {"AAA": [_brk(quarters[-1], 5.0)]}
    store.sync()                                           # the file of the day before: a missing one is not read
    builder["stamp"] = "build-2"
    reads = {"cells": 0, "checks": 0, "bars": [], "closes": []}
    query = rawstore.query

    def counted(sql, *a, **k):
        reads["cells"] += f"SELECT * FROM {store.CELLS}" in sql
        return query(sql, *a, **k)
    monkeypatch.setattr(rawstore, "query", counted)
    monkeypatch.setattr(read, "security_ids", lambda tickers: {t: f"sid:{t}" for t in tickers})
    monkeypatch.setattr(read, "_split_factors", lambda ids: {i: [] for i in ids})
    monkeypatch.setattr(read, "latest_market", lambda tickers: {
        t: {"market_cap": 9_000.0, "price": 9.0} for t in tickers})
    monkeypatch.setattr(read, "shares", lambda ids, measure=None: [])
    monkeypatch.setattr(read, "identity", lambda tickers: [
        {"ticker": t, "name": t, "security_type": "common"} for t in tickers])

    def misdated(periods):
        reads["checks"] += 1
        return {}
    monkeypatch.setattr(ownership, "misdated_splits", misdated)

    def bars(ids, start=None, end=None, basis="nominal"):
        reads["bars"].append(end.isoformat())
        return [{"security_id": i, "session_date": end, "split_factor": 2.0} for i in ids]
    monkeypatch.setattr(read, "bars", bars)
    monkeypatch.setattr(ownership, "split_factors_13f", _SPLITS)
    monkeypatch.setattr(enrich, "quarter_end_closes", lambda tickers, qs: reads["closes"].append(qs) or {})
    monkeypatch.setattr(enrich, "_short_interest", lambda tickers: {
        t: {"current_short": 10.0, "settlement_date": date(2026, 6, 15)} for t in tickers})
    monkeypatch.setattr(enrich, "_etf_13f", lambda tickers: {})
    monkeypatch.setattr(enrich, "_insider_buys", lambda tickers, closes: {})
    drawn = []
    monkeypatch.setattr(report, "export_sec13f_dashboard", lambda *a, **k: drawn.append(a))
    split_reads = []                                      # #3036: the draw reads the splits the two tabs then find kept
    monkeypatch.setattr(ownership, "splits_between", lambda *a: split_reads.append(a) or {})
    fund_dates = date(2026, 4, 30), date(2026, 7, 31)
    monkeypatch.setattr(read, "etf_nport_date_pairs", lambda: [fund_dates], raising=False)

    for draw in (1, 2):                                   # the one that takes the build, then one of a current file
        reads.update(cells=0, checks=0, bars=[], closes=[])
        runners.run_sec_13f_latest(None, provider_health={"ok": True})
        assert (reads["cells"], reads["checks"]) == (1, 1), draw
        assert reads["bars"] == quarters and reads["closes"] == [quarters]
    assert split_reads == [((), *quarters[-2:]), ((), "2026-04-30", "2026-07-31")] * 2
    first, second = drawn
    assert first == second and list(first[0]) == list(second[0]) == ["AAA", "BBB"]
    inputs = first[2]["AAA"]
    assert inputs["breaks"] == builder["breaks"]["AAA"] and list(inputs["split_factor"]) == quarters
    assert inputs["short_pct"] == pytest.approx(1.0) and "breaks" not in first[2]["BBB"]
    assert store.is_stale() is False

    # #2787: a draw that breaks off after the file took the build leaves the older page, and the next load draws again.
    def broken(*_a, **_k):
        raise RuntimeError("out of memory")
    monkeypatch.setattr(report, "export_sec13f_dashboard", broken)
    builder["stamp"] = "build-3"
    with pytest.raises(RuntimeError, match="out of memory"):
        runners.run_sec_13f_latest(None, provider_health={"ok": True})
    assert store.stored_stamp() == "build-3" and store.is_stale() is True


def test_a_closed_quarter_takes_the_reportable_mark_and_keeps_its_counts(builder):
    """#2664: a quarter closed before the build knew the rule gets the mark beside the cell it holds (on the stale read
    too), never without one, and its stored counts stay."""
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    store.sync()
    mark = {**_brk(Q1, 100.0, cik="", kind="reportable"), "filer_name": None}
    builder["stamp"] = "build-2"
    builder["totals"] = {"AAA": {Q1: _cell(999.0, closed=True)}}
    builder["breaks"] = {"AAA": [mark], "EEE": [mark]}
    assert store.read_breaks(["AAA", "EEE"]) == {"AAA": [mark]}
    store.sync()
    assert store.stored_breaks() == {"AAA": [mark]} and store.stored_totals()["AAA"][Q1]["shares"] == 100.0


def test_a_mark_the_builder_no_longer_makes_leaves_a_closed_quarter(builder):
    """#2664: a rule or list change after the quarter closed must reach the board, in the file and on the stale read. A
    filer's break stays as stored, and so does a mark whose cell the builder does not hold."""
    mark = {**_brk(Q1, 100.0, cik="", kind="reportable"), "filer_name": None}
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}, "BBB": {Q1: _cell(100.0, closed=True)}}
    builder["breaks"] = {"AAA": [mark, _brk(Q1, 5.0)], "BBB": [mark]}
    store.sync()
    assert mark in store.stored_breaks()["AAA"]
    builder["stamp"], builder["breaks"] = "build-2", {}
    builder["totals"] = {"AAA": {Q1: _cell(100.0, closed=True)}}
    want = {"AAA": [_brk(Q1, 5.0)], "BBB": [mark]}
    assert store.read_breaks(["AAA", "BBB"]) == want
    store.sync()
    assert store.stored_breaks() == want


def _held(shares, value, holders, closed=True):
    return {**_cell(shares, closed=closed), "value": value, "holders": holders}


def test_a_company_that_changed_its_ticker_stands_once_2998(builder):
    """FULC became SLTE: the build gives SLTE the whole history, and the closed quarter keeps FULC's cell, the same
    78.6 m shares. GONE is delisted and has no successor. TINY and TWIN each have one holder with the same line."""
    fulc = {P1: _held(70.0, 700.0, 180), Q1: _held(78.6, 800.0, 200)}
    builder["totals"] = {"FULC": fulc, "GONE": {Q1: _held(5.0, 50.0, 30)}, "TINY": {Q1: _held(1.0, 1000.0, 1)}}
    builder["breaks"] = {"FULC": [_brk(Q1, 4.0)], "GONE": [_brk(Q1, 6.0)]}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"SLTE": {**fulc, Q2: _held(80.0, 900.0, 210, closed=False)}, "TWIN": {Q1: _held(1.0, 1000.0, 1)}}
    builder["breaks"] = {"SLTE": [_brk(Q1, 4.0)]}
    want = {"SLTE", "GONE", "TINY", "TWIN"}

    # Between a build and its ``sync`` the total, the chart and the breaks go by one list, the last ``sync``'s (#3198).
    assert set(engine.load_totals()) == want | {"FULC"}, "the stale file, read through"
    assert set(store.read_ticker("FULC")) == {P1, Q1} and set(store.read_breaks(["FULC"])) == {"FULC"}
    totals, breaks, written = store.sync()
    assert written and set(totals) == want and set(breaks) == {"SLTE", "GONE"}
    assert set(store.stored_totals()["FULC"]) == {P1, Q1}, "the stored copies stay"
    totals, breaks, written = store.sync()
    assert not written and set(totals) == want and set(breaks) == {"SLTE", "GONE"}
    assert set(engine.load_totals()) == want
    assert store.read_ticker("FULC") == {} and set(store.read_ticker("SLTE")) == {P1, Q1, Q2}
    assert set(store.read_breaks(["FULC", "SLTE", "GONE"])) == {"SLTE", "GONE"}

    # A later build restates SLTE's closed quarter; the file's own cell of it is still FULC's twin.
    builder["stamp"] = "build-3"
    builder["totals"]["SLTE"] = {**builder["totals"]["SLTE"], Q1: _held(99.0, 990.0, 201)}
    assert set(store.sync()[0]) == want


def test_a_renamed_company_keeps_no_part_of_its_history_2998():
    """The live file, 27 Dec 2026: ACHV became QUIT, and 16 of its 36 quarters were not equal to the last digit, so ACHV
    stayed with a history full of holes. Its old dollars are too high (#2860). A quarter the successor lacks, or has with
    other figures (PSQH-WT: 1 filer beside 26), is the only copy and stays."""
    old = {"2018-06-30": _held(1.0, 9.0, 14), "2018-09-30": _held(2.0, 20.0, 25), "2018-12-31": _held(3.03, 400.0, 26),
           "2019-03-31": _held(4.0, None, 1), "2019-06-30": _held(0.6, 6.0, 1), "2019-09-30": _held(5.0, 50.0, 30),
           "2026-09-30": _held(14.0, 140.0, 156)}             # doubled in the file, corrected in the build (ARKB, #2860)
    new = {"2018-09-30": _held(2.0, 20.0, 25), "2018-12-31": _held(3.0, 30.0, 25), "2019-03-31": _held(4.0, None, 1),
           "2019-06-30": _held(4.0, 40.0, 26), "2019-12-31": _held(6.0, 60.0, 31),
           "2026-09-30": _held(7.0, 70.0, 156)}
    gone = ["2018-09-30", "2018-12-31", "2019-03-31", "2026-09-30"]
    assert store.renamed_cells({"ACHV": old}, {"QUIT": new}) == {"ACHV": gone}
    # Alike is not enough without the proof, and a quarter the build still gives the old ticker is its own.
    del old["2018-09-30"]
    assert store.renamed_cells({"ACHV": old}, {"QUIT": new}) == {}
    old["2018-09-30"] = _held(2.0, 20.0, 25)
    assert store.renamed_cells({"ACHV": old}, {"QUIT": new, "ACHV": {"2018-12-31": _held(3.03, 30.0, 26)}}) == {
        "ACHV": ["2018-09-30", "2019-03-31", "2026-09-30"]}


def test_the_newer_ticker_keeps_its_history_when_the_build_gives_it_to_the_older_2998():
    """The live file, 28 Dec 2026: SGMO became SGMOQ, the build gives SGMOQ one quarter and SGMO the rest, and SGMOQ went
    from 55 quarters to 3."""
    both = {P1: _held(70.0, 700.0, 180), Q1: _held(78.6, 800.0, 200)}
    newest = {Q2: _held(80.0, 900.0, 210)}
    assert store.renamed_cells({"SGMOQ": {**both, **newest}, "SGMO": both}, {"SGMOQ": newest, "SGMO": both}) == {}
    assert store.renamed_cells({"SGMOQ": both, "SGMO": both}, {"SGMOQ": newest, "SGMO": both}) == {}, "only in the build"


def test_a_file_from_before_2998_finds_the_renamed_names_on_the_same_build(builder):
    """The code can be deployed on a day whose build the file already holds; the next Fetch must not wait for a new one."""
    cell = {Q1: _held(78.6, 800.0, 200)}
    builder["totals"] = {"FULC": cell}
    store.sync()
    builder["totals"] = {"SLTE": cell}
    rawstore.atomic(lambda tx: tx.execute(f"DELETE FROM {store.META} WHERE key = ?", [store.RENAMED_KEY]), db=store.DB)
    assert set(store.sync()[0]) == {"SLTE"}


def test_a_closed_quarter_only_the_file_has_shows_no_dollars_3149(builder, monkeypatch):
    """UTZ stood 48 times too high: a cell the build no longer has misses every repair of the build. Its shares and holders
    stay, the stored row too, and a quarter before the board's range is not touched. When the build has
    the quarter again with other dollars, the file still keeps its own, so they stay out.
    SGMOQ has no cell either, and its dollars are its shares at the close of the day, before a 1-for-10 reverse split."""
    monkeypatch.setattr(prices, "quarter_end_closes", lambda t, q: {"UTZ": {P1: 10.0}, "SGMOQ": {P1: 50.0}})
    monkeypatch.setattr(ownership, "split_factors_13f", lambda periods: {"SGMOQ": {P1: 10.0}})
    utz = {P0: _held(1.0, 10.0, 40), P1: _held(2.0, 960.0, 51)}
    builder["totals"] = {"UTZ": {**utz, Q1: _held(3.0, 30.0, 60)}, "SGMOQ": {P1: _held(20.0, 100.0, 9)}}
    store.sync()
    builder["stamp"] = "build-2"
    builder["totals"] = {"UTZ": {Q1: _held(3.0, 30.0, 60)}}

    def shown(totals):
        return {p: (c["shares"], c["value"], c["holders"]) for p, c in totals.items()}
    want = {P0: (1.0, 10.0, 40), P1: (2.0, None, 51), Q1: (3.0, 30.0, 60)}
    assert shown(store.sync()[0]["UTZ"]) == want
    totals, _, written = store.sync()
    assert not written and shown(totals["UTZ"]) == want and totals["SGMOQ"][P1]["value"] == 100.0
    assert shown(engine.load_totals()["UTZ"]) == want and shown(store.read_ticker("UTZ")) == want
    assert store.stored_totals()["UTZ"][P1]["value"] == 960.0
    builder["stamp"] = "build-2b"
    assert shown(engine.load_totals()["UTZ"]) == want == shown(store.read_ticker("UTZ")), "the stale file, read through"
    assert report.chart_series("UTZ", store.read_ticker("UTZ"))["value"] == [10.0, None, 30.0], "a gap, not a zero"

    builder["stamp"] = "build-3"
    builder["totals"] = {"UTZ": {**utz, P1: _held(2.0, 20.0, 51), Q1: _held(3.0, 30.0, 60)}}
    assert shown(store.sync()[0]["UTZ"]) == want
    builder["stamp"] = "build-4"
    assert shown(store.sync()[0]["UTZ"]) == want, "and in every later build"
    builder["stamp"], builder["totals"]["UTZ"][P1] = "build-5", _held(2.0, 950.0, 51)
    assert store.sync()[0]["UTZ"][P1]["value"] == 960.0, "the build has the same dollars: they were right"
    builder.update(totals={}, stamp=None)
    assert store.sync()[0]["UTZ"][P1]["value"] == 960.0, "no build to compare with says nothing about the dollars"


def test_a_file_from_before_3149_finds_its_own_cells_on_the_same_build(builder):
    builder["totals"] = {"UTZ": {Q1: _held(2.0, 960.0, 51)}}
    store.sync()
    builder["totals"] = {"AAA": {Q1: _held(1.0, 10.0, 9)}}
    rawstore.atomic(lambda tx: tx.execute(f"DELETE FROM {store.META} WHERE key = ?", [store.CARRIED_KEY]), db=store.DB)
    assert store.sync()[0]["UTZ"][Q1]["value"] is None


@pytest.mark.parametrize("empty", [(prices, "quarter_end_closes"), (ownership, "split_factors_13f")])
def test_prices_that_cannot_be_read_judge_no_dollars_3149(builder, monkeypatch, empty):
    """Both reads answer ``{}`` when the prices store is away. That is no verdict, and it is not kept as one."""
    builder["totals"] = {"UTZ": {Q1: _held(2.0, 960.0, 51)}}
    store.sync()
    builder["totals"], builder["stamp"] = {"AAA": {Q1: _held(1.0, 10.0, 9)}}, "build-2"
    rawstore.atomic(lambda tx: tx.execute(f"DELETE FROM {store.META} WHERE key = ?", [store.CARRIED_KEY]), db=store.DB)
    with monkeypatch.context() as m:
        m.setattr(*empty, lambda *a: {})
        assert store.sync()[0]["UTZ"][Q1]["value"] == 960.0
        assert store.stored_stamp(key=store.CARRIED_KEY) is None
    assert store.sync()[0]["UTZ"][Q1]["value"] is None, "the same build, looked at again"
    builder["stamp"] = "build-3"
    with monkeypatch.context() as m:
        m.setattr(*empty, lambda *a: {})
        assert store.sync()[0]["UTZ"][Q1]["value"] is None, "the last verdict stays"
