"""The record of the Value Chain links (#3019): all of them once, then a row for each one a Fetch changed."""
from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from revenuechaser.core import board_record, ledger, rawstore
from revenuechaser.module_value_chain import record
from revenuechaser.rcdata.tests import fund_store, prices_store


@pytest.fixture(autouse=True)
def stores(rawstore_tmp_db, monkeypatch):
    clock = iter(range(1, 100))
    prices_store.put_bars([{"ticker": t, "session_date": "2026-12-23", "close": 1.0} for t in ("AAA", "BBB")])
    fund_store.put_companies([("AAA", "0000000001"), ("BBB", "0000000002")])
    monkeypatch.setattr(board_record, "time", SimpleNamespace(time=lambda: float(next(clock))))     # one tick a record
    ledger.take_notes()


def _link(src, name, relation="customer", **kw):
    return {"src": src, "dst_name": name, "dst_ticker": "", "relation": relation, "snippet": "s", "filed": "2026-02-01",
            "share_pct": None, "source": "profile", "accession": "a", "counterparty": f"name:{name.upper()}", **kw}


def _sync(*links):
    """``chain_mentions`` as a sync leaves it, then the record of the Fetch."""
    rawstore.execute("DELETE FROM chain_mentions", db="value_chain")
    rawstore.write_rows("chain_mentions", list(links))
    return record.write(read_from={"fundamentals": "f1"}, run_id="r")


def _rows():
    return [(r["recorded_at"], r["src"], r["counterparty"], r["change"], r["share_pct"]) for r in rawstore.query(
        "SELECT * FROM value_chain_record ORDER BY recorded_at, src, counterparty", db="value_chain")]


def test_the_first_fetch_records_every_link_and_a_later_one_only_what_changed():
    x, y, z = _link("AAA", "X"), _link("AAA", "Y"), _link("BBB", "Z", relation="supplier")
    assert _sync(x, y, z) == 3
    first = [(1.0, "AAA", "name:X", "first", None), (1.0, "AAA", "name:Y", "first", None), (1.0, "BBB", "name:Z", "first", None)]
    assert _rows() == first
    assert _sync(x, y, z) == 0 and _rows() == first, "a Fetch that changed nothing writes nothing"
    assert _sync(x, {**y, "share_pct": 12.0}, _link("AAA", "W")) == 3
    assert _rows()[3:] == [(2.0, "AAA", "name:W", "added", None), (2.0, "AAA", "name:Y", "changed", 12.0),
                           (2.0, "BBB", "name:Z", "removed", None)]
    assert _sync(x, y, z, _link("AAA", "W")) == 2
    assert _rows()[6:] == [(3.0, "AAA", "name:Y", "changed", None), (3.0, "BBB", "name:Z", "added", None)]
    assert _sync(x, y, _link("AAA", "W")) == 1 and _sync(x, y, _link("AAA", "W")) == 0, "a removed link is written once"


@pytest.mark.parametrize("field, value", [("dst_name", "X Inc"), ("snippet", "t"), ("filed", "2026-03-01"), ("share_pct", 1.0),
                                          ("source", "xbrl"), ("accession", "b"), ("dst_ticker", "BBB")])
def test_every_figure_of_a_link_counts_as_a_change(field, value):
    link = {**_link("AAA", "X"), "security_id": "s", "cik": "1"}
    key = ("AAA", "name:X", "customer")
    (row,) = record.changes({key: {**link, field: value}}, {key: {**link, "change": "first"}})
    assert (row["change"], row[field]) == ("changed", value)


A, B = {"security_id": "a", "cik": "1"}, {"security_id": "b", "cik": "2"}


@pytest.fixture
def owner(monkeypatch):
    """Which company AAA stands for."""
    known = {"AAA": A}
    monkeypatch.setattr(board_record, "companies", lambda tickers: known)
    return known


def _companies(at):
    return [(r["counterparty"], r["change"], {k: r[k] for k in A}) for r in rawstore.query(
        "SELECT * FROM value_chain_record WHERE recorded_at = ? ORDER BY counterparty", [at], db="value_chain")]


@pytest.mark.parametrize("filing", [{"filed": "2026-12-01"}, {"accession": "b"}])
def test_a_link_belongs_to_the_company_whose_filing_states_it(owner, filing):
    """AAA passes to another company, which files later."""
    x, y = _link("AAA", "X", share_pct=5.0), _link("AAA", "Y")
    _sync(x, y)
    owner["AAA"] = B
    assert _sync(x, y) == 0, "the links still come from the first company's filing"
    assert _sync({**x, "share_pct": None}, y) == 1
    assert _companies(2) == [("name:X", "changed", A)]
    assert _sync(_link("AAA", "X", **filing)) == 2
    assert _companies(3) == [("name:X", "changed", B), ("name:Y", "removed", A)]


@pytest.mark.parametrize("one", [{"security_id": "a", "cik": None}, {"security_id": None, "cik": "1"}])
def test_a_row_never_holds_two_companies(owner, one):
    """The first company was recorded with one of its two ids; the ticker's next one must not give it the other."""
    owner["AAA"] = one
    _sync(_link("AAA", "X"))
    owner["AAA"] = B
    assert _sync(_link("AAA", "X")) == 0
    assert _sync(_link("AAA", "X", share_pct=1.0)) == 1 and _companies(2) == [("name:X", "changed", one)]


