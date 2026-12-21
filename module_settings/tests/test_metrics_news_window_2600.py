"""The news windows' age on ``GET /metrics`` (#2600, avo 21 Dec 2026, "ikisi birden").

``market_news`` and ``company_news`` may empty without refusing the ``market`` swap now, so home-server's alert
"RC news window running dry" reads the newest story of each window from the live market file, and fires days before
it empties. An empty window reads 0, so an emptied one keeps the alert firing instead of going silent.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

import duckdb
import pytest

from revenuechaser.core import config
from revenuechaser.module_settings import control, metrics
from revenuechaser.rcdata import ops, serving

NOW = datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _market(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "market_raw")
    monkeypatch.setattr(ops, "read_log", ops.ReadLog(process="test"))
    monkeypatch.setattr(metrics, "NEWS_WINDOW", metrics._NewsWindow())
    (tmp_path / "market").mkdir()


def _lines(family: str) -> list[str]:
    text = metrics.render(metrics.collect(NOW, datasets={}, timer={"state": "on"}, ibkr=lambda: {"state": "up"},
                                          lanes=lambda: {}, news=lambda: {}, spine=lambda: None,
                                          revisions=lambda: None))
    return [l for l in text.splitlines() if re.match(rf"{family}[{{ ]", l)]


def _market_file(market: list[float], company: list[float]) -> None:
    """A market file moved over the live name, as the builder's swap does (``os.replace``: a new inode)."""
    new = serving.live_path("market").with_suffix(".new.duckdb")
    con = duckdb.connect(str(new))
    for table, stamps in (("market_news", market), ("company_news", company)):
        con.execute(f"CREATE TABLE {table} (news_id BIGINT, published_at DOUBLE)")
        if stamps:                                    # duckdb's executemany refuses an empty list
            con.executemany(f"INSERT INTO {table} VALUES (?, ?)", list(enumerate(stamps)))
    con.close()
    os.replace(new, serving.live_path("market"))


def test_the_newest_story_of_each_window_is_exported_and_an_empty_window_reads_0():
    _market_file([1_766_000_000.0, 1_766_300_000.0], [])
    assert _lines("rc_news_window_newest_timestamp_seconds") == [
        'rc_news_window_newest_timestamp_seconds{table="company_news"} 0.0',
        'rc_news_window_newest_timestamp_seconds{table="market_news"} 1766300000.0']


def test_a_swapped_market_file_is_read_again():
    _market_file([1_766_000_000.0], [1_766_000_000.0])
    _lines("rc_news_window_newest_timestamp_seconds")
    _market_file([1_766_300_000.0], [1_766_200_000.0])
    assert _lines("rc_news_window_newest_timestamp_seconds") == [
        'rc_news_window_newest_timestamp_seconds{table="company_news"} 1766200000.0',
        'rc_news_window_newest_timestamp_seconds{table="market_news"} 1766300000.0']


def test_no_market_file_is_no_line_and_no_error():
    before = metrics._errors.get("news_window", 0)
    assert _lines("rc_news_window_newest_timestamp_seconds") == []
    assert metrics._errors["news_window"] == before


def test_the_alert_limit_is_a_threshold():
    assert control.NEWS_WINDOW_ALERT_DAYS == 4
    assert 'rc_threshold{name="news_window_alert_days"} 4' in _lines("rc_threshold")
