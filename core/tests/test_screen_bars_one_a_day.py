"""A ticker's D01 bars hold one row a session (14 Dec 2026): the store held two rows a day of WQEY for 44 sessions
(``wrds/compustat`` and ``yfinance/bars``), and the Fundamentals Fetch failed in ``price_hygiene.unexplained_jump``
("cannot reindex on an axis with duplicate labels"). ``screen_common._split_bars`` keeps the first row of a day."""
from __future__ import annotations

from datetime import date

import pandas as pd

from revenuechaser.core import price_hygiene
from revenuechaser.core import screen_common as sc


def _frame(rows):
    return pd.DataFrame([{"ticker": t, "session_date": pd.Timestamp(d), "open": c, "high": c, "low": c, "close": c,
                          "volume": 1000} for t, d, c in rows])


def test_two_rows_of_one_session_leave_one_bar():
    rows = [("WQEY", "2026-12-03", 11.0), ("WQEY", "2026-12-03", 11.0), ("WQEY", "2026-12-04", 10.92),
            ("WQEY", "2026-12-04", 10.92), ("WQEY", "2026-12-07", 10.95), ("AAA", "2026-12-04", 5.0)]
    one = sc._split_bars(_frame(rows), "WQEY", date(2026, 12, 11))
    assert list(one.index.strftime("%Y-%m-%d")) == ["2026-12-03", "2026-12-04", "2026-12-07"]
    assert not one.index.has_duplicates


def test_the_price_checks_run_on_the_kept_bars():
    """The failing call of 14 Dec: a jump over 35 % makes ``unexplained_jump`` reindex the adjusted closes."""
    rows = [("WQEY", f"2026-11-{d:02d}", 10.0) for d in (2, 3, 4, 5, 6, 9)]
    rows += [("WQEY", "2026-11-10", 20.0), ("WQEY", "2026-11-10", 20.0), ("WQEY", "2026-11-11", 10.0)]
    one = sc._split_bars(_frame(rows), "WQEY", date(2026, 12, 11))
    assert price_hygiene.unexplained_jump(one, one) == "unexplained_jump"
