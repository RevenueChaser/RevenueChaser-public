"""#1857: Finnhub's market news and company news through the builder (market 9).

Acceptance rows N1, N2, N4, N5, N9, N10 of the #1857 plan. Mocked at the HTTP boundary. Every story, publisher,
ticker and id in this file is invented (Finnhub's terms: nothing read from Finnhub goes into this public repository).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops, read, serving_versions
from revenuechaser.rcdata.build import DATASETS, base, finnhub
from revenuechaser.rcdata.build import finnhub_news as news
from revenuechaser.rcdata.needs import catalog

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2027, 3, 10, 17, 0, tzinfo=timezone.utc)        # Wednesday, noon in New York
DAY = date(2027, 3, 10)
TS = NOW.timestamp()
TEST_KEY = "test-finnhub-news-0000000000"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """An invented key, a fixed day, three invented names, and a pace folder on a clock that never really waits."""
    monkeypatch.setenv("FINNHUB_API_KEY", TEST_KEY)
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    monkeypatch.setattr(news, "names", lambda: ["EXRB", "PLHE", "SMPB"])
    folder = tmp_path / "pace"
    folder.mkdir()
    now = [1_900_000_000.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    pace = finnhub.FilePacer(folder, 1.1, clock=lambda: now[0], sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pace)
    return now


def story(news_id: int, headline: str = "", hours_ago: float = 1, **more) -> dict:
    return {"id": news_id, "datetime": int(TS - hours_ago * 3600), "headline": headline or f"Invented story {news_id}",
            "source": "Example Wire", "url": f"https://news.example/{news_id}", "summary": "An invented summary.",
            "category": "top news", "image": "", "related": "", **more}


def _run(name: str, as_of: date = DAY) -> dict:
    return base.run_request({"dataset": name, "params": {"as_of": as_of.isoformat()}}, sleep=lambda s: None)


def _market(http_mock, general: list, merger: list | None = None) -> None:
    http_mock.routes.clear()
    http_mock.add("category=general", json.dumps(general))
    http_mock.add("category=merger", json.dumps(merger or []))


def _asked(http_mock, part: str) -> list[str]:
    return [c.url.query.decode() for c in http_mock.calls("finnhub") if part in str(c.url)]


def _issues(dataset: str) -> list[tuple]:
    return [(r["kind"], r["key"]) for r in ops.rows("build_issues") if r["dataset"] == dataset]


# ── finnhub/market_news ──

def test_market_stories_are_served_by_category_and_the_next_run_asks_above_each_largest_id(http_mock):
    _market(http_mock, [story(105), story(120, "Invented headline about a rate decision"), story(111)],
            [story(90, "Invented company agrees to buy another")])
    assert _run(news.MARKET)["result"] == "changed"
    rows = {(r["category"], r["news_id"]): r for r in read.market_news()}
    assert set(rows) == {("general", 105), ("general", 111), ("general", 120), ("merger", 90)}
    r = rows[("general", 120)]
    assert (r["headline"], r["publisher"], r["url"], r["source"]) == (
        "Invented headline about a rate decision", "Example Wire", "https://news.example/120", "finnhub")
    assert r["published_at"] == TS - 3600 and r["summary"] == "An invented summary."
    assert not any("minId" in q for q in _asked(http_mock, "/news"))          # the first run has no cursor
    http_mock.requests.clear()
    _market(http_mock, [story(121)], [])
    _run(news.MARKET)
    asked = _asked(http_mock, "/news")
    assert len(asked) == 2 and "category=general&minId=120" in asked[0] and "category=merger&minId=90" in asked[1]
    assert {k for k in ((r["category"], r["news_id"]) for r in read.market_news())} >= {("general", 121)}
    assert _issues(news.MARKET) == []


def test_an_empty_answer_writes_nothing_and_a_429_leaves_the_cursor(http_mock, env):
    _market(http_mock, [story(50)])
    _run(news.MARKET)
    files = sorted(p.name for p in (base.raw_root() / news.MARKET).rglob("*.json.gz"))
    assert files == ["general-50.json.gz"]
    _market(http_mock, [], [])
    assert _run(news.MARKET)["result"] == "unchanged"
    assert sorted(p.name for p in (base.raw_root() / news.MARKET).rglob("*.json.gz")) == files
    http_mock.routes.clear()
    http_mock.add("/news", "{}", status=429)
    assert _run(news.MARKET)["result"] == "skipped"
    env[0] += 120                                             # the stop of the pace file runs out
    http_mock.requests.clear()
    _market(http_mock, [story(51)])
    _run(news.MARKET)
    assert "minId=50" in _asked(http_mock, "category=general")[0]
    assert news.cursor("general") == 51 and news.cursor("merger") == 0


def test_a_full_page_after_a_gap_is_an_issue_and_the_stories_are_kept(http_mock):
    _market(http_mock, [story(10)])
    _run(news.MARKET)
    _market(http_mock, [story(1000 + n) for n in range(news.PAGE)])
    _run(news.MARKET)
    assert ("window_lost", "general") in _issues(news.MARKET)
    assert len([r for r in read.market_news() if r["category"] == "general"]) == news.PAGE + 1


def test_a_full_first_page_is_an_issue_too(http_mock):
    """#2273 item 19: a category's first answer of a full page leaves the window's older stories unserved."""
    _market(http_mock, [story(1000 + n) for n in range(news.PAGE)], [story(5)])
    _run(news.MARKET)
    assert _issues(news.MARKET) == [("window_lost", "general")]
    assert len([r for r in read.market_news() if r["category"] == "general"]) == news.PAGE


