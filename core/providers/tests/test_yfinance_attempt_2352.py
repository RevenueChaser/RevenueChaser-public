"""#2352 PD-rc-a-2-F5/F6: the estimates, report-day and FX reads go through ``attempt`` (counted in the board's scope,
retried once after Yahoo's 401), and an FX answer without a Close column is a failed read, not a KeyError. The
yfinance library is faked at its ``Ticker``; Yahoo is never asked."""
from __future__ import annotations

import pandas as pd
import yfinance

from revenuechaser.core.providers import yf_session
from revenuechaser.core.providers import yfinance as yfp


def test_the_trend_read_is_retried_once_after_a_401(monkeypatch):
    tries = []

    class T:
        def __init__(self, ticker):
            pass

        def __getattr__(self, name):
            def get(as_dict=False):
                tries.append(name)
                if len(tries) == 1:
                    raise RuntimeError("401 Client Error: Unauthorized (Invalid Crumb)")
                return {"avg": {"0q": 1.0}}
            return get

    monkeypatch.setattr(yfinance, "Ticker", T)
    monkeypatch.setattr(yf_session, "recover", lambda started, exc=None: exc is not None and "401" in str(exc))
    res = yfp.get_earnings_trend("AAPL")
    assert res.status == "ok" and set(res.data) == set(yfp.TREND_BLOCKS)


def test_an_fx_answer_without_a_close_column_is_a_failed_read(monkeypatch):
    class T:
        def __init__(self, ticker):
            pass

        def history(self, **kw):
            return pd.DataFrame({"Open": [1.08]}, index=pd.to_datetime(["2026-12-17"]))

    monkeypatch.setattr(yfinance, "Ticker", T)
    res = yfp.get_fx_history("EUR", "2026-12-01")
    assert res.status == "failed" and "Close" in res.error["error"]


def test_an_empty_trend_after_a_logged_401_is_asked_again(monkeypatch):
    """Gemini read of #2504: yfinance may log the 401 and answer empty blocks; that answer goes to ``recover`` too,
    so it is asked again instead of being kept as "no estimates" for a week."""
    tries = []

    class T:
        def __init__(self, ticker):
            pass

        def __getattr__(self, name):
            def get(as_dict=False):
                tries.append(name)
                return {} if len(tries) <= len(yfp.TREND_BLOCKS) else {"avg": {"0q": 1.0}}
            return get

    pending = [True]
    monkeypatch.setattr(yfinance, "Ticker", T)
    monkeypatch.setattr(yf_session, "recover", lambda started, exc=None: pending.pop() if pending else False)
    res = yfp.get_earnings_trend("AAPL")
    assert res.status == "ok" and len(tries) == 2 * len(yfp.TREND_BLOCKS)
    assert all(v == {"avg": {"0q": 1.0}} for v in res.data.values())
