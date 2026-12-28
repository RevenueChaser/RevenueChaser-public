"""The Welcome board's incremental build into ``boards/welcome.duckdb`` (welcome plan §4, DECISIONS S16).

Three parts, each upserted from what changed since the **rows it already holds**, nothing deleted: the market
snapshot (SPX, VIX, MOVE, US 10-year), the earnings of today and the next trading day, and the last run of every
builder file. There is no incremental mark (#643) and its ``welcome_meta`` table is retired (#2395).
"""
from __future__ import annotations

import contextlib
import json
import time
from datetime import date, datetime, timedelta

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_welcome import build as wb
from revenuechaser.rcdata.tests import market_fixture

NY = wb.NY
NOW = datetime(2026, 11, 10, 8, 0, tzinfo=NY).timestamp()          # Tue 10 Nov, before the open
DAYS = [date(2026, 10, 12) + timedelta(days=i) for i in range(29)]
SESSIONS = [d for d in DAYS if d.weekday() < 5 and d <= date(2026, 11, 9)]


def _series(series_id, sessions, values, source="test", fetched_at=1.0):
    """One series in the builder's ``market_series`` (#643 PR 5)."""
    rows = market_fixture.rows(series_id, list(sessions), list(values), source=source)
    for r in rows:
        r["fetched_at"] = fetched_at
    market_fixture.write_series(rows)


def _prices(sessions, base=6000.0):
    _series("SPX", sessions, [base + i for i in range(len(sessions))])


def _vol(symbol, sessions, base):
    _series(symbol, sessions, [base + i for i in range(len(sessions))])
    # Two sources for the same sessions: the newest fetch wins, as it did on the old table.
    _series(symbol, sessions, [base + i + 0.5 for i in range(len(sessions))], source="uw", fetched_at=2.0)


def _ten_year(sessions):
    _series("DGS10", sessions, [4.0 + i / 100 for i in range(len(sessions))])


def _snap():
    return {r["series"]: r for r in rawstore.query("SELECT * FROM welcome_snapshot", db="welcome")}


def test_the_snapshot_keeps_the_last_close_its_change_and_a_20_day_line():
    _prices(SESSIONS)
    _vol("VIX", SESSIONS, 15.0)
    _ten_year(SESSIONS)
    out = wb.build(now=NOW)
    snap = _snap()
    spx = snap["SPX"]
    assert spx["session_date"] == SESSIONS[-1] and spx["close"] == 6000.0 + len(SESSIONS) - 1
    assert spx["change"] == 1.0 and len(json.loads(spx["spark"])) == wb.SPARK_DAYS
    assert snap["VIX"]["close"] == 15.0 + len(SESSIONS) - 1 + 0.5               # the newer source
    assert snap["US10Y"]["close"] == 4.0 + (len(SESSIONS) - 1) / 100
    assert "MOVE" not in snap and out["snapshot"] == 3


def test_a_second_build_with_no_new_session_writes_no_snapshot_row():
    _prices(SESSIONS[:-1])
    wb.build(now=NOW)
    assert wb.build(now=NOW + 60)["snapshot"] == 0
    _prices(SESSIONS)
    assert wb.build(now=NOW + 120)["snapshot"] == 1
    rows = rawstore.query("SELECT session_date FROM welcome_snapshot WHERE series = 'SPX' ORDER BY 1", db="welcome")
    assert [r["session_date"] for r in rows] == SESSIONS[-2:]                    # both days kept, none deleted


def _earnings():
    return {r["ticker"]: r for r in rawstore.query("SELECT * FROM welcome_earnings", db="welcome")}


TUE, WED = date(2026, 11, 10), date(2026, 11, 11)


def _run(run_id, job, status, finished, registry=None, error=None):
    return {"run_id": run_id, "job_id": run_id, "module": job, "lane": "fast", "trigger": "manual",
            "source": "dashboard", "pid": 1, "registry_name": registry, "params": "{}", "queued_at": NOW - 5,
            "started_at": NOW - 4, "finished_at": finished, "status": status, "error": error, "message": None,
            "counts": None}


