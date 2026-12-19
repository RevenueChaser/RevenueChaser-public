"""rs_6m compares the same 126 shared sessions (by date) with SPY (#2485). Offline; synthetic series."""
from __future__ import annotations

import pandas as pd
import pytest

from revenuechaser.module_fundamentals.pipeline import _ret, _rs_vs_spy


def _sessions(n):
    return pd.bdate_range("2025-01-06", periods=n)


def test_rs_6m_compares_the_same_sessions_when_the_name_missed_days():
    sessions = _sessions(140)
    spy = pd.Series([100.0 + i for i in range(140)], index=sessions)
    own = pd.Series([50.0 + i for i in range(140)], index=sessions).drop(sessions[[20, 60, 100]])
    result = _rs_vs_spy(own, spy)
    assert result == pytest.approx(43 / 44)
    assert result != pytest.approx(2339 / 2260)


def test_rs_6m_ends_on_spys_last_session_when_spy_is_behind():
    spy_sessions = _sessions(140)
    spy = pd.Series([100.0 + i for i in range(140)], index=spy_sessions)
    own_sessions = _sessions(142)
    own = pd.Series([50.0 + i for i in range(140)] + [1000.0, 2000.0], index=own_sessions)
    assert _rs_vs_spy(own, spy) == pytest.approx(100 / 113)


def test_rs_6m_is_unknown_under_127_shared_sessions():
    sessions = _sessions(126)
    spy = pd.Series([100.0 + i for i in range(126)], index=sessions)
    own = pd.Series([50.0 + i for i in range(126)], index=sessions)
    assert _rs_vs_spy(own, spy) is None


def test_rs_6m_on_spys_own_calendar_is_the_positional_value():
    sessions = _sessions(140)
    spy = pd.Series([100.0 + i for i in range(140)], index=sessions)
    own = pd.Series([50.0 + i for i in range(140)], index=sessions)
    old = _ret(own, 126) - _ret(spy, 126)
    assert _rs_vs_spy(own, spy) == pytest.approx(old)
    assert old == pytest.approx(100 / 113)
