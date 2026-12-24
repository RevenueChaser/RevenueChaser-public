"""Issue #2189: a Compustat carried-forward row (open and volume both NULL) is not a session bar.

The previous high, low and close are repeated on a row of a name that stopped trading. An ordinary no-trade day
(open NULL, volume 0) is still a session bar and must stay.
"""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import calendar, prices
from revenuechaser.rcdata import read

from . import prices_store


def _sessions(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if calendar.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = _sessions(date(2026, 9, 1), 5)


def _seed():
    prices_store.put_bars([
        {"ticker": "AAA", "session_date": DAYS[0], "open": 10.0, "high": 10.5, "low": 9.5,
         "close": 10.0, "volume": 100.0},
        {"ticker": "AAA", "session_date": DAYS[1], "open": 10.0, "high": 10.5, "low": 9.5,
         "close": 10.5, "volume": 100.0},
        {"ticker": "AAA", "session_date": DAYS[2], "open": 10.5, "high": 11.5, "low": 10.0,
         "close": 11.0, "volume": 100.0},
        # carried-forward row: previous high/low/close repeated, open and volume both NULL
        {"ticker": "AAA", "session_date": DAYS[3], "open": None, "high": 11.5, "low": 10.0,
         "close": 11.0, "volume": None},
        # no-trade day: open NULL, volume 0 -- still a session
        {"ticker": "AAA", "session_date": DAYS[4], "open": None, "high": 11.5, "low": 10.0,
         "close": 11.0, "volume": 0.0},
    ])


def test_by_ticker_reads_skip_the_carried_row_and_keep_the_no_trade_row():
    _seed()
    # a market cap the builder made from the carried row is not the newest cap
    con = prices_store._connect()
    try:
        for day in (DAYS[2], DAYS[3]):
            con.execute("INSERT INTO market_cap_daily (security_id, session_date, market_cap, issuer_market_cap) "
                        "VALUES ('sym:AAA', ?, 1100.0, 1100.0)", [day])
    finally:
        con.close()
    seen = [DAYS[0], DAYS[1], DAYS[2], DAYS[4]]
    assert [d.date() for d in read.ticker_bars(["AAA"])["session_date"]] == seen
    assert read.last_sessions(["AAA"]) == {"AAA": DAYS[4]}
    assert read.first_sessions(["AAA"]) == {"AAA": seen[0]}
    assert read.bar_sessions(["AAA"]) == seen
    facts = read.bar_facts(["AAA"], start=DAYS[0], flat_run=3)
    assert facts["first"] == {"AAA": DAYS[0].isoformat()}
    assert facts["last"] == {"AAA": DAYS[4].isoformat()}
    assert facts["sessions"] == [d.isoformat() for d in seen]
    assert str(read.latest_market(["AAA"])["AAA"]["cap_session"])[:10] == DAYS[2].isoformat()


def test_core_prices_daily_bars_has_no_row_on_the_carried_date():
    _seed()
    frame = prices.daily_bars(["AAA"])
    assert [d.date() for d in frame["session_date"]] == [DAYS[0], DAYS[1], DAYS[2], DAYS[4]]
    # a window read equals the full read sliced: its previous close, past-end key and C_prev skip the carried row
    prices_store.put_action("AAA", DAYS[4], "dividend", 0.5)
    full = prices.daily_bars(["AAA"], basis="adjusted")

    def rows(f):
        return [(d.date(), round(c, 9)) for d, c in zip(f["session_date"], f["close"])]

    for start, end in ((DAYS[4], None), (None, DAYS[2]), (DAYS[3], DAYS[4])):
        want = [r for r in rows(full) if (start is None or r[0] >= start) and (end is None or r[0] <= end)]
        assert rows(prices.daily_bars(["AAA"], basis="adjusted", start=start, end=end)) == want, (start, end)
