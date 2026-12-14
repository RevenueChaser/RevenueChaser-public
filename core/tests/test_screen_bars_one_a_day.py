"""A ticker's D01 bars hold one row a session (14 Dec 2026, #2213): the store held two rows a day of WQEY for 44
sessions (``wrds/compustat`` and ``yfinance/bars``), and the Fundamentals Fetch failed in
``price_hygiene.unexplained_jump`` ("cannot reindex on an axis with duplicate labels"). ``screen_common._split_bars``
keeps the WRDS row of a day (else the first in read order), the same vendor's bar on the nominal and the adjusted
frame."""
from __future__ import annotations

from datetime import date

import pandas as pd

from revenuechaser.core import price_hygiene
from revenuechaser.core import screen_common as sc

SESSION = date(2026, 12, 11)


def _frame(rows):
    return pd.DataFrame([{"ticker": t, "session_date": pd.Timestamp(d), "open": c, "high": c, "low": c, "close": c,
                          "volume": 1000, "source": src} for t, d, c, src in rows])


def test_two_rows_of_one_session_leave_the_wrds_bar_whatever_the_read_order():
    rows = [("WQEY", "2026-12-03", 12.0, "yfinance/bars"), ("WQEY", "2026-12-03", 11.0, "wrds/compustat"),
            ("WQEY", "2026-12-04", 10.92, "wrds/compustat"), ("WQEY", "2026-12-04", 13.0, "yfinance/bars"),
            ("WQEY", "2026-12-07", 10.95, "yfinance/bars"), ("AAA", "2026-12-04", 5.0, "wrds/compustat")]
    one = sc._split_bars(_frame(rows), "WQEY", SESSION)
    assert list(one.index.strftime("%Y-%m-%d")) == ["2026-12-03", "2026-12-04", "2026-12-07"]
    assert list(one["Close"]) == [11.0, 10.92, 10.95]
    assert one.attrs["stale"] is True                      # its newest bar is before the session


def test_the_price_checks_run_on_one_vendors_nominal_and_adjusted_bars():
    """The failing call of 14 Dec: a jump over 35 % makes ``unexplained_jump`` reindex the adjusted closes on the
    nominal days; both frames keep the WRDS bar of the doubled day, so the spike is read off one vendor."""
    rows = [("WQEY", f"2026-11-{d:02d}", 10.0, "wrds/compustat") for d in (2, 3, 4, 5, 6, 9)]
    rows += [("WQEY", "2026-11-10", 10.5, "yfinance/bars"), ("WQEY", "2026-11-10", 20.0, "wrds/compustat"),
             ("WQEY", "2026-11-11", 10.0, "wrds/compustat")]
    nominal = sc._split_bars(_frame(rows), "WQEY", SESSION)
    adjusted = sc._split_bars(_frame(rows), "WQEY", SESSION)
    assert nominal.loc["2026-11-10", "Close"] == adjusted.loc["2026-11-10", "Close"] == 20.0
    assert price_hygiene.unexplained_jump(nominal, adjusted) == "unexplained_jump"