def test_an_item_without_an_id_a_time_or_a_headline_is_left_out_and_counted(http_mock):
    _market(http_mock, [story(7), story(8, headline="   "), {**story(9), "datetime": None}, {"headline": "no id"},
                        "not a story"])
    _run(news.MARKET)
    assert [r["news_id"] for r in read.market_news()] == [7]
    assert ("bad_story", DAY.isoformat()) in _issues(news.MARKET)


def test_a_story_older_than_the_window_leaves_the_served_table_and_stays_in_parquet(http_mock):
    _market(http_mock, [story(1, hours_ago=2), story(2, hours_ago=24 * 5)])
    _run(news.MARKET)
    assert {r["news_id"] for r in read.market_news()} == {1, 2}
    later = DAY + timedelta(days=6)
    _market(http_mock, [story(3, hours_ago=-24 * 6)])
    _run(news.MARKET, later)
    assert {r["news_id"] for r in read.market_news()} == {1, 3}       # story 2 is eleven days old on that day
    assert (base.parquet_root() / news.MARKET / f"date={DAY.isoformat()}" / "part-0.parquet").exists()


def test_a_story_after_utc_midnight_on_the_edge_is_served_from_the_new_york_day_before(http_mock):
    """#2250 SC007-P3-K6: the window opens at 3 March 00:00 UTC, which is still 2 March in New York."""
    _market(http_mock, [story(1, hours_ago=186), story(2, hours_ago=183)])     # 2 March 23:00 and 3 March 02:00 UTC
    _run(news.MARKET, DAY - timedelta(days=8))
    _market(http_mock, [story(3)])
    _run(news.MARKET)
    assert {r["news_id"] for r in read.market_news()} == {2, 3}


def test_an_answer_that_is_not_a_list_fails_the_run_and_stores_nothing(http_mock):
    http_mock.routes.clear()
    http_mock.add("/news", json.dumps({"error": "invented"}))
    assert _run(news.MARKET)["result"] == "failed"
    assert not list((base.raw_root() / news.MARKET).rglob("*.json.gz"))


# ── finnhub/company_news ──

def _company(http_mock, by_symbol: dict) -> None:
    http_mock.routes.clear()
    for symbol, body in by_symbol.items():
        http_mock.add(f"symbol={symbol}&", body if isinstance(body, str) else json.dumps(body))


def test_each_name_is_asked_once_a_day_from_its_last_answer_and_served_by_ticker(http_mock):
    _company(http_mock, {"EXRB": [story(1), story(2)], "PLHE": [], "SMPB": [story(2), story(3)]})
    row = _run(news.COMPANY)
    assert row["result"] == "changed" and "3 names asked: 3 answered" in row["note"]
    first = _asked(http_mock, "/company-news")
    assert [q.split("&")[0] for q in first] == ["symbol=EXRB", "symbol=PLHE", "symbol=SMPB"]
    assert all(f"from={DAY - timedelta(days=news.BACK_DAYS)}&to={DAY}" in q for q in first)
    assert [(r["ticker"], r["news_id"]) for r in read.company_news("EXRB")] == [("EXRB", 1), ("EXRB", 2)]
    assert [r["news_id"] for r in read.company_news("smpb")] == [2, 3] and read.company_news("PLHE") == []
    http_mock.requests.clear()
    assert "0 names asked" in _run(news.COMPANY)["note"] and http_mock.calls("finnhub") == []   # the same day
    _run(news.COMPANY, DAY + timedelta(days=1))
    again = _asked(http_mock, "/company-news")
    assert len(again) == 3 and all(f"from={DAY}&to={DAY + timedelta(days=1)}" in q for q in again)
    assert _issues(news.COMPANY) == []


