"""What v2's LEAPS screen reads (``/api/leaps/v2``, #1238): v1's own payload, with the words v1 writes on the server."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.app import dashboard
from revenuechaser.module_leaps import board
from revenuechaser.module_leaps.tests.test_leaps_board_746 import stored, uw_env  # noqa: F401
from revenuechaser.rcdata.tests.conftest import http_mock, market_roots  # noqa: F401
from revenuechaser.rcdata.tests.options_fixture import SESSION

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "leaps" / "leaps.sample.json"


@pytest.fixture(autouse=True)
def fresh_memo():
    dashboard._RENDER_MEMO.clear()
    yield
    dashboard._RENDER_MEMO.clear()


def _get(query: str = "") -> dict:
    r = dashboard.app.test_client().get("/api/leaps/v2" + query)
    assert r.status_code == 200
    return r.get_json()


def _shape(answer: dict) -> dict:
    """The key sets the screen reads: the answer's, a session's, a contract's and a print's."""
    lists = {k: sorted(set().union(*map(set, answer[k]))) for k in ("sessions", "rows", "prints") if answer.get(k)}
    return {"answer": sorted(answer), **lists}


def test_the_answer_is_v1s_payload_with_v1s_words(stored):  # noqa: F811
    body, page = _get(), board.render_html(board.payload())
    data = json.loads(json.dumps(board.payload()))
    assert {k: body[k] for k in data if k != "sessions"} == {k: v for k, v in data.items() if k != "sessions"}
    assert body["scope"] in page and body["print_floors"] == [100_000, 250_000, 1_000_000]
    assert [f'{s["label"]}</option>' in page for s in body["sessions"]] == [True]
    assert body["sessions"][0]["label"].endswith("6 contracts · UW")


def test_another_session_is_read_by_its_date_and_an_unknown_one_is_the_newest(stored, monkeypatch):  # noqa: F811
    asked = []
    real = board.payload
    monkeypatch.setattr(board, "payload", lambda d=None: asked.append(d) or real(d))
    assert _get(f"?session={SESSION}")["session"] == _get("?session=2020-01-02")["session"] == SESSION.isoformat()
    assert _get("?session=../x")["session"] == SESSION.isoformat()
    assert asked == [SESSION, date(2020, 1, 2), None]


def test_no_session_yet_says_what_v1s_empty_page_says(market_roots):  # noqa: F811
    body = _get()
    page = dashboard.app.test_client().get("/view/module_leaps").get_data(as_text=True)
    assert body["session"] is None and body["message"] in page
    assert body["hint"].startswith("This board reads far-dated contracts") and "Issue #746" in page


def test_the_help_is_v1s_in_plain_text():
    lines = board._help_lines()
    assert len(lines) == board.HELP_TEXT.count("<p>") == 8
    assert lines[0].startswith("Opened share = (next session's open interest − open interest)")
    assert not any("<" in line for line in lines)
    assert board.HELP_TEXT in board.HELP


def test_the_web_sample_has_the_shape_of_the_answer(stored):  # noqa: F811
    """The screen's tests run on an invented sample; a key the server drops or adds shows here."""
    sample, body = json.loads(SAMPLE.read_text(encoding="utf-8")), _get()
    assert _shape(sample["uw"])["answer"] == _shape(body)["answer"]
    assert _shape(sample["uw"])["sessions"] == _shape(body)["sessions"]
    assert set(_shape(sample["uw"])["rows"]) >= set(_shape(body)["rows"])
    assert set(_shape(sample["newest"])["rows"]) - set(_shape(body)["rows"]) <= {"lev"}
    assert sorted(sample["nothing"]) == ["help", "hint", "message", "ok", "session"]
    assert sample["newest"]["help"] == body["help"]


def test_named_tickers_narrow_the_rows_and_change_nothing_else(stored):  # noqa: F811
    """The v2 ticker page asks for one name; the counts stay the whole session's, and no name means the board's own page."""
    whole, one = board.payload(), board.payload(tickers=["NVDA"])
    assert one["rows"] == [r for r in whole["rows"] if r["t"] == "NVDA"] and len(one["rows"]) == 2
    assert one["prints"] == [p for p in whole["prints"] if p["t"] == "NVDA"]
    assert {k: v for k, v in one.items() if k not in ("rows", "prints")} == {k: v for k, v in whole.items() if k not in ("rows", "prints")}
    assert board.payload(tickers=["ZZZZ"])["rows"] == [] and board.payload(tickers=None) == whole


def test_the_columns_counted_for_grafana_home_are_the_pages(stored):  # noqa: F811
    """``app/column_fill.py`` (#2910) counts the values in the store, not in the page's rows."""
    from revenuechaser.app import column_fill
    rows, counts = board.payload()["rows"], column_fill.count("module_leaps")
    shown = {"premium": "prem", "volume": "vol", "open_interest": "oi", "opened_share": "share"}
    for table, page in counts.items():
        assert page["rows"] == len(rows) == 6
        assert {c: n for c, (_, n) in page["cols"].items()} == {c: sum(r[shown[c]] is not None for r in rows) for c in page["cols"]}, table
    assert 0 < counts["matched"]["cols"]["opened_share"][1] < 6          # the stale contract has none
