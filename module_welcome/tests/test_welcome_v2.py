"""What v2's Welcome reads (``/api/welcome/v2``): the header and the cards of v1's page, in v1's words and order."""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.core import rawstore
from revenuechaser.module_welcome import report, v2_split

from . import welcome_rows as rows

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "today" / "today.sample.json"
#: What the screen reads and never prints as it is.
SILENT = {"ok", "now", "sessions", "tone", "dir", "key", "spark", "headline_id", "published_at", "run_at", "lane", "url",
          "group", "sentiment", "mine", "dots_label", "spark_label", "option"}


@pytest.fixture(autouse=True)
def ipos(monkeypatch):
    monkeypatch.setattr(report, "ipo_rows", rows.ipos)


@pytest.fixture
def day():
    rows.news()
    rows.board()


def _texts(part, key: str = "") -> list[str]:
    if key in SILENT:
        return []
    if key == "badge":
        return part[1:3] if part else []        # its class and its hover text stand in v1's tags
    if isinstance(part, dict):
        return [t for k, v in part.items() for t in _texts(v, k)]
    if isinstance(part, list):
        return [t for v in part for t in _texts(v)]
    return [part] if isinstance(part, str) and part else []


def _page(now: float, watchlist: set[str]) -> str:
    """The words of v1's page, tags out."""
    body = report.render_html(now, watchlist=watchlist).split("<body>")[1].split("<script>")[0]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body)))


@pytest.mark.parametrize(("ahead", "mine"), [(0, rows.MINE), (3 * 86400, set())])
def test_every_word_of_the_answer_stands_on_v1s_page(day, ahead, mine):
    now = rows.NOW + ahead
    page = _page(now, mine)
    missing = [t for t in _texts(v2_split.answer(mine, now)) if re.sub(r"\s+", " ", t) not in page]
    assert missing == []


def test_every_word_of_v1s_cards_stands_in_the_answer(day):
    """The other way round: what v1 prints and the answer does not hold is only a heading, a button or a separator."""
    left = _page(rows.NOW, rows.MINE).split("RevenueChaser · Today")[1].split(report.FOOT)[0]
    heads = ("US session", "Economic calendar · today", "Highlight ·", "Next up", "Forecast", "Previous", "News board →", "Latest headlines", "on my list",
             "Earnings · today and the next trading day", "Earnings Radar →", "Market · last close", "Data freshness · the builder's files", "Settings →")
    spark = [t["spark_label"] for t in v2_split.answer(rows.MINE, rows.NOW)["market"]["tiles"]]
    # The longest first: a tile's value stands inside its line's words, and "News board" inside the button's.
    # v1 keeps NO_HEADLINES hidden while there are headlines.
    for text in sorted((*_texts(v2_split.answer(rows.MINE, rows.NOW)), *spark, *heads, report.NO_HEADLINES), key=len, reverse=True):
        left = left.replace(re.sub(r"\s+", " ", text), " ")
    assert re.sub(r"[\s·]", "", left) == ""


def test_an_empty_store_says_why_in_v1s_words():
    a = v2_split.answer(set(), rows.NOW)
    assert a["calendar"]["empty"] == "The News board is not built yet." and a["headlines"]["empty"] == "No headline in the last 24 hours."
    assert a["earnings"]["empty"] and a["files"]["empty"] and a["market"]["empty"].startswith("No stored close")
    assert len(a["sessions"]) == report.SESSION_DAYS


def test_an_x_post_carries_the_badge_of_v1s_page(day):
    post = next(r for r in v2_split.answer(rows.MINE, rows.NOW)["headlines"]["rows"] if r["lane"] == "x")
    assert post["badge"][1:3] == ["✓", "X id"] and post["kind"] == "level" and post["tickers"] == []
    assert "level ✓ X id" in _page(rows.NOW, rows.MINE)


@pytest.mark.parametrize("stored", [True, False])
def test_the_route_answers_the_owners_names_and_writes_nothing(stored, monkeypatch):
    monkeypatch.setattr(runners, "_load_watchlist", lambda: rows.MINE)
    monkeypatch.setattr(v2_split.time, "time", lambda: rows.NOW)
    store = rawstore.board_db_path("welcome").parent
    if stored:
        rows.news()
        rows.board()

    def held():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(store.rglob("*")) if p.is_file()}

    before = held()
    r = dashboard.app.test_client().get("/api/welcome/v2")
    assert r.status_code == 200 and r.get_json()["ok"] is True
    mine = {x["ticker"] for d in r.get_json()["earnings"]["days"] for x in d["rows"] if x["mine"]}
    assert mine == (rows.MINE if stored else set())
    assert held() == before


def test_the_sample_of_the_web_and_phone_tests_is_what_the_server_answers():
    """Written from ``welcome_rows.answers``; a change of the answer shows here, and the file is written again."""
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == json.loads(json.dumps(rows.answers(v2_split)))