def test_a_cut_answer_is_asked_again_a_day_at_a_time(http_mock, monkeypatch):
    monkeypatch.setattr(news, "names", lambda: ["EXRB"])
    monkeypatch.setattr(news, "BACK_DAYS", 2)
    cut = [story(1000 + n) for n in range(news.CUT)]
    http_mock.routes.clear()
    for n in range(3):
        day = DAY - timedelta(days=2 - n)
        http_mock.add(f"from={day}&to={day}", json.dumps([story(n + 1)]))
    http_mock.add("symbol=EXRB&", json.dumps(cut))
    _run(news.COMPANY)
    assert len(_asked(http_mock, "/company-news")) == 1 + 3
    ids = {r["news_id"] for r in read.company_news("EXRB")}
    assert {1, 2, 3} <= ids and len(ids) == news.CUT + 3


def test_a_refused_name_is_parked_a_week_and_the_others_are_served(http_mock):
    _company(http_mock, {"EXRB": [story(1)], "PLHE": json.dumps({"error": "invented"}), "SMPB": [story(3)]})
    row = _run(news.COMPANY)
    assert "2 answered, 1 refused" in row["note"] and ("fetch_failed", "PLHE") in _issues(news.COMPANY)
    http_mock.requests.clear()
    _run(news.COMPANY, DAY + timedelta(days=1))
    assert [q.split("&")[0] for q in _asked(http_mock, "/company-news")] == ["symbol=EXRB", "symbol=SMPB"]
    http_mock.requests.clear()
    _run(news.COMPANY, DAY + timedelta(days=news.REFUSED_DAYS))
    assert _asked(http_mock, "/company-news")[0].startswith("symbol=PLHE")      # the longest ago goes first


def test_the_run_stops_at_its_budget_and_the_names_left_are_first_the_next_day(http_mock, monkeypatch):
    def spent(request):                 # the run's clock is the real one: the budget runs out with the second answer
        monkeypatch.setattr(news, "RUN_BUDGET_S", 0)
        return 200, json.dumps([story(2)]), {}

    _company(http_mock, {"EXRB": [story(1)], "SMPB": [story(3)]})
    http_mock.add("symbol=PLHE&", spent)
    row = _run(news.COMPANY)
    assert row["result"] == "changed" and "1 not asked" in row["note"] and "budget" in row["note"]
    assert read.company_news("SMPB") == []
    http_mock.requests.clear()
    monkeypatch.setattr(news, "RUN_BUDGET_S", 900)
    _run(news.COMPANY, DAY + timedelta(days=1))
    assert _asked(http_mock, "/company-news")[0].startswith("symbol=SMPB")


@pytest.mark.parametrize("status, result", [(429, "skipped"), (401, "failed")])
def test_a_stop_ends_the_run_and_keeps_what_was_answered(http_mock, status, result):
    http_mock.routes.clear()
    http_mock.add("symbol=EXRB&", json.dumps([story(1)]))
    http_mock.add("/company-news", "{}", status=status)
    assert _run(news.COMPANY)["result"] == result
    assert (base.raw_root() / news.COMPANY / DAY.isoformat() / "EXRB.json.gz").exists()
    assert not (base.raw_root() / news.COMPANY / DAY.isoformat() / "SMPB.json.gz").exists()


def test_a_class_share_is_asked_with_a_dot(http_mock, monkeypatch):
    monkeypatch.setattr(news, "names", lambda: ["EXR-B"])
    _company(http_mock, {"EXR.B": [story(1)]})
    _run(news.COMPANY)
    assert [r["ticker"] for r in read.company_news("EXR-B")] == ["EXR-B"]


# ── What both carry ──

def test_only_the_finnhub_host_is_called_and_the_key_is_never_in_a_url(http_mock):
    _market(http_mock, [story(1)])
    _run(news.MARKET)
    _company(http_mock, {"EXRB": [story(1)], "PLHE": [], "SMPB": []})
    _run(news.COMPANY)
    assert all(c.url.host == "finnhub.io" and TEST_KEY not in str(c.url) for c in http_mock.requests)
    assert not any("news.example" in str(c.url) for c in http_mock.requests)        # the article is never fetched


def test_registered_at_market_9_with_needs_and_no_back_read():
    assert serving_versions.SERVING_SCHEMA_VERSION["market"] >= 9
    assert {"market_news", "company_news"} <= set(serving_versions.SHRINKS_BY_CHOICE)
    for name in (news.MARKET, news.COMPANY):
        ds = DATASETS[name]
        assert ds.kind == "market" and ds.providers == ("finnhub",) and ds.starts_by_hand
        with pytest.raises(base.SourceError):
            ds.backfill(None, None, DAY)
    assert DATASETS[news.MARKET].cadence == "hourly" and DATASETS[news.COMPANY].cadence == "daily"
    assert catalog.NEEDS["market.market_news"].providers == catalog.NEEDS["market.company_news"].providers == (
        "finnhub",)


def test_the_names_asked_are_the_watch_lists_the_news_board_reads():
    from revenuechaser.module_news import headlines
    assert news.LISTS == tuple(headlines.LISTS)