def test_a_corrected_close_for_the_stored_session_is_written():
    _ten_year(SESSIONS)
    wb.build(now=NOW)
    _series("DGS10", [SESSIONS[-1]], [4.5], source="fred_revised", fetched_at=5.0)
    assert wb.build(now=NOW + 60)["snapshot"] == 1
    assert _snap()["US10Y"]["close"] == 4.5


def test_a_series_the_builder_does_not_hold_writes_no_row_and_stops_no_other():
    """A missing market file is no rows, not a failure: the three series that are there still build (#643 PR 5)."""
    _prices(SESSIONS)                                           # SPX only; VIX, MOVE and DGS10 have no rows
    assert wb.build(now=NOW)["snapshot"] == 1
    assert set(_snap()) == {"SPX"}


# ── #643 PR 5b: the earnings card reads the options screener ───────────────────────────────────────────────────

SCREENER_SESSION = date(2026, 11, 9)          # Monday's sweep; NOW is Tuesday 10 Nov before the open


def _screener(rows):
    from revenuechaser.rcdata.tests import screener_fixture
    screener_fixture.write(rows)


def _screener_row(ticker, day, **over):
    from revenuechaser.rcdata.tests import screener_fixture
    session = over.pop("session_date", SCREENER_SESSION)
    return screener_fixture.row(ticker, session_date=session, report_date=day, **over)


def _fresh():
    return {r["job"]: r for r in rawstore.query("SELECT * FROM welcome_freshness", db="welcome")}


def test_the_earnings_card_is_written_from_the_screeners_newest_session():
    _screener([_screener_row("AAA", TUE), _screener_row("BBB", WED, report_session="afterhours"),
               _screener_row("CCC", date(2026, 11, 20))])          # outside the two days
    out = wb.build(now=NOW)
    rows = _earnings()
    assert out["earnings"] == 2 and set(rows) == {"AAA", "BBB"}
    assert rows["AAA"]["earnings_date"] == TUE and rows["AAA"]["report_session"] == "premarket"
    assert rows["BBB"]["earnings_date"] == WED and rows["BBB"]["report_session"] == "afterhours"
    assert rows["AAA"]["expected_move_perc"] == 0.05 and rows["AAA"]["full_name"] == "AAA Inc"
    assert rows["AAA"]["source_session"] == SCREENER_SESSION and rows["AAA"]["retired_at"] is None


def test_the_implied_move_stands_in_where_the_calendar_has_no_expected_move():
    _screener([_screener_row("AAA", TUE, expected_move_perc=None, implied_move_perc=0.031)])
    wb.build(now=NOW)
    assert _earnings()["AAA"]["expected_move_perc"] == 0.031


def test_a_name_the_screener_row_does_not_name_takes_the_spines_name():
    from revenuechaser.rcdata.tests import universe_store
    universe_store.put([{"ticker": "AAA", "name": "Alpha Industries"}])
    _screener([_screener_row("AAA", TUE, full_name=None)])
    wb.build(now=NOW)
    assert _earnings()["AAA"]["full_name"] == "Alpha Industries"


def test_a_name_the_newest_session_no_longer_lists_is_retired_not_deleted():
    _screener([_screener_row("AAA", TUE), _screener_row("BBB", TUE)])
    wb.build(now=NOW)
    _screener([_screener_row("AAA", TUE, session_date=date(2026, 11, 10))])     # a newer sweep, without BBB
    wb.build(now=NOW + 60)
    rows = _earnings()
    assert rows["AAA"]["retired_at"] is None
    assert rows["BBB"]["retired_at"] == NOW + 60, "the row stays, marked retired"


def test_without_a_built_screener_session_the_card_keeps_what_it_has():
    """A missing options file is no rows the way an empty old table was: nothing is written, nothing retired."""
    _screener([_screener_row("AAA", TUE)])
    wb.build(now=NOW)
    from revenuechaser.rcdata import serving
    serving.live_path("options").unlink()
    assert wb.build(now=NOW + 60)["earnings"] == 0
    assert _earnings()["AAA"]["retired_at"] is None


