"""A board's daily record (#3019): the first complete Fetch of a session writes every scored name, and nothing changes it."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import board_record, ledger, rawstore
from revenuechaser.core.tests.d01_seed import seed_d01
from revenuechaser.core import calendar as cal
from revenuechaser.rcdata.tests import fund_store

DAY = date(2026, 10, 2)
EVENING = datetime(2026, 10, 2, 21, 0, tzinfo=timezone.utc)      # 17:00 New York
BUILDS = {"prices": "p1", "fundamentals": "f1"}


@pytest.fixture
def day(rawstore_tmp_db, monkeypatch):
    """The session's bars are stored, the stores stand on ``BUILDS`` and the app started on commit ``c1``."""
    for ticker in ("SPY", "AAA", "BBB"):
        seed_d01(ticker, [DAY], cal.session_close(DAY).timestamp() + 45 * 60)
    fund_store.put_companies([("AAA", "0000000001")])
    monkeypatch.setattr(board_record, "builds", lambda: dict(BUILDS))
    monkeypatch.setattr(board_record, "commit", lambda: "c1")
    ledger.take_notes()


def _row(ticker, price=20.0, **kw):
    return {"ticker": ticker, "multiplier": 0, "price": price, "m_pass": 0, **kw}


def _write(rows, now=EVENING, failed=0, run_id="run-1", **payload):
    return board_record.write("swing_record", "Swing daily record", rows, {"data_as_of": DAY.isoformat(), **payload},
                              failed=failed, rule_version="v9+abc", read_from=BUILDS, run_id=run_id, now=now)


def _stored():
    return rawstore.query("SELECT * FROM swing_record ORDER BY ticker", db="swing_potential")


def test_every_scored_name_is_recorded_with_what_it_came_from(day):
    out = _write([_row("AAA", multiplier=2), _row("BBB")])           # BBB passed nothing and is kept too
    assert (out.frozen, out.forecast_date) == (2, DAY), out.message
    a, b = _stored()
    assert (a["session_date"], a["ticker"], a["multiplier"], a["price"]) == (DAY, "AAA", 2, 20.0)
    assert (a["security_id"], a["cik"], b["security_id"], b["cik"]) == ("sym:AAA", "0000000001", "sym:BBB", None)
    assert (a["rule_version"], a["code_commit"], a["run_id"]) == ("v9+abc", "c1", "run-1")
    assert rawstore.query("SELECT builds->>'prices' AS p FROM swing_record LIMIT 1", db="swing_potential") == [{"p": "p1"}]
    assert ledger.take_notes() == ["Froze 2 Swing daily record rows for 2026-10-02."]


def test_a_later_fetch_of_the_session_changes_nothing_and_adds_no_name(day):
    _write([_row("AAA")])
    again = _write([_row("AAA", price=99.0), _row("BBB")], run_id="run-2")
    assert again.frozen == 0 and "stands already" in again.message
    assert [(r["ticker"], r["price"], r["run_id"]) for r in _stored()] == [("AAA", 20.0, "run-1")]


@pytest.mark.parametrize("change, said", [
    ({"rows": []}, "no candidates"),
    ({"is_fixture": True}, "fixture"),
    ({"data_quality": {"spy_stale": True}}, "SPY's bars were stale"),
    ({"data_as_of": "2026-10-01"}, "up to 2026-10-01, not 2026-10-02"),
    ({"data_as_of": None}, "up to no session"),
    ({"failed": 1}, "1 of 3 names could not be scored"),
    ({"data_quality": {"stale_ohlc": 1}}, "1 of 2 names were scored on an older session's bar"),
    ({"rows": [{"ticker": "AAA", "flags": ["price_bar_older"]}, {"ticker": "BBB"}]}, "1 of 2 names were scored on an older"),
    ({"summary": {"spy_missing": True}}, "no SPY bar of 2026-10-02"),
    ({"summary": {"spy_behind": "2026-10-01"}}, "no SPY bar of 2026-10-02"),
])
def test_a_scan_that_is_not_the_whole_session_waits_for_a_later_one(day, change, said):
    rows = change.pop("rows") if "rows" in change else [_row("AAA"), _row("BBB")]
    out = _write(rows, **change)
    assert out.frozen == 0 and said in out.message
    assert _stored() == []
    assert _write([_row("AAA")]).frozen == 1


