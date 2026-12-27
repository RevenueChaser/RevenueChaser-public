"""#884 A: a Refresh of the whole board renders the saved payload when no profile is newer than it.

"A profile" is the SEC reading service's answer, read where it is (#894 step 3b): since #1520 the board has no
table of its own, so these tests answer at the board's one reader (``service_fixture.seed``) instead of writing
rows the gate would read back.
"""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import config as core_config, earnings_dates
from revenuechaser.module_relatedness import engine
from revenuechaser.module_relatedness.tests import service_fixture as svc

NOW = datetime(2026, 11, 15, 15, 5, 1, tzinfo=timezone.utc)


def _saved(tmp_path, monkeypatch, writer=("deepseek", "deepseek-flash"), score_rule=engine.config.SCORE_RULE):
    payload = {"as_of": NOW.isoformat(), "writer": {"provider": writer[0], "model": writer[1]}, "n": 1,
               "companies": [{"ticker": "AAPL"}], "peers": {"AAPL": []}, "score_rule": score_rule}
    path = tmp_path / "relatedness_latest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(engine.config, "RELATEDNESS_JSON", path)
    return payload


def _profiles(monkeypatch, fetched_at):
    svc.seed(monkeypatch, [svc.row("AAPL", {"products": ["phones"]}, fetched_at=fetched_at)])


def _run_must_not_happen(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the pairs were rescored")
    monkeypatch.setattr(engine, "_run", boom)


def test_a_whole_board_refresh_renders_the_saved_payload_when_no_profile_is_newer(tmp_path, monkeypatch):
    saved = _saved(tmp_path, monkeypatch)
    _profiles(monkeypatch, (NOW - timedelta(seconds=13)).timestamp())
    _run_must_not_happen(monkeypatch)
    assert engine.run(no_fetch=True, provider="deepseek", model="deepseek-flash") == saved


def test_the_saved_payload_gets_todays_earnings_dates(tmp_path, monkeypatch):
    """#3021: the saved scores stand for up to a week, the report dates move meanwhile."""
    _saved(tmp_path, monkeypatch)
    _profiles(monkeypatch, (NOW - timedelta(seconds=13)).timestamp())
    _run_must_not_happen(monkeypatch)
    core_config.MARKET_DIR.mkdir(parents=True, exist_ok=True)
    (core_config.MARKET_DIR / "fundamentals.duckdb").touch()
    served = {"AAPL": date(2027, 1, 28)}
    monkeypatch.setattr(earnings_dates, "calendar_next_dates", lambda *a: dict(served))
    day = engine.run(no_fetch=True)["companies"][0]["earnings_date"]
    assert day == earnings_dates.epoch(date(2027, 1, 28))


def test_a_newer_profile_rescored(tmp_path, monkeypatch):
    _saved(tmp_path, monkeypatch)
    _profiles(monkeypatch, (NOW + timedelta(seconds=1)).timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"n": 0, "rescored": True})
    assert engine.run(no_fetch=True, provider="deepseek", model="deepseek-flash")["rescored"]


def test_a_payload_of_another_score_rule_is_rescored(tmp_path, monkeypatch):
    """#2952: no profile is newer, but the saved scores are another rule's."""
    _saved(tmp_path, monkeypatch, score_rule="an older rule")
    _profiles(monkeypatch, (NOW - timedelta(seconds=13)).timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"n": 0, "rescored": True})
    assert engine.run(no_fetch=True).get("rescored")


def test_another_board_writer_still_renders_the_saved_payload(tmp_path, monkeypatch):
    """The board's writer is EVREN while the batch was written by DeepSeek (15 Nov 2026): the payload serves both."""
    saved = _saved(tmp_path, monkeypatch)
    _profiles(monkeypatch, (NOW - timedelta(seconds=13)).timestamp())
    _run_must_not_happen(monkeypatch)
    assert engine.run(no_fetch=True, provider="evren") == saved


@pytest.mark.parametrize("kw", [{"tickers": ["AAPL"]}, {"limit": 5}])
def test_a_partial_refresh_rescored(tmp_path, monkeypatch, kw):
    _saved(tmp_path, monkeypatch)
    _profiles(monkeypatch, (NOW - timedelta(seconds=13)).timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"n": 0, "rescored": True})
    args = {"no_fetch": True, "provider": "deepseek", "model": "deepseek-flash"}
    args.update(kw)
    assert engine.run(**args)["rescored"]


def test_no_saved_payload_rescored(tmp_path, monkeypatch):
    monkeypatch.setattr(engine.config, "RELATEDNESS_JSON", tmp_path / "missing.json")
    _profiles(monkeypatch, NOW.timestamp())
    monkeypatch.setattr(engine, "_run", lambda *a, **k: {"n": 0, "rescored": True})
    assert engine.run(no_fetch=True)["rescored"]
