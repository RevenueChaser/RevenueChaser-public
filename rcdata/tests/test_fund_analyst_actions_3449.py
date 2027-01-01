"""``yfinance/upgrades`` into ``analyst_action`` (#3449): a company's whole history once a week, a Parquet day holding only
what was new, a throttled run that parks no name, a refused name parked for a week. Yahoo is never asked; the values are
chosen for the tests."""
from __future__ import annotations

from datetime import date, datetime

import duckdb
import pytest

from revenuechaser.core.providers import yfinance as yfp
from revenuechaser.core.providers.result import ProviderResult
from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.build.fundamentals import tables, yf_upgrades as up

from . import fund_fixture as fx


def _row(at: str, firm: str, to: str = "Buy", before: str | None = "Hold", action: str = "up", target=None, prior=None):
    return {"graded_at": at, "firm": firm, "to_grade": to, "from_grade": before, "action": action,
            "target_action": "Raises" if target else None, "target": target, "prior_target": prior}


FIRST = _row("2019-09-23T11:05:00", "Alpha")
NIGHT = _row("2026-10-28T01:30:00", "Beta", target=520.0, prior=480.0)        # 27 October in New York


@pytest.fixture
def yahoo(monkeypatch):
    """``yahoo[ticker]`` is its rows, or an error text; any other ticker lists none. ``yahoo.asked`` keeps the order."""
    class Yahoo(dict):
        asked: list[str] = []

        def answer(self, ticker):
            self.asked.append(ticker)
            said = self.get(ticker, [])
            return (ProviderResult("failed", [], {"error": said, "attempts": 1}, ticker) if isinstance(said, str)
                    else ProviderResult("ok", said, None, ticker))
    fake = Yahoo({up.PROBE: [FIRST]})
    fake.asked = []
    monkeypatch.setattr(yfp, "get_upgrades_downgrades", fake.answer)
    fx.spine()
    return fake


def _kinds() -> set[tuple[str, str]]:
    return {(i["kind"], i["key"]) for i in ops.open_issues(up.NAME, limit=50)[1]}


def _parquet_rows(day: str) -> int:
    path = up.common.parquet_dir(up.NAME) / f"date={day}" / "part-0.parquet"
    with duckdb.connect() as con:
        return con.execute(f"SELECT count(*) FROM read_parquet('{path}')").fetchone()[0]


def test_an_action_is_served_with_its_targets_and_its_day_in_new_york(yahoo):
    yahoo["MSFT"] = [FIRST, NIGHT]
    check = fx.run(up.NAME, "2026-10-28")
    assert check["result"] == "changed" and check["rows"] == 2, check["note"]
    got = read.analyst_actions(["msft"])
    assert [(r["firm"], r["graded_at"], r["graded_on"], r["target"], r["prior_target"]) for r in got] == [
        ("Alpha", datetime(2019, 9, 23, 11, 5), date(2019, 9, 23), None, None),
        ("Beta", datetime(2026, 10, 28, 1, 30), date(2026, 10, 27), 520.0, 480.0)]
    assert [r["firm"] for r in read.analyst_actions(["MSFT"], start=date(2026, 10, 27), end=date(2026, 10, 27))] == ["Beta"]
    assert read.analyst_actions([]) == []
    assert "HEI-A" not in yahoo.asked and "HEI" in yahoo.asked                # one ticker a company


def test_a_company_is_asked_again_after_a_week_and_only_what_is_new_is_written(yahoo):
    yahoo["MSFT"] = [FIRST, NIGHT]
    fx.run(up.NAME, "2026-10-28")
    yahoo.asked.clear()
    fx.run(up.NAME, "2026-11-03")
    assert yahoo.asked == []
    yahoo["MSFT"] = [{**NIGHT, "target": 530.0}, _row("2026-11-02T12:00:00", "Gamma")]     # one restated, one new, one gone
    fx.run(up.NAME, "2026-11-04")
    assert sorted(yahoo.asked) == ["HEI", "MSFT", "ORCL", "TM"]
    assert _parquet_rows("2026-10-28") == 2 and _parquet_rows("2026-11-04") == 2
    assert fx.q("SELECT firm, target, source_as_of FROM analyst_action ORDER BY graded_at") == [
        ("Alpha", None, date(2026, 10, 28)), ("Beta", 530.0, date(2026, 11, 4)), ("Gamma", None, date(2026, 11, 4))]