# ── #643 PR 6: the freshness card is one row per builder file ──────────────────────────────────────────────────

@contextlib.contextmanager
def _clock_at(moment):
    """Move the clock the ops ledger stamps with.

    Both ops backends stamp ``time.time()`` and neither takes a time, so a run cannot be written at a chosen
    moment. Writing the row back with SQL is not an option either: CI routes ops to Redis (``RC_REDIS_URL``),
    where ``ops.sqlite`` holds no ``job_runs2`` at all.
    """
    real = time.time
    time.time = lambda: float(moment)
    try:
        yield
    finally:
        time.time = real


def _build_run(run_id, dataset, status, finished, error=None, note=None):
    """One finished builder run in the ops ledger, at the time the test wants it."""
    from revenuechaser.rcdata import ops
    with _clock_at(finished - 60.0):
        ops.start_run(run_id, dataset, "queue")
    with _clock_at(finished):
        ops.finish_run(run_id, status, error, {"note": note} if note else None)


def test_the_freshness_rows_are_the_builder_files_not_the_dashboard_jobs():
    _build_run("r1", "sec/company_tickers_exchange", "ok", NOW - 3600)
    _build_run("r2", "uw/option_screener", "failed", NOW - 1800, error="HTTP 503")
    out = wb.build(now=NOW)
    rows = _fresh()
    assert out["freshness"] == 2 and set(rows) == {"spine", "options"}
    assert rows["spine"]["last_status"] == "ok" and rows["spine"]["last_ok_at"] == NOW - 3600
    assert rows["options"]["last_status"] == "error" and rows["options"]["last_error"] == "HTTP 503"
    assert rows["options"]["last_failed_at"] == NOW - 1800 and rows["options"]["last_ok_at"] is None


def test_a_later_good_run_of_the_same_file_clears_its_error_and_keeps_the_failure_time():
    _build_run("r1", "uw/option_screener", "failed", NOW - 3600, error="HTTP 503")
    _build_run("r2", "uw/option_screener", "ok", NOW - 60)
    wb.build(now=NOW)
    row = _fresh()["options"]
    assert row["last_status"] == "ok" and row["last_error"] is None
    assert row["last_ok_at"] == NOW - 60 and row["last_failed_at"] == NOW - 3600


def test_a_skipped_run_is_a_file_that_built_nothing_due_not_an_error():
    _build_run("r1", "sec/company_tickers_exchange", "skipped", NOW - 120)
    wb.build(now=NOW)
    assert _fresh()["spine"]["last_status"] == "ok"


def test_a_run_that_built_nothing_moves_neither_the_time_nor_the_state():
    """#3073: a run that only collected, was paused or found its source down left the file as the last build made it."""
    note = "skipped: build skipped (--no-duckdb); 3 raw files staged"
    _build_run("r1", "sec/company_tickers_exchange", "ok", NOW - 7200)
    _build_run("r2", "sec/company_tickers_exchange", "skipped", NOW - 60, note=note)
    _build_run("r3", "uw/option_screener", "failed", NOW - 7200, error="fetch failed: HTTP 503")
    _build_run("r4", "uw/option_screener", "skipped", NOW - 60, note=note)
    wb.build(now=NOW)
    rows = _fresh()
    assert rows["spine"]["last_finished_at"] == rows["spine"]["last_ok_at"] == NOW - 7200
    options = rows["options"]                       # the same dataset's next fetch worked: no error, and no build either
    assert (options["last_status"], options["last_error"], options["last_ok_at"]) == ("ok", None, None)
    assert options["last_finished_at"] == options["last_failed_at"] == NOW - 7200


@pytest.mark.parametrize("error, dataset, note", [
    ("fetch failed: HTTP 503", "uw/option_screener", "skipped: the provider is paused"),
    ("fetch failed: HTTP 503", "uw/far_contracts", "skipped: build skipped (--no-duckdb)"),
    ("build failed: OutOfMemoryException", "uw/option_screener", "skipped: build skipped (--no-duckdb)"),
    ("swap failed: SwapRefused", "uw/option_screener", "skipped: build skipped (--no-duckdb)"),
    ("lost: pid 4711 is gone", "uw/option_screener", "skipped: build skipped (--no-duckdb)")])
