"""The 13F board's own file, ``boards/sec_13f.duckdb`` (#732, owner 12 Nov 2026).

"13F panosu sonuclarini kendi pano duckdb sine yazmali, taki update etmesi gerekene kadar da oradan okumalali":
the board writes what it shows to its own file and reads it until the ownership build or the day changes. "Çeyrek SEC
o 3 ayı kapsayan zip dosyasini yazdiginda tam sayılsin ve uzerinde daha degisiklik almayacak sekilde kapansin": a
quarter the file holds as closed keeps its rows whatever a later build says.
"""
from __future__ import annotations

import duckdb
import pytest

from revenuechaser.core import ownership, rawstore
from revenuechaser.module_sec_13f import engine, store

Q1, Q2, Q3 = "2026-03-31", "2026-06-30", "2026-09-30"
_BREAKS = ownership.sec13f_filer_breaks           # the real reader, before a fixture replaces it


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
    state = {"totals": {}, "breaks": {}, "stamp": "build-1", "reads": 0}

    def totals():
        state["reads"] += 1
        return state["totals"]
    monkeypatch.setattr(ownership, "sec13f_totals", totals)
    monkeypatch.setattr(ownership, "sec13f_filer_breaks",
                        lambda tickers, **_kw: {t: b for t, b in state["breaks"].items() if t in set(tickers)})
    monkeypatch.setattr(store, "source_stamp", lambda: state["stamp"])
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
    assert "BBB" in totals and Q1 not in totals["BBB"]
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
