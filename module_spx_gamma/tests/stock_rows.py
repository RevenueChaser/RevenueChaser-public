"""Invented single stocks for the web's and the phone's tests of the stock view (#62): DEMO whole, THIN partial without a flip,
NEW without a chain. No provider's row is in here."""
from __future__ import annotations

import json
import math
from contextlib import ExitStack
from datetime import date, datetime, timezone
from unittest import mock

from revenuechaser.core import calendar
from revenuechaser.module_spx_gamma import v2_stock
from revenuechaser.rcdata import read

DAY = date(2026, 10, 26)
LEVELS = [{"ticker": t, "session_date": DAY, "source": "thetadata", "status": "changed", "close": 393.52, "call_wall": 400.0, "put_wall": 390.0,
           "gamma_flip": flip, "call_open_interest": 1_861_200, "put_open_interest": 1_187_900, "expiries": 21, "contracts": 4_310}
          for t, flip in (("DEMO", 370.44), ("THIN", None))]
CHAINS = {"DEMO": [(100, 0.01)], "THIN": [(83, 0.01), (17, None)]}


def _strikes(ticker: str, session_date: date, set_name: str = "list") -> list[dict]:
    """Every 2.5 dollars, puts heavy at 390 and calls at 400."""
    return [{"ticker": ticker, "session_date": session_date, "status": "changed", "strike": k,
             "call_gamma_oi": round(9e6 + 2.4e8 * math.exp(-((k - 400) / 9) ** 2)),
             "put_gamma_oi": -round(7e6 + 2.1e8 * math.exp(-((k - 388) / 10) ** 2))}
            for k in (350 + 2.5 * i for i in range(35))]


def sample_text() -> str:
    """The sample file: what the route answers for each name, and without one."""
    with ExitStack() as stack:
        for where, name, stand_in in (
                (calendar, "_now", lambda: datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)),
                (read, "watched", lambda kind: {"DEMO", "THIN", "NEW", "SPX"}),
                (read, "option_daily", lambda tickers, start=None, end=None: [r for r in LEVELS if r["ticker"] in tickers]),
                (read, "option_chain", lambda ticker, session_date=None: [
                    {"open_interest": oi, "gamma": gamma, "status": "changed"} for oi, gamma in CHAINS[ticker]]),
                (read, "option_strikes", _strikes)):
            stack.enter_context(mock.patch.object(where, name, stand_in))
        names = v2_stock.names()
        body = {key: {"ok": True, "names": names, **v2_stock.answer(ticker, None, names)}
                for key, ticker in (("whole", "DEMO"), ("partial", "THIN"), ("none", "NEW"), ("ask", None))}
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