def test_an_error_stands_until_its_own_dataset_works_again(error, dataset, note):
    _build_run("r1", "uw/option_screener", "failed", NOW - 7200, error=error)
    _build_run("r2", dataset, "skipped", NOW - 60, note=note)
    wb.build(now=NOW)
    row = _fresh()["options"]
    assert (row["last_status"], row["last_error"]) == ("error", error)


def test_a_failed_build_shows_again_after_a_later_fetch_failed_and_worked():
    _build_run("r1", "uw/option_screener", "failed", NOW - 7200, error="build failed: OutOfMemoryException")
    _build_run("r2", "uw/option_screener", "failed", NOW - 7000, error="fetch failed: HTTP 503")
    _build_run("r3", "uw/option_screener", "skipped", NOW - 60, note="skipped: build skipped (--no-duckdb)")
    wb.build(now=NOW)
    row = _fresh()["options"]
    assert (row["last_status"], row["last_error"]) == ("error", "build failed: OutOfMemoryException")


def test_of_two_failed_fetches_the_one_that_did_not_recover_still_shows():
    _build_run("r1", "uw/option_screener", "failed", NOW - 7200, error="fetch failed: HTTP 503")
    _build_run("r2", "uw/far_contracts", "failed", NOW - 7000, error="fetch failed: HTTP 429")
    _build_run("r3", "uw/far_contracts", "skipped", NOW - 60, note="skipped: build skipped (--no-duckdb)")
    wb.build(now=NOW)
    row = _fresh()["options"]
    assert (row["last_status"], row["last_error"]) == ("error", "fetch failed: HTTP 503")


def test_every_serving_file_has_a_name_on_the_card():
    """A new builder file cannot reach the card unnamed: the labels cover ``serving.KINDS`` exactly."""
    from revenuechaser.rcdata import serving
    assert set(wb.FILE_LABELS) == set(serving.KINDS)


# ── #643: there is no incremental mark ────────────────────────────────────────────────────────────────────────

def test_the_mark_table_is_retired_and_the_build_leaves_none_behind():
    """#643: the parts compare their stored rows, so there is no mark; #2395 took its table off the manifest."""
    assert not hasattr(wb, "_meta") and not hasattr(wb, "_set_meta")
    assert "welcome_meta" in rawstore.RETIRED_TABLES and "welcome_meta" not in rawstore.MANIFEST
    _prices(SESSIONS)
    _screener([_screener_row("AAA", TUE)])
    wb.build(now=NOW)
    have = {r["table_name"] for r in rawstore.query("SELECT table_name FROM information_schema.tables", db="welcome")}
    assert wb.SNAPSHOT in have and "welcome_meta" not in have


# ── #1820: market breadth ─────────────────────────────────────────────────────────────────────────────────────────

def _breadth_frame():
    """Three names over 260 sessions: AAA rises every day, BBB falls every day, CCC has only its last 30 bars."""
    import pandas as pd
    days = pd.bdate_range("2025-11-03", periods=260)
    rows = [("AAA", d, 100.0 + i) for i, d in enumerate(days)]
    rows += [("BBB", d, 400.0 - i) for i, d in enumerate(days)]
    rows += [("CCC", d, 50.0 + ((i + 1) % 2)) for i, d in enumerate(days[-30:])]
    return pd.DataFrame(rows, columns=["ticker", "session_date", "close"]), days


