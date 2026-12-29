"""``DIVIDEND_REDATED_SQL`` (#2483): an Alpaca cash dividend dated twice is held back on the day the close does not
show it.

The rule reads ``_act_close`` and ``price_bar_daily`` only, so these tests build them on a bare connection instead of
driving the whole prices build. The cases are the live shapes of 19 Dec 2026: AVZO's 13.9 on 13 and 23 Nov (with its
1-for-2 reverse split on the 23rd) and FULC's 3.6082 on 10 and 15 Dec (1-for-30 split on the 15th)."""
from __future__ import annotations

from datetime import date

import duckdb

from revenuechaser.rcdata.build.prices import serving as prices_serving

ALPACA = "alpaca/corporate_actions"


def _world(actions: list[tuple], bars: list[tuple]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("CREATE TABLE _act_close (security_id TEXT, ex_date DATE, action TEXT, amount DOUBLE, source TEXT, "
                "action_id TEXT, close_before DOUBLE, close_day DATE)")
    con.execute("CREATE TABLE price_bar_daily (security_id TEXT, session_date DATE, close DOUBLE)")
    con.execute("CREATE TABLE _div_held (action_id TEXT)")            # the replaced dividends (#3236): none here
    con.executemany("INSERT INTO _act_close VALUES (?, ?, ?, ?, ?, ?, ?, ?)", actions)
    con.executemany("INSERT INTO price_bar_daily VALUES (?, ?, ?)", bars)
    return con


def _bars(sid: str, days_closes: list[tuple[str, float]]) -> list[tuple]:
    return [(sid, date.fromisoformat(d), c) for d, c in days_closes]


def _div(sid: str, ex: str, amount: float, close_before: float, close_day: str, action_id: str,
         source: str = ALPACA) -> tuple:
    return (sid, date.fromisoformat(ex), "cash_dividend", amount, source, action_id, close_before,
            date.fromisoformat(close_day))


def _redated(con: duckdb.DuckDBPyConnection) -> set[tuple[str, str]]:
    return set(con.execute(prices_serving.DIVIDEND_REDATED_SQL).fetchall())


def test_avzos_dividend_dated_twice_is_held_back_on_the_day_the_close_does_not_show():
    """AVZO: 13.9 on 13 Nov (15.65 -> 15.72, no fall) and 13.9 on 23 Nov (15.47 -> 4.19 in the old basis with the
    1-for-2 reverse split). Only the 13 Nov row is held back."""
    con = _world(
        [_div("039359:01", "2026-11-13", 13.9, 15.65, "2026-11-12", "29a77226"),
         _div("039359:01", "2026-11-23", 13.9, 15.47, "2026-11-20", "f95e4b00"),
         ("039359:01", date(2026, 11, 23), "split", None, ALPACA, "split-1", 15.47, date(2026, 11, 20))],
        _bars("039359:01", [("2026-11-12", 15.65), ("2026-11-13", 15.72), ("2026-11-20", 15.47),
                            ("2026-11-23", 4.19)]))
    assert _redated(con) == {(ALPACA, "29a77226")}


def test_two_rows_of_one_fetch_five_days_apart_are_one_dividend():
    """FULC: 3.6082 on 10 Dec (3.93 -> 3.88, no fall) and 3.6082 on 15 Dec (3.87 -> 10.40 with the 1-for-30 reverse
    split), both from one fetch. Only the 10 Dec row is held back."""
    con = _world(
        [_div("035376:01", "2026-12-10", 3.6082, 3.93, "2026-12-09", "fulc-10"),
         _div("035376:01", "2026-12-15", 3.6082, 3.87, "2026-12-14", "fulc-15"),
         ("035376:01", date(2026, 12, 15), "split", None, ALPACA, "fulc-split", 3.87, date(2026, 12, 14))],
        _bars("035376:01", [("2026-12-09", 3.93), ("2026-12-10", 3.88), ("2026-12-14", 3.87), ("2026-12-15", 10.40)]))
    assert _redated(con) == {(ALPACA, "fulc-10")}


def test_a_large_dividend_without_a_second_date_stays_applied():
    """The due-bill shape: a large dividend whose close shows no fall on the source's ex-date, with no second row of
    the same amount. Held back, it would put a false crash on the real ex-date."""
    con = _world([_div("DUE", "2026-11-13", 13.9, 15.65, "2026-11-12", "due-1")],
                 _bars("DUE", [("2026-11-12", 15.65), ("2026-11-13", 15.72)]))
    assert _redated(con) == set()


def test_two_large_dividends_the_close_shows_both_stay():
    """Two large dividends 10 days apart, each with its fall on its ex-date: both are real, nothing is held back."""
    con = _world([_div("TWO", "2026-06-10", 5.0, 10.0, "2026-06-09", "two-1"),
                  _div("TWO", "2026-06-20", 5.0, 10.0, "2026-06-19", "two-2")],
                 _bars("TWO", [("2026-06-09", 10.0), ("2026-06-10", 5.0),
                               ("2026-06-19", 10.0), ("2026-06-20", 5.0)]))
    assert _redated(con) == set()


def test_a_small_repeated_dividend_is_never_held_back():
    """A monthly payer: the same 0.10 on a 20.00 close 7 days apart, flat closes. Too small a share to demand a
    visible fall."""
    con = _world([_div("PAY", "2026-06-10", 0.10, 20.0, "2026-06-09", "pay-1"),
                  _div("PAY", "2026-06-17", 0.10, 20.0, "2026-06-16", "pay-2")],
                 _bars("PAY", [("2026-06-09", 20.0), ("2026-06-10", 20.0),
                               ("2026-06-16", 20.0), ("2026-06-17", 20.0)]))
    assert _redated(con) == set()


def test_the_same_amount_more_than_14_days_away_does_not_count():
    """AVZO's shape with the second row 15 days later: outside DIVIDEND_REDATED_DAYS, so neither is held back."""
    con = _world([_div("FAR", "2026-11-13", 13.9, 15.65, "2026-11-12", "far-1"),
                  _div("FAR", "2026-11-28", 13.9, 15.47, "2026-11-25", "far-2")],
                 _bars("FAR", [("2026-11-12", 15.65), ("2026-11-13", 15.72),
                               ("2026-11-25", 15.47), ("2026-11-28", 4.19)]))
    assert _redated(con) == set()


def test_a_compustat_row_is_left_alone():
    """CPIX's shape: wrds/prices, 1.5 on 23 Jul and 3 Aug 2026, no fall. Only Alpaca rows are held back."""
    con = _world([_div("CPIX", "2026-07-23", 1.5, 5.0, "2026-07-22", "cpix-1", source="wrds/prices"),
                  _div("CPIX", "2026-08-03", 1.5, 5.0, "2026-07-31", "cpix-2", source="wrds/prices")],
                 _bars("CPIX", [("2026-07-22", 5.0), ("2026-07-23", 5.0),
                                ("2026-07-31", 5.0), ("2026-08-03", 5.0)]))
    assert _redated(con) == set()


def test_two_flat_twins_both_stay_applied():
    """Review of PR #2540: when neither ex-date shows the fall, neither row is held back, so the distribution is never
    applied zero times."""
    con = _world([_div("FLAT", "2026-11-13", 13.9, 15.65, "2026-11-12", "flat-1"),
                  _div("FLAT", "2026-11-20", 13.9, 15.60, "2026-11-19", "flat-2")],
                 _bars("FLAT", [("2026-11-12", 15.65), ("2026-11-13", 15.72),
                                ("2026-11-19", 15.60), ("2026-11-20", 15.55)]))
    assert _redated(con) == set()


def test_hihos_noisy_phantom_is_held_back():
    """HIHO (second read of PR #2540): 0.43228 ex 27 Nov (1.39 -> 1.15, 55 % of the amount) and ex 1 Dec
    (1.17 -> 0.7525, 97 %). The 27 Nov row is the phantom."""
    con = _world([_div("064121:01", "2026-11-27", 0.43228, 1.39, "2026-11-26", "hiho-27"),
                  _div("064121:01", "2026-12-01", 0.43228, 1.17, "2026-11-30", "hiho-01")],
                 _bars("064121:01", [("2026-11-26", 1.39), ("2026-11-27", 1.15),
                                     ("2026-11-30", 1.17), ("2026-12-01", 0.7525)]))
    assert _redated(con) == {(ALPACA, "hiho-27")}


def test_a_twin_the_factors_refuse_leaves_the_flat_row_applied():
    """Second read of PR #2540: the twin's amount is not below its close, so the factors refuse it; holding the flat
    row back too would apply the distribution zero times."""
    con = _world([_div("BIG", "2026-11-13", 13.9, 15.65, "2026-11-12", "big-1"),
                  _div("BIG", "2026-11-23", 13.9, 13.0, "2026-11-20", "big-2")],
                 _bars("BIG", [("2026-11-12", 15.65), ("2026-11-13", 15.72),
                               ("2026-11-20", 13.0), ("2026-11-23", 0.5)]))
    assert _redated(con) == set()


def test_a_dividend_alpaca_withdrew_does_not_hold_back_the_one_it_lists():
    """#3236: Alpaca moved a large dividend to another day under a new id. The withdrawn row is no twin: with it held
    back already, holding the listed one too would apply the payment on no day."""
    con = _world(
        [_div("X:01", "2026-11-13", 13.9, 60.0, "2026-11-12", "old"),
         _div("X:01", "2026-11-23", 13.9, 46.0, "2026-11-20", "new")],
        _bars("X:01", [("2026-11-12", 60.0), ("2026-11-13", 46.0), ("2026-11-20", 46.0), ("2026-11-23", 46.0)]))
    assert _redated(con) == {(ALPACA, "new")}
    con.execute("INSERT INTO _div_held VALUES ('old')")
    assert _redated(con) == set()
