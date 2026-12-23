"""``get_earnings_trend`` keeps the day each period ends (Yahoo's ``endDate``), which the library's ``get_*`` methods drop
and only its cache of the same answer holds. Yahoo is never asked."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import yfinance
from yfinance.scrapers.analysis import Analysis

from revenuechaser.core.providers import yfinance as yfp

ENDS = {"0q": "2027-01-31", "+1q": "2027-04-30", "0y": "2027-01-31", "+1y": "2028-01-31"}


def _trend() -> list[dict]:
    """Yahoo's ``earningsTrend`` periods, with one number in each block."""
    one = {"raw": 1.5, "fmt": "1.5"}
    return [{"period": p, "endDate": d, "growth": {},
             "earningsEstimate": {"avg": one, "yearAgoEps": one, "earningsCurrency": "USD"},
             "revenueEstimate": {"avg": one, "revenueCurrency": "USD"},
             "epsTrend": {"current": one, "30daysAgo": one, "epsTrendCurrency": "USD"},
             "epsRevisions": {"upLast30days": one, "downLast30days": one, "epsRevisionsCurrency": "USD"}}
            for p, d in ENDS.items()]


def test_the_installed_library_still_gives_them_from_one_request(monkeypatch):
    """The real ``Ticker`` over a faked answer: an upgrade that moves the cache is red here, before it costs a week
    of answers nobody can ask for again."""
    asked = []

    def fetch(self, modules, *args, **kwargs):
        asked.append(tuple(modules))
        return {"quoteSummary": {"result": [{"earningsTrend": {"trend": _trend()}}]}}

    monkeypatch.setattr(Analysis, "_fetch", fetch)
    res = yfp.get_earnings_trend("DELL")
    assert res.status == "ok" and asked == [("earningsTrend",)]
    assert res.data[yfp.PERIOD_END] == {"endDate": ENDS}
    assert res.data["eps_trend"]["current"]["0q"] == 1.5


def _ticker(monkeypatch, cache, block) -> None:
    class T:
        def __init__(self, ticker):
            self._analysis = SimpleNamespace(_earnings_trend=cache)

        def __getattr__(self, name):
            return lambda as_dict=False: block

    monkeypatch.setattr(yfinance, "Ticker", T)


@pytest.mark.parametrize("cache", [_trend(), {None: {"trend": _trend()}}], ids=["1.7.0", "1.8.0"])
def test_both_shapes_of_the_library_cache_are_read(monkeypatch, cache):
    _ticker(monkeypatch, cache, {"avg": {"0q": 1.0}})
    assert yfp.get_earnings_trend("DELL").data[yfp.PERIOD_END] == {"endDate": ENDS}


@pytest.mark.parametrize("cache", [None, {}, [], [{"no": "period"}], [{"period": "0q", "endDate": None}],
                                   [{"period": "0q", "endDate": "soon"}], [{"period": "0q", "endDate": {}}]])
def test_an_answer_without_a_usable_day_keeps_its_estimates(monkeypatch, cache):
    _ticker(monkeypatch, cache, {"avg": {"0q": 1.0}})
    res = yfp.get_earnings_trend("DELL")
    assert res.status == "ok" and set(res.data) == set(yfp.TREND_BLOCKS)


def test_days_alone_do_not_make_an_empty_answer_look_read(monkeypatch):
    _ticker(monkeypatch, _trend(), {})
    assert yfp.PERIOD_END not in yfp.get_earnings_trend("DELL").data