def test_breadth_counts_each_session_over_the_universe(monkeypatch):
    from revenuechaser.core import universe as universe_mod
    from revenuechaser.rcdata import read
    frame, days = _breadth_frame()
    monkeypatch.setattr(universe_mod, "classification_universe", lambda **kw: ["AAA", "BBB", "CCC", "DDD"])
    asked = []

    def bars(tickers, start=None, end=None, basis="split"):
        asked.append((list(tickers), basis))
        return frame[frame["ticker"].isin(tickers)]
    monkeypatch.setattr(read, "ticker_bars", bars)
    out = wb.build(now=NOW)
    assert out["breadth"] == wb.SPARK_DAYS
    assert asked and all(basis == "split" for _, basis in asked)
    rows = {r["session_date"]: r for r in rawstore.query(f"SELECT * FROM {wb.BREADTH}", db="welcome")}
    assert len(rows) == wb.SPARK_DAYS
    last = rows[days[-1].date()]
    # DDD has no bar: in the universe, not among the names. CCC (30 bars) can be neither above its 50-session
    # average nor near its 252-session high, and is not counted in either denominator.
    assert (last["universe"], last["names"]) == (4, 3)
    assert (last["advancers"], last["decliners"]) == (1, 2)        # AAA up; BBB down; CCC 51 -> 50 on the last day
    assert (last["above_50d"], last["above_50d_of"]) == (1, 2)
    assert (last["near_high"], last["near_high_of"]) == (1, 2)


def test_breadth_that_cannot_be_read_writes_nothing_and_keeps_the_other_parts(monkeypatch):
    from revenuechaser.rcdata import read

    def broken(*a, **kw):
        raise RuntimeError("no prices file")
    monkeypatch.setattr(read, "ticker_bars", broken)
    from revenuechaser.core import universe as universe_mod
    monkeypatch.setattr(universe_mod, "classification_universe", lambda **kw: ["AAA"])
    _prices(SESSIONS)
    out = wb.build(now=NOW)
    assert out["breadth"] == 0 and out["snapshot"] >= 1
    assert rawstore.count(wb.BREADTH) == 0


def test_the_widget_series_are_kept_like_the_tiles_under_their_own_id():
    """#1820: a par-curve tenor the market store holds gets a snapshot row of its own; the v1 tiles are unchanged."""
    _series("UST_PAR_10Y", SESSIONS, [4.0 + i / 100 for i in range(len(SESSIONS))])
    _prices(SESSIONS)
    wb.build(now=NOW)
    snap = _snap()
    assert snap["UST_PAR_10Y"]["session_date"] == SESSIONS[-1]
    assert len(json.loads(snap["UST_PAR_10Y"]["spark"])) == wb.SPARK_DAYS
    assert "SPX" in snap


# ── #1860: with the screener not fresh (UW off), the card reads the served calendar, Finnhub first ──────────────

def test_a_stale_screener_hands_the_card_to_the_served_calendar(monkeypatch):
    from types import SimpleNamespace

    from revenuechaser.core import earnings_dates
    fh, av = earnings_dates.FINNHUB_CALENDAR_SOURCE, earnings_dates.AV_CALENDAR_SOURCE
    stale = date(2026, 12, 4)
    monkeypatch.setattr(wb, "_screener", lambda day: ([_screener_row("OLD", TUE, session_date=stale)], stale, False))
    events = [{"ticker": "AAA", "report_date": TUE, "report_time": "pre-market", "source": fh,
               "source_as_of": date(2026, 11, 9)},
              {"ticker": "AAA", "report_date": WED, "report_time": "post-market", "source": av,
               "source_as_of": date(2026, 11, 8)},
              {"ticker": "BBB", "report_date": WED, "report_time": "post-market", "source": av,
               "source_as_of": date(2026, 11, 8)},
              {"ticker": "GONE", "report_date": WED, "report_time": "post-market", "source": av,
               "source_as_of": date(2026, 11, 1)},
              {"ticker": "LATE", "report_date": date(2026, 11, 24), "report_time": "post-market", "source": av,
               "source_as_of": date(2026, 11, 8)}]
    real_ask = wb.needs.ask

    def ask(need, **params):
        if need == "fundamentals.earnings_event":
            return SimpleNamespace(rows=[e for e in events if params["start"] <= e["report_date"] <= params["end"]])
        return real_ask(need, **params)
    monkeypatch.setattr(wb.needs, "ask", ask)

    wb.build(now=NOW)

    rows = _earnings()
    assert set(rows) == {"AAA", "BBB"}, "the stale screener's names are not shown"
    assert (rows["AAA"]["earnings_date"], rows["AAA"]["report_session"]) == (TUE, "premarket"), "Finnhub's day wins"
    assert (rows["BBB"]["earnings_date"], rows["BBB"]["report_session"]) == (WED, "afterhours")
    assert rows["AAA"]["source_session"] == date(2026, 11, 9) and rows["AAA"]["expected_move_perc"] is None
    events[:3] = [{**events[2], "report_date": TUE}]       # only the row of a later day shows that this snapshot covered GONE's (#2830)
    assert [r["ticker"] for r in wb._calendar(TUE, (TUE, WED))[0]] == ["BBB"]


