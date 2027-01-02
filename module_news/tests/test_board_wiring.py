"""The News tab in the dashboard (plan decision D): first in the Research group, Refresh is store-only, Fetch builds."""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.app.jobs import GAPS, JobMessage
from revenuechaser.core import rawstore
from revenuechaser.core.tests.panel_client import panel_test_client


def _client():
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def test_news_is_the_first_tab_of_research():
    keys = [t.get("key") or t["label"] for t in dashboard.TABS]
    assert keys[keys.index("Research") + 1] == "module_news"


def test_refresh_renders_from_the_board_file_without_building(monkeypatch, tmp_path):
    monkeypatch.setattr(runners, "NEWS_LATEST", tmp_path / "news_latest.html")
    built = []
    from revenuechaser.module_news import calendar
    monkeypatch.setattr(calendar, "build", lambda **kw: built.append(kw))
    r = _client().get("/view/module_news", query_string={"refresh": "1"})
    assert r.status_code == 200 and "US · Calendar" in r.get_data(as_text=True)
    assert built == []                                   # a Refresh never writes the store


def test_the_fetch_queues_the_news_job(monkeypatch):
    captured = {}
    monkeypatch.setattr(dashboard.jobs, "submit",
                        lambda module, params: captured.update(module=module, params=params) or "stubjob")
    assert _client().post("/run/module_news").status_code == 202
    assert captured == {"module": "module_news", "params": {}}


def test_the_job_builds_then_renders(monkeypatch, tmp_path):
    from revenuechaser.module_news import headlines, report
    from revenuechaser.rcdata import read
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(read, "job_list", lambda kind: {"": ["RKLB"], "stock": ["OKLO"], "news": ["AAPL"]}[kind])
    asked = []
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw: asked.append(names) or
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": "no API session"})
    from revenuechaser.module_earnings_radar.tests.market_store_fixture import serve_economic
    serve_economic({"2026-11-09": [{"event_ts": 1794317400.0, "event": "CPI, M/M%", "type": "report"}]},
                   fetched_at=100.0)
    with pytest.raises(JobMessage):                   # a down gateway ends the job "done" with gaps, never failed
        runners.run_news()
    assert (tmp_path / "news_latest.html").exists()
    assert rawstore.query("SELECT event FROM news_events", db="news") == [{"event": "CPI, M/M%"}]
    assert asked == [["RKLB", "OKLO", "AAPL"]]                # avo's own lists, the stock picks, the News list


def test_a_down_gateway_shows_the_data_incomplete_banner(monkeypatch, tmp_path):
    from revenuechaser.module_news import headlines, report
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": "no API session"})
    with pytest.raises(JobMessage) as exc:
        runners.run_news()
    # The job says so too, so the Welcome freshness card does not tick it (Joker-1's shot, 9 Nov).
    assert exc.value.message.startswith(f"{GAPS}: ") and "no API session" in exc.value.message
    page = (tmp_path / "news_latest.html").read_text(encoding="utf-8")
    assert page.count('class="rc-provider-health"') == 1
    assert "Interactive Brokers" in page and "no API session" in page


def test_a_name_ibkr_does_not_know_is_no_banner(monkeypatch, tmp_path):
    from revenuechaser.module_news import headlines, report
    from revenuechaser.rcdata import read
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(read, "job_list", lambda kind: [])
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": len(names), "stored": 3, "skipped": ["BRK.B"], "error": None})
    assert 'class="rc-provider-health"' not in runners.run_news().read_text(encoding="utf-8")


def test_the_listener_route_queues_the_headlines_job_once(monkeypatch):
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append(module) or "stubjob")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)
    assert _client().post("/run/news_headlines").status_code == 202 and captured == ["news_headlines"]
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busyjob")      # a pass still queued
    r = _client().post("/run/news_headlines")
    assert r.status_code == 409 and r.get_json()["job_id"] == "busyjob" and captured == ["news_headlines"]


