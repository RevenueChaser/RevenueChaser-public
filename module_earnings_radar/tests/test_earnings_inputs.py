"""``get_earnings_trend`` reads yfinance's four estimate blocks as one call, and a failed one is counted. No request leaves
the process: ``yfinance.Ticker`` is a fake."""
from __future__ import annotations


def _trend_blocks():
    """The four blocks exactly as yfinance's ``get_*(as_dict=True)`` gives them (``DataFrame.to_dict()``)."""
    import pandas as pd
    periods = ["0q", "+1q", "0y", "+1y"]
    ee = pd.DataFrame({"numberOfAnalysts": [30, 28, 40, 38], "avg": [1.5, 1.6, 6.5, 7.2],
                       "low": [1.4, 1.5, 6.1, 6.6], "high": [1.7, 1.8, 7.0, 8.0], "yearAgoEps": [1.3, 1.4, 6.0, 6.5],
                       "growth": [0.15, 0.14, 0.08, 0.1], "currency": ["USD"] * 4}, index=periods)
    re_ = pd.DataFrame({"numberOfAnalysts": [25, 24, 35, 33], "avg": [9.1e10, 9.5e10, 3.9e11, 4.2e11],
                        "low": [9.0e10] * 4, "high": [9.3e10] * 4, "yearAgoRevenue": [8.5e10] * 4,
                        "growth": [0.07] * 4}, index=periods)
    et = pd.DataFrame({"current": [1.5, 1.6, 6.5, 7.2], "7daysAgo": [1.5] * 4, "30daysAgo": [1.49] * 4,
                       "60daysAgo": [1.48] * 4, "90daysAgo": [1.45] * 4}, index=periods)
    er = pd.DataFrame({"upLast7days": [2, 1, 3, 2], "upLast30days": [5, 4, 6, 5], "downLast7days": [0, 0, 1, 0],
                       "downLast30days": [1, 1, 2, 1]}, index=periods)
    return {"earnings_estimate": ee.to_dict(), "revenue_estimate": re_.to_dict(), "eps_trend": et.to_dict(),
            "eps_revisions": er.to_dict()}


def test_the_provider_reads_the_four_blocks_as_one_call(monkeypatch):
    import yfinance
    from revenuechaser.core.providers import yfinance as yfp
    blocks = _trend_blocks()

    class T:
        def __init__(self, ticker):
            self.ticker = ticker

        def __getattr__(self, name):
            block = name[len("get_"):]
            return lambda as_dict=False: blocks[block]

    monkeypatch.setattr(yfinance, "Ticker", T)
    yfp.reset_health()
    res = yfp.get_earnings_trend("AAPL")
    assert res.status == "ok" and res.data == blocks and yfp.health()["calls"] == 1

    class Boom:
        def __init__(self, ticker):
            pass

        def get_earnings_estimate(self, as_dict=False):
            raise RuntimeError("429 Too Many Requests")

    monkeypatch.setattr(yfinance, "Ticker", Boom)
    res = yfp.get_earnings_trend("AAPL")
    assert res.status == "failed" and yfp.health()["failed"] == 1
