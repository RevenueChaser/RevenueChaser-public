"""The Reclaim list (#1834 N2): the rule of the note of 6 Dec 2026, and where the run payload puts its names."""
from __future__ import annotations

import pandas as pd
import pytest

from revenuechaser.core import screen_common
from revenuechaser.module_swing_potential import pipeline
from revenuechaser.module_swing_potential.reclaim import reclaim
from revenuechaser.module_swing_potential.report import render_swing_board
from revenuechaser.module_swing_potential.tests.test_swing import _pass_ind


def _bars(closes) -> pd.DataFrame:
    close = pd.Series([float(c) for c in closes], index=pd.bdate_range("2026-01-01", periods=len(closes)))
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1_000_000})


#: 50 sessions at 100, so the average is 100 and the close is on it: neither above nor below.
FLAT = [100] * 50


def test_the_close_back_above_the_average_after_ten_sessions_below():
    got = reclaim(_bars(FLAT + [90] * 10 + [110]))
    average = (39 * 100 + 10 * 90 + 110) / 50
    assert got == {"sma50": pytest.approx(average), "above_sma50": pytest.approx(110 / average - 1),
                   "below_sessions": 10}


def test_a_longer_run_is_listed_with_its_length():
    assert reclaim(_bars(FLAT + [90] * 23 + [110]))["below_sessions"] == 23


@pytest.mark.parametrize("why, closes", [
    ("nine sessions below", FLAT + [90] * 9 + [110]),
    ("the day after the cross", FLAT + [90] * 10 + [110, 111]),
    ("still below", FLAT + [90] * 11),
    ("a session above breaks the run", FLAT + [90] * 5 + [120] + [90] * 9 + [110]),
    ("59 bars: the oldest of the ten sessions has no average", ([100] * 49 + [90] * 10 + [110])[1:]),
    ("a close on the average is not above it", [100] * 70),
])
def test_what_is_not_a_reclaim(why, closes):
    assert reclaim(_bars(closes)) is None, why


def test_a_session_on_the_average_ends_the_run():
    """Closes of 100 throughout, then ten below: the flat session before them equals its average."""
    assert reclaim(_bars(FLAT + [100] * 5 + [90] * 10 + [110]))["below_sessions"] == 10


@pytest.mark.parametrize("row, stale, listed", [
    ({"ticker": "AAA", "security_type": "common"}, False, True),
    ({"ticker": "AAA"}, False, False),                         # the count took no untyped name either
    ({"ticker": "AAA", "security_type": "bdc"}, False, False),
    ({"ticker": "AAA", "security_type": "common"}, True, False),
    ({"ticker": "AAA", "security_type": "etp"}, False, False),
])
def test_stocks_of_the_newest_session_only(monkeypatch, row, stale, listed):
    bars = _bars(FLAT + [90] * 10 + [110])
    bars.attrs["stale"] = stale
    monkeypatch.setattr(screen_common, "load_bars", lambda t: (bars, bars))
    monkeypatch.setattr(pipeline, "ohlc_drop_reason", lambda df: None)
    monkeypatch.setattr(pipeline, "assign_themes", lambda t: [])
    assert (pipeline._compute_row(row, None, spine={})["reclaim"] is not None) is listed


def _result(ticker, setup, crossed):
    ind = _pass_ind() if setup else {**_pass_ind(), "ret_3m": -0.2}     # fails the direction rule
    return {"ticker": ticker, "name": ticker, "ind": ind, "market_cap": 1e9, "sector": "Energy", "industry": "Coal",
            "themes": [], "reclaim": {"sma50": 9.0, "above_sma50": 0.1, "below_sessions": crossed} if crossed else None}


def test_the_list_stands_beside_the_setups_and_changes_none_of_them():
    results = [_result("SETUP", True, 0), _result("BOTH", True, 12), _result("ONLY", False, 40),
               _result("NONE", False, 0)]
    with_list = pipeline.build_payload(results)
    without = pipeline.build_payload([{**r, "reclaim": None} for r in results])
    assert [c["ticker"] for c in with_list["reclaims"]] == ["ONLY", "BOTH"]        # the longest time below first
    assert without["reclaims"] == []
    assert sorted(c["ticker"] for c in with_list["candidates"]) == ["BOTH", "SETUP"]
    for key in ("candidates", "passing", "avg_quality", "summary"):
        assert with_list[key] == without[key], key
    only, both = with_list["reclaims"]
    assert (only["below_sessions"], only["direction_ok"], set(only["gates"])) == (
        40, False, {"minervini", "weinstein", "qullamaggie", "direction"})
    card = next(c for c in with_list["candidates"] if c["ticker"] == "BOTH")
    assert both == {**card, "sma50": 9.0, "above_sma50": 0.1, "below_sessions": 12}
    assert "sma50" not in card


def test_a_run_on_bars_that_are_behind_has_no_list_at_all():
    results = [{**_result(f"T{i}", True, 0), "ohlc_stale": i < 2} for i in range(20)]
    assert "reclaims" not in pipeline.build_payload(results)                       # 10 %: Daily Bars is behind
    results[1]["ohlc_stale"] = False
    assert pipeline.build_payload(results)["reclaims"] == []                       # 5 %: single gaps, the rest is read


def test_the_v1_page_and_its_rows_do_not_change_with_the_list():
    payload = {**pipeline.build_payload([_result("BOTH", True, 12), _result("ONLY", False, 40)]), "generated_at": "x"}
    bare = {k: v for k, v in payload.items() if k != "reclaims"}
    assert render_swing_board(payload) == render_swing_board(bare)