def test_the_headlines_job_loads_the_tape_then_renders_without_the_calendar(monkeypatch, tmp_path):
    from revenuechaser.module_news import calendar, headlines, report
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(calendar, "build", lambda **kw: pytest.fail("the 5-minute pass builds no calendar"))
    order = []
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: order.append("tape") or {"read": 2, "stored": 1})
    monkeypatch.setattr(headlines, "load_finnhub", lambda **kw: order.append("finnhub") or {"read": 1, "stored": 1})
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw: order.append("fetch") or
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": None})
    assert runners.run_news_headlines().name == "news_latest.html" and order == ["tape", "finnhub", "fetch"]


def test_the_api_returns_headlines_stored_after_since_with_their_lane():
    import json
    import time
    now = time.time()
    rawstore.write_rows("news_headlines", [
        {"headline_id": h, "provider": "ibkr", "published_at": now - 60, "headline": h, "source": "Dow Jones",
         "tickers": json.dumps(t), "url": None, "fetched_at": now, "run_id": "r", "run_at": at}
        for h, t, at in (("old", ["AAPL"], now - 600), ("market", [], now - 10), ("stock", ["NVDA"], now - 5))])
    r = _client().get("/api/news/headlines", query_string={"since": now - 100})
    rows = {x["headline"]: x for x in r.get_json()["rows"]}
    assert set(rows) == {"market", "stock"}
    assert rows["market"]["lane"] == "market" and rows["stock"]["lane"] == "stocks" and rows["stock"]["tickers"] == ["NVDA"]
    assert _client().get("/api/news/headlines", query_string={"since": "x"}).status_code == 400


def test_the_api_shows_a_tape_headline_before_the_five_minute_pass_stores_it():
    import json
    import time
    from revenuechaser.module_news import tape
    now = time.time()
    path = tape.day_file(now)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"received_at": now, "feed": "BRFG", "time_ms": str(int((now - 2) * 1000)),
                                "provider": "BRFG", "article_id": "a", "headline": "Oil jumps"}) + "\n")
    rows = _client().get("/api/news/headlines", query_string={"since": now}).get_json()["rows"]
    assert [(r["headline"], r["lane"], r["run_at"]) for r in rows] == [("Oil jumps", "market", None)]


def test_the_five_minute_pass_reloads_no_frame_and_a_down_gateway_raises_no_alert(monkeypatch, tmp_path):
    from revenuechaser.app import jobs
    from revenuechaser.module_news import headlines, report
    assert jobs._PRODUCES["news_headlines"] == []              # the shell reloads what a job produces
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": "no API session"})
    page = runners.run_news_headlines().read_text(encoding="utf-8")   # no JobMessage: the shell alerts each one
    assert page.count('class="rc-provider-health"') == 1


RESETS = (
    ("2027-01-04T05:20:00", False),         # Monday 00:20 in New York: Interactive Brokers resets its servers (#3470)
    ("2027-01-04T07:20:00", True),          # 02:20, after it
    ("2027-01-04T05:14:00", True),          # a minute before it
    ("2027-07-05T04:20:00", False),         # 00:20 in summer
    ("2027-07-05T05:50:00", True),          # 01:50 in summer, 00:50 in winter: the window is New York's
    ("2027-01-02T05:20:00", True))          # Saturday: no reset is published