def test_a_refused_name_between_answers_is_parked_for_a_week_and_closes_when_it_answers(yahoo):
    yahoo["MSFT"] = "an empty answer"
    check = fx.run(up.NAME, "2026-10-28")
    assert check["result"] != "failed" and "3 answered (3 without an action), 1 failed" in check["note"], check["note"]
    assert _kinds() == {("fetch_failed", "MSFT")}
    yahoo.asked.clear()
    fx.run(up.NAME, "2026-10-29")
    assert yahoo.asked == []
    yahoo["MSFT"] = [FIRST]
    fx.run(up.NAME, "2026-11-04")
    assert _kinds() == set() and fx.q("SELECT count(*) FROM analyst_action") == [(1,)]


def test_a_run_whose_names_and_the_probe_fail_stops_and_parks_nothing(yahoo, monkeypatch):
    monkeypatch.setattr(up, "FAIL_STREAK", 2)
    yahoo.update(dict.fromkeys(("MSFT", "ORCL", up.PROBE), "Expecting value: line 1"))
    check = fx.run(up.NAME, "2026-10-28")                 # HEI answers, then two failures in a row
    assert yahoo.asked == ["HEI", "MSFT", "ORCL", up.PROBE], yahoo.asked
    assert "1 not asked: 2 failures in a row, and NVDA failed too" in check["note"], check["note"]
    yahoo.update({"MSFT": [NIGHT], "ORCL": [FIRST], up.PROBE: [FIRST]})
    yahoo.asked.clear()
    fx.run(up.NAME, "2026-10-29")
    assert yahoo.asked == ["TM", "MSFT", "ORCL"]


def test_a_run_yahoo_refuses_from_the_first_name_on_fails_and_parks_nothing(yahoo):
    yahoo.update(dict.fromkeys(("HEI", "MSFT", "ORCL", "TM", up.PROBE), "an empty answer"))
    check = fx.run(up.NAME, "2026-10-28")
    assert check["result"] == "failed" and "every request failed (4, first HEI); NVDA failed too" in check["note"], check["note"]
    assert up.newest() == {}


def test_names_yahoo_never_answers_neither_fail_the_run_nor_hold_the_others_back(yahoo, monkeypatch):
    monkeypatch.setattr(up, "FAIL_STREAK", 2)
    yahoo.update({"HEI": "an empty answer", "MSFT": "an empty answer", "TM": "an empty answer", "ORCL": [FIRST]})
    check = fx.run(up.NAME, "2026-10-28")
    assert check["result"] == "changed" and yahoo.asked == ["HEI", "MSFT", up.PROBE, "ORCL", "TM", up.PROBE], yahoo.asked
    yahoo.asked.clear()
    assert fx.run(up.NAME, "2026-10-29")["result"] != "failed" and yahoo.asked == []


def test_the_first_too_many_requests_ends_the_run_and_the_name_is_asked_last_the_next_day(yahoo):
    yahoo["MSFT"] = "Too Many Requests. Rate limited. Try after a while."
    check = fx.run(up.NAME, "2026-10-28")
    assert yahoo.asked == ["HEI", "MSFT"], yahoo.asked                       # not even the probe after it
    assert "2 not asked: Yahoo refused MSFT as one request too many" in check["note"], check["note"]
    yahoo.asked.clear()
    fx.run(up.NAME, "2026-10-29")
    assert yahoo.asked == ["ORCL", "TM", "MSFT"]


def test_a_name_yahoo_always_refuses_does_not_keep_one_refused_once_from_its_answer(yahoo):
    yahoo["HEI"] = yahoo["MSFT"] = "Too Many Requests. Rate limited. Try after a while."
    fx.run(up.NAME, "2026-10-28")                                              # HEI ends it
    fx.run(up.NAME, "2026-10-29")                                              # MSFT ends it
    yahoo["MSFT"] = [FIRST]
    for day in ("2026-10-30", "2026-10-31"):
        fx.run(up.NAME, day)
    assert set(up.newest()) == {"MSFT", "ORCL", "TM"}


