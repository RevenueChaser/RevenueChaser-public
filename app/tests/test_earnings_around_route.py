"""``GET /api/earnings/v2/around`` (C47): the panel's price path is worked out when a name is opened, from the board's own page
and the stores, and starts and writes nothing. Offline; every company and price is invented."""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.module_earnings_radar import around
from revenuechaser.module_earnings_radar.tests import around_rows, radar_rows

ROUTE = "/api/earnings/v2/around"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(runners, "EARNINGS_LATEST", tmp_path / "earnings_radar_latest.html")
    radar_rows.write_page(runners.EARNINGS_LATEST, radar_rows.cards())
    monkeypatch.setattr(dashboard, "_data_version", lambda: "one")
    dashboard._RENDER_MEMO.clear()
    dashboard._EARNINGS_MEMO.clear()
    yield dashboard.app.test_client()
    dashboard._RENDER_MEMO.clear()
    dashboard._EARNINGS_MEMO.clear()


@pytest.fixture
def asked(monkeypatch):
    calls = []
    monkeypatch.setattr(around, "answer", lambda ticker, card: calls.append((ticker, card)) or {"ticker": ticker})
    return calls


def test_the_day_and_the_priced_move_are_the_cards_not_the_browsers(client, asked):
    got = client.get(f"{ROUTE}?ticker=zqaa&day=2020-01-01")
    assert (got.status_code, got.get_json()) == (200, {"ok": True, "ticker": "ZQAA"})
    assert asked == [("ZQAA", {"day": "2026-12-24", "session": "AM", "implied": 6.4, "unconfirmed": False})]
    assert client.get(f"{ROUTE}?ticker=ZQNO").status_code == 200 and asked[1] == ("ZQNO", None), "a name off the page has no card"


def test_an_answer_is_used_again_until_a_store_or_the_card_changes(client, asked, monkeypatch):
    for _ in range(2):
        client.get(f"{ROUTE}?ticker=ZQAA")
    assert len(asked) == 1
    monkeypatch.setattr(dashboard, "_data_version", lambda: "two")
    client.get(f"{ROUTE}?ticker=ZQAA")
    monkeypatch.setattr(dashboard, "_earnings_answer", lambda refresh: {"sections": []})
    client.get(f"{ROUTE}?ticker=ZQAA")
    assert len(asked) == 3


def test_a_failed_read_says_so_and_is_not_kept(client, monkeypatch):
    monkeypatch.setattr(around, "answer", lambda *a: 1 / 0)
    got = client.get(f"{ROUTE}?ticker=ZQAA")
    assert got.status_code == 503 and got.get_json() == {"ok": False, "error": "the stored prices or reports could not be read"}
    monkeypatch.setattr(around, "answer", lambda ticker, card: {"ticker": ticker})
    assert client.get(f"{ROUTE}?ticker=ZQAA").status_code == 200


def test_an_answer_whose_option_days_failed_is_shown_and_read_again(client, monkeypatch):
    flows = [{"reports": [], "failed": True}, None]
    monkeypatch.setattr(around, "answer", lambda ticker, card: {"ticker": ticker, "flow": flows.pop(0)})
    got = [client.get(f"{ROUTE}?ticker=ZQAA").get_json()["flow"] for _ in range(3)]
    assert got == [{"reports": [], "failed": True}, None, None], "the good answer is kept, the failed one is not"


def test_a_bad_ticker_another_site_and_a_write_are_refused(client, asked):
    assert client.get(ROUTE).status_code == 400 and client.get(f"{ROUTE}?ticker=no such").status_code == 400
    assert client.get(f"{ROUTE}?ticker=ZQAA", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post(f"{ROUTE}?ticker=ZQAA", headers={"X-RC-Panel": "cli"}).status_code == 405
    assert asked == []


def test_a_whole_answer_comes_through_and_starts_no_job(client, monkeypatch):
    whole = around.answer
    monkeypatch.setattr(around, "answer", lambda ticker, card: whole(ticker, card, around_rows.TODAY))
    monkeypatch.setattr(dashboard.jobs, "submit", lambda *a, **k: 1 / 0)
    with around_rows.stores():
        got = client.get(f"{ROUTE}?ticker=ZQAA").get_json()
    assert got["ok"] and len(got["reports"]) == 8 and got["coming"]["day"] == "2026-12-24"