def test_a_link_recorded_without_a_company_takes_none_until_a_new_filing(owner):
    """AAA stood for a company no store knew; the ids that come later may be of the ticker's next one."""
    none = {"security_id": None, "cik": None}
    owner["AAA"] = none
    _sync(_link("AAA", "X"))
    owner["AAA"] = B
    assert _sync(_link("AAA", "X")) == 0
    assert _sync(_link("AAA", "X", share_pct=1.0)) == 1 and _companies(2) == [("name:X", "changed", none)]
    assert _sync(_link("AAA", "X", accession="b")) == 1 and _companies(3) == [("name:X", "changed", B)]


def test_a_removed_link_that_comes_back_from_the_same_filing_keeps_its_company(owner):
    x, y = _link("AAA", "X"), _link("AAA", "Y")
    _sync(x, y)
    _sync(y)
    owner["AAA"] = B
    _sync(x, y)
    assert _companies(3) == [("name:X", "added", A)]
    _sync(y)
    _sync({**x, "accession": "b"}, y)
    assert _companies(5) == [("name:X", "added", B)]


@pytest.mark.parametrize("clock", [1.0, 0.5])
def test_a_change_whose_clock_is_not_past_the_last_record_s_waits_for_the_next_fetch(monkeypatch, clock):
    x = _link("AAA", "X")
    _sync(x)
    ledger.take_notes()
    with monkeypatch.context() as m:
        m.setattr(board_record, "time", SimpleNamespace(time=lambda: clock))
        assert _sync({**x, "share_pct": 1.0}) == 0 and len(_rows()) == 1
    assert "the clock is behind" in ledger.take_notes()[0]
    assert _sync({**x, "share_pct": 1.0}) == 1


@pytest.mark.parametrize("missing", ["security_id", "cik"])
def test_a_missing_id_changes_nothing_and_a_new_one_is_recorded_once(monkeypatch, missing):
    known = {"AAA": {"security_id": "s", "cik": "0000000001", missing: None}}
    monkeypatch.setattr(board_record, "companies", lambda tickers: known)
    _sync(_link("AAA", "X"))
    known["AAA"] = {"security_id": "s", "cik": "0000000001"}
    assert _sync(_link("AAA", "X")) == 1 and _sync(_link("AAA", "X")) == 0
    known["AAA"][missing] = None
    assert _sync(_link("AAA", "X")) == 0
    assert _companies(2) == [("name:X", "changed", {"security_id": "s", "cik": "0000000001"})]


@pytest.mark.parametrize("snippet", ["a", "z"])
def test_of_two_stored_rows_of_one_link_the_board_s_is_recorded(snippet):
    """A row from before the key (#2371) beside the filing's tagged one, read before it or after it."""
    _sync(_link("AAA", "X", counterparty=None, snippet=snippet), _link("AAA", "X", source="xbrl", share_pct=12.0))
    ((_, _, key, _, share),) = _rows()
    assert (key, share) == ("name:X", 12.0)


def test_a_row_says_which_company_and_run_it_came_from():
    _sync(_link("AAA", "X"))
    (row,) = rawstore.query("SELECT *, builds->>'fundamentals' AS f FROM value_chain_record", db="value_chain")
    assert (row["security_id"], row["cik"], row["run_id"]) == ("sym:AAA", "0000000001", "r")
    assert row["f"].startswith("f1"), "the build the Fetch read from"
    assert ledger.take_notes() == ["Recorded 1 changed Value Chain links."]


def test_a_competitor_row_is_no_link_and_an_old_row_gets_its_key():
    _sync(_link("AAA", "X", relation="competitor"), _link("AAA", "Old Name", counterparty=None))
    ((_, src, key, change, _),) = _rows()
    assert (src, change) == ("AAA", "first") and key.startswith("name:")


def test_an_empty_link_table_removes_nothing():
    _sync(_link("AAA", "X"))
    assert _sync() == 0 and len(_rows()) == 1


def test_companies_that_cannot_be_read_leave_the_change_to_the_next_fetch(monkeypatch):
    from revenuechaser.rcdata import read
    with monkeypatch.context() as m:
        m.setattr(read, "security_ids", lambda tickers: {})
        assert _sync(_link("AAA", "X")) == 0 and _rows() == []
    assert "no security id could be read" in ledger.take_notes()[0]
    assert _sync(_link("AAA", "X")) == 1


@pytest.mark.parametrize("no_fetch, fetch, recorded", [(True, {}, 0), (False, {"fetched": 1}, 1), (False, {"corpus": "layer"}, 1)])
def test_a_fetch_records_after_the_board_is_written_and_a_refresh_does_not(monkeypatch, no_fetch, fetch, recorded):
    from revenuechaser.app import runners
    from revenuechaser.module_value_chain import engine, report
    order = []
    monkeypatch.setattr(engine, "run", lambda **k: {"fetch": fetch, "edges": [], "filings": []})
    monkeypatch.setattr(report, "render_value_chain_dashboard", lambda p: "<html></html>")
    monkeypatch.setattr(runners, "_write_to", lambda *a, **k: None)
    monkeypatch.setattr(runners, "_write_board", lambda *a, **k: order.append("board"))
    monkeypatch.setattr(record, "write", lambda **k: order.append("record"))
    with pytest.raises(runners.JobMessage) if fetch.get("corpus") else nullcontext():       # the live path ends in a message
        runners.run_value_chain(None, no_fetch=no_fetch)
    assert order == ["board"] + ["record"] * recorded