def test_a_run_refused_at_its_first_name_fails_after_one_request(yahoo):
    yahoo["HEI"] = "an empty answer, which is how yfinance gives an HTTP error: HTTP Error 429: Too Many Requests"
    check = fx.run(up.NAME, "2026-10-28")
    assert check["result"] == "failed" and yahoo.asked == ["HEI"] and up.newest() == {}


def test_a_run_asks_its_share_of_the_companies_and_the_next_one_goes_on(yahoo, monkeypatch):
    monkeypatch.setattr(up, "RUN_COMPANIES", 3)
    check = fx.run(up.NAME, "2026-10-28")
    assert "1 not asked: 3 companies are a run's share" in check["note"], check["note"]
    fx.run(up.NAME, "2026-10-29")
    assert yahoo.asked == ["HEI", "MSFT", "ORCL", "TM"]


def test_a_value_that_goes_back_to_an_earlier_one_is_served(yahoo):
    for day, target in (("2026-10-28", 520.0), ("2026-11-04", 530.0), ("2026-11-11", 520.0), ("2026-11-18", 520.0)):
        yahoo["MSFT"] = [{**NIGHT, "target": target}]
        fx.run(up.NAME, day)
    assert fx.q("SELECT target, source_as_of FROM analyst_action") == [(520.0, date(2026, 11, 11))]
    assert _parquet_rows("2026-11-18") == 0


def test_an_action_sent_twice_with_two_targets_is_one_row_and_is_not_new_every_week(yahoo):
    yahoo["MSFT"] = [{**NIGHT, "target": 530.0}, NIGHT]
    for day in ("2026-10-28", "2026-11-04", "2026-11-11"):
        fx.run(up.NAME, day)
        assert fx.q("SELECT target, source_as_of FROM analyst_action") == [(520.0, date(2026, 10, 28))]
    assert [_parquet_rows(d) for d in ("2026-10-28", "2026-11-04", "2026-11-11")] == [1, 0, 0]


def test_a_run_stops_at_its_budget_and_the_next_one_goes_on(yahoo):
    now = [0.0]

    def clock():
        now[0] += up.RUN_BUDGET_S / 3
        return now[0]
    fx.run(up.NAME, "2026-10-28", clock=clock)
    first = list(yahoo.asked)
    assert 0 < len(first) < 4
    yahoo.asked.clear()
    fx.run(up.NAME, "2026-10-29")
    assert sorted(first + yahoo.asked) == ["HEI", "MSFT", "ORCL", "TM"]


def test_a_new_sec_number_keeps_the_ticker_of_the_old_one_and_a_reused_ticker_does_not(monkeypatch):
    monkeypatch.setattr(tables.common, "predecessor_ciks", lambda: {"2": ["1"]})
    con = duckdb.connect()
    tables.create(con, "fundamental_company")
    con.execute("INSERT INTO fundamental_company (ticker, cik) VALUES ('NEW', '2')")
    cols = ", ".join(f'"{c}" {t}' for c, t in up.SCHEMA)
    con.execute(f"CREATE TABLE {up.STAGING} ({cols})")
    for cik, at, firm in (("1", "2020-01-02", "Alpha"), ("1", "2021-01-02", "Beta"), ("2", "2021-01-02", "Beta"),
                          ("9", "2015-01-02", "Alpha")):
        con.execute(f"INSERT INTO {up.STAGING} (cik, ticker, graded_at, firm, source_as_of, fetched_at) "
                    "VALUES (?, 'NEW', ?, ?, DATE '2026-10-28', 1.0)", [cik, at, firm])
    assert tables._analyst_actions(con) == 3
    assert con.execute("SELECT cik, ticker, firm FROM analyst_action ORDER BY graded_at").fetchall() == [
        ("9", None, "Alpha"), ("1", "NEW", "Alpha"), ("2", "NEW", "Beta")]
