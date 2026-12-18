"""#2265 IN2-F5: a hard-stale name always drops; the drop cap counts only the soft-stale names."""
from __future__ import annotations

from datetime import date, timedelta

from revenuechaser.core import calendar, screen_common
from revenuechaser.rcdata import needs

REF = date(2026, 12, 15)      # a real NYSE session


def _behind(n: int) -> date:
    day = REF
    for _ in range(n):
        day = calendar.previous_trading_day(day - timedelta(days=1))
    assert needs.lag_sessions(day, REF) == n
    return day


def _patch_last(monkeypatch, last: dict[str, date]):
    def fake_last_bars(tickers):
        return {t: (last[t].isoformat(), 0.0) for t in tickers if t in last}

    monkeypatch.setattr(screen_common.ledger, "d01_last_bars", fake_last_bars)


def test_a_hard_stale_name_always_drops_while_soft_stale_is_capped(monkeypatch):
    soft_day, old_day = _behind(1), _behind(30)
    names = [f"S{i:02d}" for i in range(10)] + [f"F{i:02d}" for i in range(9)] + ["OLD"]
    last = {t: soft_day for t in names[:10]}
    last.update({t: REF for t in names[10:19]})
    last["OLD"] = old_day
    _patch_last(monkeypatch, last)
    assert screen_common.stale_names(names, REF) == {"OLD"}


def test_a_name_exactly_five_sessions_behind_is_soft_not_hard(monkeypatch):
    five, six = _behind(5), _behind(6)
    names = [f"S{i:02d}" for i in range(10)] + ["SIX"] + [f"F{i:03d}" for i in range(89)]
    last = {t: five for t in names[:10]}
    last["SIX"] = six
    last.update({t: REF for t in names[11:]})
    _patch_last(monkeypatch, last)
    assert screen_common.stale_names(names, REF) == {"SIX"}


def test_soft_stale_under_the_cap_drops_too(monkeypatch):
    one = _behind(1)
    names = [f"F{i:02d}" for i in range(20)] + ["LATE"]
    last = {t: REF for t in names[:20]}
    last["LATE"] = one
    _patch_last(monkeypatch, last)
    assert screen_common.stale_names(names, REF) == {"LATE"}