def test_a_gateway_that_resets_is_no_gap(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from revenuechaser.core import calendar
    from revenuechaser.module_news import headlines, report
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": "no API session"})
    for at, gap in RESETS:
        monkeypatch.setattr(calendar, "_now", lambda at=at: datetime.fromisoformat(at).replace(tzinfo=timezone.utc))
        headlines.mark_lane_ok("stocks", now=5.0)
        headlines.keep_health("stocks", None)
        page = runners.run_news_headlines().read_text(encoding="utf-8")
        assert ('class="rc-provider-health"' in page, "stocks" in headlines.lane_health()) == (gap, gap), at
        assert headlines.lane_ok()["stocks"] == 5.0, at      # not a clean pass either, so a lane that stays down still rings


def test_the_history_drops_the_five_minute_passes_first(monkeypatch):
    from revenuechaser.app import jobs
    monkeypatch.setattr(jobs, "_JOBS", {})
    monkeypatch.setattr(jobs, "_SEQ", {})
    monkeypatch.setattr(jobs, "MAX_HISTORY", 3)
    for i, module in enumerate(["earnings", "news_headlines", "news_headlines", "rotation"]):
        jobs._JOBS[f"j{i}"] = {"id": f"j{i}", "module": module, "status": "done"}
        jobs._SEQ[f"j{i}"] = i
    jobs._trim_history()
    assert sorted(jobs._JOBS) == ["j0", "j2", "j3"]


def test_a_refused_request_that_is_not_an_unknown_name_shows_the_banner(monkeypatch, tmp_path):
    # Review F1 (18 Nov 2026): a lapsed feed or pacing error must not pass for a quiet lane (avo's D5: "Panoda bant").
    from revenuechaser.module_news import headlines, report
    from revenuechaser.rcdata import read
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(read, "job_list", lambda kind: [])
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": len(names), "stored": 0, "skipped": [], "error": None,
                         "failed": ["AAPL (IBKR error 10276: News feed is not allowed)"]})
    page = runners.run_news_headlines().read_text(encoding="utf-8")
    assert page.count('class="rc-provider-health"') == 1 and "10276" in page


def test_a_pass_that_stopped_half_way_counts_only_the_names_without_an_answer(monkeypatch, tmp_path):
    from revenuechaser.module_news import headlines, report
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        {"tickers": 30, "answered": 12, "stored": 5, "skipped": [], "failed": [], "error": "no answer"})
    assert "18 of 30 Interactive Brokers calls failed" in runners.run_news_headlines().read_text(encoding="utf-8")


def test_an_unreadable_stock_list_is_said_not_read_as_empty(monkeypatch, tmp_path):
    # Review F6: the job reads the strict accessor, so a list it cannot read shows on the board.
    from revenuechaser.module_news import headlines, report
    from revenuechaser.rcdata import read

    def job_list(kind):
        if kind == "stock":
            raise read.JobListUnreadable("watchlists.duckdb: no such file")
        return ["AAPL"] if kind == "news" else []
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(read, "job_list", job_list)
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    asked = []
    monkeypatch.setattr(headlines, "fetch", lambda names, **kw: asked.append(names) or
                        {"tickers": len(names), "stored": 1, "skipped": [], "failed": [], "error": None})
    page = runners.run_news_headlines().read_text(encoding="utf-8")
    assert asked == [["AAPL"]]                                  # the News list is still asked
    assert page.count('class="rc-provider-health"') == 1 and "stock watch lists" in page


def test_the_ticker_box_queues_one_ask_for_a_valid_symbol(monkeypatch):
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append((module, params)) or "j1")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)
    assert _client().post("/run/news_ticker", json={"ticker": "nvda"}).status_code == 202
    assert captured == [("news_ticker", {"ticker": "NVDA"})]
    assert _client().post("/run/news_ticker", json={"ticker": "../x"}).status_code == 400
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busy")
    r = _client().post("/run/news_ticker", json={"ticker": "AAPL"})
    assert r.status_code == 409 and r.get_json()["job_id"] == "busy" and len(captured) == 1


def test_the_ticker_box_reads_the_names_stored_rows(monkeypatch):
    import time as _time
    now = _time.time()
    rawstore.write_rows("news_headlines", [
        {"headline_id": h, "provider": "ibkr", "published_at": at, "headline": h, "source": "Dow Jones",
         "tickers": t, "url": None, "fetched_at": now, "run_id": "r", "run_at": now}
        for h, t, at in (("mine", '["NVDA"]', now - 3600), ("other", '["AAPL"]', now - 60),
                         ("old", '["NVDA"]', now - 8 * 86400))])
    r = _client().get("/api/news/ticker/nvda").get_json()
    assert r["ok"] and r["ticker"] == "NVDA" and [x["headline"] for x in r["rows"]] == ["mine"] and r["ask"] is None
    assert _client().get("/api/news/ticker/..").status_code in (400, 404)


def test_the_page_carries_the_ticker_box(monkeypatch, tmp_path):
    from revenuechaser.module_news import report
    page = report.render_html()
    assert 'id="tq"' in page and "News for one stock" in page and "/run/news_ticker" in page
    assert "TQ_PICK = " in page and "rcWatchInit(" in page