def test_a_name_back_after_a_session_without_a_bar_is_counted_against_its_previous_bar():
    """#2142: the previous bar is the name's own, not the union calendar's previous session."""
    import pandas as pd
    d1, d2, d3 = pd.bdate_range("2026-11-04", periods=3)
    frame = pd.DataFrame([("AAA", d1, 10.0), ("AAA", d3, 11.0), ("BBB", d1, 5.0), ("BBB", d2, 5.0), ("BBB", d3, 4.0)],
                         columns=["ticker", "session_date", "close"])
    gap, last = wb.breadth_counts(frame, 2)[-2:]
    assert (gap["names"], gap["advancers"], gap["decliners"]) == (1, 0, 0)
    assert (last["names"], last["advancers"], last["decliners"]) == (2, 1, 1)


def test_an_expected_move_outside_zero_to_one_is_stored_as_no_move():
    """#2157: the screener holds fractions above 1 (PARA 107.03); the card stores no move rather than ±10703 %."""
    _screener([_screener_row("AAA", TUE, expected_move_perc=107.03, implied_move_perc=0.04),
               _screener_row("BBB", TUE)])
    wb.build(now=NOW)
    rows = _earnings()
    assert rows["AAA"]["expected_move_perc"] is None and rows["BBB"]["expected_move_perc"] == 0.05


def test_a_stale_screener_with_no_fresh_calendar_writes_and_retires_nothing(monkeypatch):
    """#2394 (#2262 F1/F2): stale screener rows never stand in for the calendar; the card keeps what it has."""
    monkeypatch.setattr(wb, "_screener", lambda day: ([_screener_row("AAA", TUE)], SCREENER_SESSION, True))
    wb.build(now=NOW)
    stale = date(2026, 11, 2)
    monkeypatch.setattr(wb, "_screener", lambda day: ([_screener_row("OLD", TUE, session_date=stale)], stale, False))
    monkeypatch.setattr(wb, "_calendar", lambda day, days: ([], None))
    assert wb.build(now=NOW + 60)["earnings"] == 0
    rows = _earnings()
    assert set(rows) == {"AAA"} and rows["AAA"]["retired_at"] is None


def test_a_weekly_series_still_gets_a_full_line():
    """#2393 (#2262 F3): 20 weekly observations need more than the 60 days that held 20 daily sessions."""
    weeks = [date(2026, 11, 4) - timedelta(weeks=i) for i in range(24, -1, -1)]
    _series("WALCL", weeks, [7000.0 + i for i in range(len(weeks))])
    wb.build(now=NOW)
    walcl = _snap()["WALCL"]
    assert walcl["session_date"] == weeks[-1] and len(json.loads(walcl["spark"])) == wb.SPARK_DAYS


def test_a_non_session_row_is_not_a_point_of_the_line(monkeypatch):
    """#2268 UXV1A-F10: a Sunday row carrying Friday's close is not one of the plotted closes."""
    from types import SimpleNamespace
    rows = [{"series_id": "SP500", "obs_date": date(2026, 12, 4), "close": 7297.07},
            {"series_id": "SP500", "obs_date": date(2026, 12, 6), "close": 7297.07},
            {"series_id": "SP500", "obs_date": date(2026, 12, 7), "close": 7310.0}]
    monkeypatch.setattr(wb.needs, "ask", lambda need, **params: SimpleNamespace(rows=rows))
    got = wb._observations("market.series", "SP500", date(2026, 12, 7))
    assert [str(r["session_date"]) for r in got] == ["2026-12-07", "2026-12-04"]