def test_a_store_that_changed_during_the_scan_is_named_and_new_prices_refuse_the_day(day, monkeypatch):
    monkeypatch.setattr(board_record, "builds", lambda: {**BUILDS, "prices": "p2"})
    assert "prices store went live" in _write([_row("AAA")]).message
    monkeypatch.setattr(board_record, "builds", lambda: {**BUILDS, "fundamentals": "f2"})
    assert _write([_row("AAA")]).frozen == 1
    assert rawstore.query("SELECT builds->>'fundamentals' AS f FROM swing_record", db="swing_potential") == [{"f": "f1 > f2"}]


def test_a_few_halted_names_do_not_stop_the_day_of_asymmetric_growth(day):
    from revenuechaser.core import ticker_store
    rows = ticker_store.rows_from_cards([{"ticker": f"T{i}" if i else "AAA", "flags": ["price_bar_older"] * (i < 3)}
                                         for i in range(100)])
    out = board_record.write("ag_record", "AG", rows, {"data_as_of": "2026-10-02"}, failed=0, rule_version="v1",
                             read_from=BUILDS, run_id="r", now=EVENING)
    assert out.frozen == 100, out.message


def test_a_day_whose_companies_or_prices_build_cannot_be_read_is_not_written(day, monkeypatch):
    from revenuechaser.rcdata import read
    with monkeypatch.context() as m:
        m.setattr(read, "fundamental_companies", lambda tickers: [])
        assert "no CIK could be read" in _write([_row("AAA")]).message
    with monkeypatch.context() as m:
        m.setattr(board_record, "builds", lambda: {**BUILDS, "prices": None})
        assert "prices store could not be read" in _write([_row("AAA")]).message
    assert _stored() == [] and _write([_row("AAA")]).frozen == 1


def test_a_commit_git_did_not_give_is_asked_again(monkeypatch):
    board_record._head.cache_clear()
    monkeypatch.setattr(board_record.config, "BASE_DIR", "/no/such/checkout")
    assert board_record.commit() == ""
    monkeypatch.setattr(board_record, "_head", lambda: "c2")
    assert board_record.commit() == "c2"


@pytest.mark.parametrize("record, scores", [("swing_record", "swing_scores"), ("fundamentals_record", "fundamentals_scores"),
                                            ("ag_record", "ticker_scores")])
def test_a_record_has_every_column_of_its_score_table_in_the_same_file(record, scores):
    kept, of = rawstore.MANIFEST[record], rawstore.MANIFEST[scores]
    assert kept["db"] == of["db"] and kept["history"] is True
    assert set(rawstore._columns_of(of)) < set(rawstore._columns_of(kept))
    assert len(set(rawstore._columns_of(kept))) == len(rawstore._columns_of(kept))


def test_asymmetric_growth_cards_and_fundamentals_rows_fit_their_records(day):
    from revenuechaser.core import ticker_store
    from revenuechaser.module_fundamentals import scores
    card = {"ticker": "AAA", "total_points": 9, "tech_breakthrough": True, "themes": ["AI"], "period_ends": {"rev": ["2025"]}}
    result = {"ticker": "AAA", "period": "2025", "metrics": {"ro40": 41.0}, "price": 20.0}
    for table, rows in (("ag_record", ticker_store.rows_from_cards([card])), ("fundamentals_record", scores.score_rows([result]))):
        out = board_record.write(table, table, rows, {"data_as_of": "2026-10-02"}, failed=0, rule_version="v1", read_from=BUILDS,
                                 run_id="r", now=EVENING)
        assert out.frozen == 1, out.message
    kept = rawstore.query("SELECT total_points, tech_breakthrough, themes FROM ag_record", db="asymmetric_growth")
    assert kept == [{"total_points": 9, "tech_breakthrough": 1, "themes": '["AI"]'}]
    assert rawstore.query("SELECT ro40 FROM fundamentals_record", db="fundamentals") == [{"ro40": 41.0}]
