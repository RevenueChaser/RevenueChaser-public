"""The v2 Watch lists screen's read (avo 12 Dec 2026 18:37: "En sonunda RC V2 ye watchlist panosunu ekle").

``GET /api/watchlists/<list_id>/board`` hands v2 the payload the v1 page draws and the board's column table, so v2
keeps no second copy of either; it writes nothing.
"""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_watchlists import board, store
from revenuechaser.rcdata import read


@pytest.fixture
def client(monkeypatch):
    import pandas as pd
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: pd.DataFrame(
        columns=["ticker", "session_date", "close", "volume"]))
    monkeypatch.setattr(read, "latest_market", lambda *a, **k: {})
    monkeypatch.setattr(read, "market_series", lambda *a, **k: [])
    monkeypatch.setattr(read, "identity", lambda *a, **k: [])
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [])
    monkeypatch.setattr(read, "option_quote_tickers", lambda *a, **k: [])
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def test_the_board_read_gives_v2_the_v1_payload_and_the_column_table_and_writes_nothing(client):
    assert client.get("/api/watchlists/anything/board").status_code == 404      # no list made yet
    store.create_list("Growth")
    own = next(r["list_id"] for r in store.lists() if r["name"] == "Growth")
    store.add_symbol(own, "NASDAQ:NVDA")
    before = len(store.changes(own))
    answer = client.get(f"/api/watchlists/{own}/board").get_json()
    assert answer["ok"] and answer["payload"]["list"]["id"] == own
    assert [r["sym"] for s in answer["payload"]["sections"] for r in s["rows"]] == ["NASDAQ:NVDA"]
    assert answer["columns"]["price"][0] == ["t", "Symbol", None, "sym"]
    assert set(answer["columns"]) == set(board.COLUMNS)
    stale = client.get("/api/watchlists/gone/board").get_json()["payload"]      # an old link opens the first list
    assert stale["asked"] == "gone"
    assert len(store.changes(own)) == before


def test_an_option_list_that_cannot_be_read_is_a_503_on_the_board_read(client, monkeypatch):
    store.create_list("Growth")
    def unreadable(kind):
        raise read.JobListUnreadable("watchlists.duckdb: held")
    monkeypatch.setattr(read, "watched", unreadable)
    answer = client.get(f"/api/watchlists/{board.SET_VIEW_ID}/board")
    assert answer.status_code == 503 and not answer.get_json()["ok"]
