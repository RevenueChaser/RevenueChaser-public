"""The move over the report per frozen Earnings Radar card (#1250, plan 2026-12-04_0914 step 3). Offline; temp store.

The fixture: cards frozen on Friday 2026-10-02 for a report on Wednesday 2026-10-07. The D01 close of the n-th
session from 2026-10-02 is 100 + n: 10-02 100, 10-05 101, 10-06 102, 10-07 103, 10-08 104, 10-09 105, 10-12 106,
10-13 107, 10-14 108, 10-15 109, 10-16 110.
- After the close (AMC): the last close before the report is 10-07's (103); the first after it 10-08's (104), the
  fifth 10-14's (108).
- Before the open (BMO): the last close before is 10-06's (102); the first after 10-07's (103), the fifth 10-13's (107).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar as cal
from revenuechaser.core import ledger, rawstore
from revenuechaser.core.tests.d01_seed import write_d01
from revenuechaser.module_earnings_radar import report_move

D = date(2026, 10, 2)                     # the freeze session (a Friday)
REPORT = date(2026, 10, 7)                # a Wednesday
NOW = datetime(2026, 10, 16, 23, 0, tzinfo=timezone.utc)      # 19:00 New York: 2026-10-16 is complete


def _sessions(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if cal.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def _bars(ticker, *, last=date(2026, 10, 16), skip=()):
    return [{"ticker": ticker, "session_date": d, "open": 100.0 + i, "high": 100.5 + i, "low": 99.5 + i,
             "close": 100.0 + i, "adj_close": None, "volume": 1000.0, "split_ratio": None, "adj_source": None,
             "source": "yfinance", "fetched_at": 0.0, "run_id": "seed", "run_at": 0.0}
            for i, d in enumerate(_sessions(D, last)) if d not in skip]


def _freeze(*subjects):
    ledger.write_picks(report_move.SOURCE, "Earnings Radar",
                       [{"subject": s, "rank": i + 1} for i, s in enumerate(subjects)],
                       model_version="v1+abcd", forecast_date=D, run_id="freeze1")


def _record(subject, earnings_time, earnings_date=REPORT):
    rawstore.write_rows("earnings_rule_record", [
        {"forecast_date": D, "subject": subject, "component": c, "earnings_date": earnings_date,
         "earnings_time": earnings_time} for c in ("rule2_guidance", "direction")])


def _row(subject):
    got = rawstore.query("SELECT * FROM earnings_report_move WHERE subject = ?", [subject], db="forecast")
    assert len(got) == 1, got
    return got[0]


@pytest.fixture
def no_screener(monkeypatch):
    calls = []
    monkeypatch.setattr(report_move.market_read, "option_screener", lambda day=None, **kw: calls.append(day) or [])
    return calls


def test_after_the_close_the_move_runs_from_the_report_days_close(rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA"))
    _freeze("AAA")
    _record("AAA", "postmarket")
    report_move.run(now=NOW, run_id="n1")
    r = _row("AAA")
    assert (r["earnings_date"], r["earnings_time"], r["date_source"]) == (REPORT, "postmarket", "rule_record")
    assert (r["anchor_session"], r["anchor_close"]) == (date(2026, 10, 7), 103.0)
    assert (r["session_1"], r["close_1"]) == (date(2026, 10, 8), 104.0)
    assert (r["session_5"], r["close_5"]) == (date(2026, 10, 14), 108.0)
    assert r["move_1"] == pytest.approx(104 / 103 - 1) and r["move_5"] == pytest.approx(108 / 103 - 1)
    assert r["status"] == "closed" and r["model_version"] == report_move.MODEL_VERSION


def test_before_the_open_the_move_runs_from_the_session_before_the_report(rawstore_tmp_db, no_screener):
    write_d01(_bars("BBB"))
    _freeze("BBB")
    _record("BBB", "premarket")
    report_move.run(now=NOW)
    r = _row("BBB")
    assert (r["anchor_session"], r["session_1"], r["session_5"]) == \
           (date(2026, 10, 6), date(2026, 10, 7), date(2026, 10, 13))
    assert r["move_1"] == pytest.approx(103 / 102 - 1) and r["move_5"] == pytest.approx(107 / 102 - 1)
    assert r["status"] == "closed"


def test_a_card_that_does_not_say_when_it_reports_gets_no_move(rawstore_tmp_db, no_screener):
    write_d01(_bars("CCC"))
    _freeze("CCC")
    _record("CCC", "unknown")
    report_move.run(now=NOW)
    r = _row("CCC")
    assert r["status"] == "no_report_time"
    assert (r["anchor_session"], r["move_1"], r["move_5"]) == (None, None, None)


def test_a_card_frozen_before_the_record_takes_its_freeze_sessions_calendar_row(rawstore_tmp_db, monkeypatch):
    """No ``earnings_rule_record`` table at all (the 43 cards frozen before 5 Dec 2026): the card is not dropped."""
    write_d01(_bars("DDD"))
    _freeze("DDD")
    asked = []

    def screener(day=None, **kw):
        asked.append(day)
        return [{"ticker": "DDD", "report_date": D, "report_session": "afterhours"},       # already heard: not it
                {"ticker": "DDD", "report_date": REPORT, "report_session": "premarket", "report_time": "unknown"}]

    monkeypatch.setattr(report_move.market_read, "option_screener", screener)
    report_move.run(now=NOW)
    r = _row("DDD")
    assert asked == [D]
    assert (r["earnings_date"], r["earnings_time"], r["date_source"]) == (REPORT, "premarket", "screener")
    assert (r["anchor_session"], r["status"]) == (date(2026, 10, 6), "closed")


def test_a_report_day_the_calendar_cannot_place_is_an_error_row_and_the_other_cards_still_get_theirs(
        rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA") + _bars("ZZZ"))
    _freeze("AAA", "ZZZ")
    _record("AAA", "AMC")
    _record("ZZZ", "AMC", earnings_date=date(2031, 1, 8))      # past the holiday table: the calendar raises
    res = report_move.run(now=NOW)
    assert res["status"] == {"closed": 1, "error": 1}
    assert _row("ZZZ")["status"] == "error" and _row("ZZZ")["move_1"] is None
    assert _row("AAA")["status"] == "closed"


def test_no_record_and_no_calendar_row_is_no_report_date(rawstore_tmp_db, no_screener):
    write_d01(_bars("EEE"))
    _freeze("EEE")
    report_move.run(now=NOW)
    assert _row("EEE")["status"] == "no_report_date" and no_screener == [D]


def test_before_the_fifth_close_the_row_is_open_with_its_first_move(rawstore_tmp_db, no_screener):
    write_d01(_bars("FFF", last=date(2026, 10, 9)))
    _freeze("FFF")
    _record("FFF", "AMC")
    report_move.run(now=datetime(2026, 10, 9, 23, 0, tzinfo=timezone.utc))
    r = _row("FFF")
    assert r["status"] == "open" and r["move_1"] == pytest.approx(104 / 103 - 1) and r["move_5"] is None


def test_a_missing_close_after_the_fifth_session_is_no_bars_never_a_neighbours_close(rawstore_tmp_db, no_screener):
    write_d01(_bars("GGG", skip={date(2026, 10, 8)}))
    _freeze("GGG")
    _record("GGG", "AMC")
    report_move.run(now=NOW)
    r = _row("GGG")
    assert r["status"] == "no_bars" and r["close_1"] is None and r["move_1"] is None
    assert r["move_5"] == pytest.approx(108 / 103 - 1)


def test_a_closed_row_is_final_for_the_nightly_and_full_recomputes_it(rawstore_tmp_db, no_screener):
    write_d01(_bars("HHH"))
    _freeze("HHH")
    _record("HHH", "AMC")
    report_move.run(now=NOW, run_id="first")
    assert report_move.run(now=NOW, run_id="second")["cards"] == 0
    assert _row("HHH")["run_id"] == "first"
    assert report_move.run(now=NOW, run_id="third", full=True)["cards"] == 1
    assert _row("HHH")["run_id"] == "third"


def test_only_earnings_radar_cards_are_measured(rawstore_tmp_db, no_screener):
    write_d01(_bars("AAA"))
    ledger.write_picks("swing", "Swing", [{"subject": "AAA", "rank": 1}], model_version="v1+abcd",
                       forecast_date=D, run_id="freeze1")
    assert report_move.run(now=NOW)["cards"] == 0


@pytest.mark.parametrize("word, before", [("premarket", True), ("BMO", True), ("pre-market", True),
                                          ("postmarket", False), ("AMC", False), ("afterhours", False),
                                          ("post-market", False),
                                          ("unknown", None), ("", None), (None, None)])
def test_report_time_words(word, before):
    assert report_move.is_before_open(word) is before