def test_the_x_reader_route_queues_one_pass(monkeypatch):
    captured = []
    monkeypatch.setattr(dashboard.jobs, "submit", lambda module, params: captured.append((module, params)) or "j1")
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: None)
    assert _client().post("/run/news_x_follow").status_code == 202
    assert captured == [("news_x_follow", {})]
    monkeypatch.setattr(dashboard.jobs, "active_id", lambda modules: "busy")
    assert _client().post("/run/news_x_follow").status_code == 409 and len(captured) == 1


def test_a_refused_x_read_is_the_pages_banner_not_a_job_message(monkeypatch, tmp_path):
    from revenuechaser.module_news import report, x_reader
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)

    def refused(**kw):
        raise x_reader.ReadFailed("X refused the page (Unauthorized: 401)")
    monkeypatch.setattr(x_reader, "run", refused)
    pages, render = [], report.render
    monkeypatch.setattr(report, "render", lambda **kw: pages.append(render(**kw)) or pages[-1])
    # #1542: a refused read is told from a clean one by the job's counts, which the timer's wrapper reads
    assert runners.run_news_x_follow() == {"counts": {"read": 0, "stored": 0, "refused": 1}}
    page = pages[-1].read_text(encoding="utf-8")
    assert page.count('class="rc-provider-health"') == 1 and "Unauthorized" in page
    monkeypatch.setattr(x_reader, "run", lambda **kw: {"skipped": True, "read": 0, "stored": 0})
    assert runners.run_news_x_follow() is None
    from revenuechaser.module_news import headlines
    assert headlines.lane_ok()["x"] is None                     # neither a refused nor a skipped read marks the lane
    kept = headlines.lane_health()                              # and a skipped one does not take the refusal back
    assert list(kept) == ["x"] and "Unauthorized" in kept["x"]["failures"][0]["error"]
    monkeypatch.setattr(x_reader, "run", lambda **kw: {"skipped": False, "read": 0, "stored": 0})
    assert runners.run_news_x_follow() == {"counts": {"read": 0, "stored": 0, "refused": 0}}
    assert headlines.lane_ok()["x"] is not None                 # a pass that read nothing new still came back clean
    assert headlines.lane_health() == {}


def test_only_a_clean_per_ticker_pass_marks_the_stocks_lane_ok(monkeypatch, tmp_path):
    """Review F2 / plan step 6: the mark Grafana alerts on moves on a pass that refused nothing, even one that
    brought no headline, and stays put on a pass with a refused request or an unreadable list."""
    from revenuechaser.module_news import headlines, report
    from revenuechaser.rcdata import read
    monkeypatch.setattr(report, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(read, "job_list", lambda kind: ["AAPL"] if kind == "news" else [])
    monkeypatch.setattr(headlines, "load_tape", lambda **kw: {"read": 0, "stored": 0})
    clean = {"tickers": 1, "of": 1, "stored": 0, "skipped": [], "failed": [], "error": None}

    monkeypatch.setattr(headlines, "fetch", lambda names, **kw: dict(clean, error="no API session"))
    runners.run_news_headlines()
    assert headlines.lane_ok()["stocks"] is None                     # a down gateway marks nothing
    assert headlines.lane_health()["stocks"]["failures"] == [{"endpoint": "headlines", "error": "no API session"}]
    runners.run_news_cached()                                        # a Refresh asked nobody, so the word stands
    assert headlines.lane_health()["stocks"]["provider"] == "ibkr"

    monkeypatch.setattr(headlines, "fetch", lambda names, **kw:
                        dict(clean, failed=["AAPL (IBKR error 10276: News feed is not allowed)"]))
    runners.run_news_headlines()
    assert headlines.lane_ok()["stocks"] is None                     # nor does a refused request

    monkeypatch.setattr(headlines, "fetch", lambda names, **kw: dict(clean))
    runners.run_news_headlines()
    assert headlines.lane_health() == {}
    first = headlines.lane_ok()["stocks"]
    assert first is not None                                         # a clean pass with no new headline does
