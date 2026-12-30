"""The News headline sentiment job's wiring: the hourly row, the board_fetch route, the dataset row and the dashboard
route (Grok R2-3, R3-3). The writer itself is ``module_news/sentiment_llm.py`` (tests in ``test_sentiment_llm.py``);
the TF-IDF scorer of plan v5 and its tests were removed (Muse review, avo 13 Dec 2026).
"""
from __future__ import annotations

from revenuechaser.core import automations, datasets


def test_the_registry_row_runs_hourly_at_fifty_through_the_dashboard():
    e = automations.entry("RC-News-Sentiment-Hourly")
    assert e.hourly and e.time == "00:50" and e.days == () and e.after is None
    assert e.args == ("-m", "revenuechaser.scripts.board_fetch", "news-sentiment")
    assert e.tables_written == ("news_sentiment",) and e.unit == "life-rc-fetch-news-sentiment"
    assert e.settings.limit_minutes == 15
    minutes = [int(x.time[-2:]) for x in automations.REGISTRY if x.hourly and x.name != e.name]
    assert 50 not in minutes


def test_board_fetch_queues_the_job_waits_for_no_session_and_gives_up_inside_the_limit():
    from revenuechaser.scripts import board_fetch
    assert board_fetch.ROUTES["news-sentiment"] == "news_sentiment"
    assert "news-sentiment" not in board_fetch.NEEDS_SESSION
    limit = automations.entry("RC-News-Sentiment-Hourly").settings.limit_minutes
    assert board_fetch._BOARD_WAIT_S["news-sentiment"] <= (limit - 5) * 60


def test_the_dataset_row_names_the_hourly_writer():
    (spec,) = [s for s in datasets.REGISTRY if s.key == "news_sentiment"]
    assert spec.tables == ("news_sentiment",) and spec.db == "news"
    assert spec.source is datasets.Source.derived and spec.writer == "RC-News-Sentiment-Hourly"
    assert spec.freshness == ("news_sentiment", "scored_at")


def test_the_route_queues_the_pass_once(monkeypatch):
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    dashboard.app.config["TESTING"] = True
    client = panel_test_client(dashboard.app)
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append((module, params)) or "j1")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)
    assert client.post("/run/news_sentiment").status_code == 202
    assert captured == [("news_sentiment", {"evren_busy": False})]
    # the News timer found EVREN's turn taken: the job starts on its backup (#3277)
    assert client.post("/run/news_sentiment", data={"evren_busy": "1"}).status_code == 202
    assert captured[1:] == [("news_sentiment", {"evren_busy": True})]
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busy")
    assert client.post("/run/news_sentiment").status_code == 409 and len(captured) == 2
