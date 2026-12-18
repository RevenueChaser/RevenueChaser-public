"""The read-only "Option watch + earnings" view (plan v6 PR 4, steps 15-18, A15-A18; avo 11 Dec 2026 15:53:
"Option watch +eranings eklensin").

The view shows exactly the names the options datasets fetch (``names.watch_earnings_names``), why each one is there,
how many have quotes on the newest session, and per name when its stored option data starts and ends. It is no
stored list: nothing writes to it, and an option list that cannot be read is an error, never an empty set.
"""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_watchlists import board, store
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build.options import names

TODAY = date(2026, 12, 11)
VIEW = board.SET_VIEW_ID


def _own() -> str:
    return next(r["list_id"] for r in store.lists() if r["name"] == "Growth")


@pytest.fixture
def setup(monkeypatch):
    import pandas as pd
    monkeypatch.setattr(read, "ticker_bars", lambda *a, **k: pd.DataFrame(
        columns=["ticker", "session_date", "close", "volume"]))
    monkeypatch.setattr(read, "latest_market", lambda *a, **k: {})
    monkeypatch.setattr(read, "market_series", lambda *a, **k: [])
    monkeypatch.setattr(read, "identity", lambda *a, **k: [])
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [
        {"ticker": "EARN", "confirmed": False, "report_date": date(2026, 12, 15)},
        {"ticker": "AAPL", "confirmed": False, "report_date": date(2026, 12, 20)},     # out of date order
        {"ticker": "AAPL", "confirmed": False, "report_date": date(2026, 12, 18)},
        {"ticker": "DONE", "confirmed": True, "report_date": date(2026, 12, 1)}])
    monkeypatch.setattr(read, "option_quote_tickers", lambda *a, **k: ["AAPL", "OUTSIDE"])   # one not in the set
    monkeypatch.setattr(board.calendar, "today_ny", lambda: TODAY)
    store.create_list("Growth")
    store.job_set("option", "AAPL", True, by="test")
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def test_each_name_of_the_set_says_why_it_is_there_and_the_names_are_the_fetchs_own(setup):
    rows = names.watch_earnings_rows(TODAY)
    assert [r["ticker"] for r in rows] == names.watch_earnings_names(TODAY) == ["SPX", "AAPL", "DONE", "EARN"]
    assert {r["ticker"]: r["reasons"] for r in rows} == {
        "SPX": ["always"], "AAPL": ["list", "reports 2026-12-18"], "DONE": ["reported 2026-12-01"],
        "EARN": ["reports 2026-12-15"]}


def test_the_view_shows_the_set_its_size_and_the_served_count_and_opens_on_its_option_state(setup):
    data = board.payload(VIEW)
    assert data["list"]["id"] == VIEW and data["list"]["job"] == "view"
    assert [r["t"] for s in data["sections"] for r in s["rows"]] == names.watch_earnings_names(TODAY)
    assert [r["note"] for r in data["sections"][0]["rows"]] == ["always", "list, reports 2026-12-18",
                                                                 "reported 2026-12-01", "reports 2026-12-15"]
    assert data["list"]["served"] == 1 and data["tab"] == "options" and data["tabs"][0]["key"] == "options"
    row = next(r for r in data["lists"] if r["id"] == VIEW)
    assert row["job"] is True and row["symbols"] == 4
    assert "wl-view" in board.render_html(data)
    own = board.payload(_own())
    assert own["list"]["served"] is None and [t["key"] for t in own["tabs"]][0] == "price"


def test_a_name_with_no_stored_quotes_is_pending_while_another_shows_its_own_first_day(setup, monkeypatch):
    monkeypatch.setattr(read, "option_coverage", lambda tickers: {
        "AAPL": {"first": date(2026, 12, 7), "last": date(2026, 12, 10), "iv_to": date(2026, 12, 11),
                 "iv_source": "ibkr"}})
    monkeypatch.setattr(board.calendar, "latest_complete_session", lambda: date(2026, 12, 11))
    values = setup.get(f"/api/watchlists/{VIEW}/columns/options").get_json()["values"]
    assert values["AAPL"] == {"since": "2026-12-07", "qto": "2026-12-10", "qto_old": True,
                              "ivto": "2026-12-11 · ibkr", "ivto_old": False}
    assert values["EARN"]["since"] == values["SPX"]["since"] == "pending"
    assert values["EARN"]["qto"] is None and values["EARN"]["qto_old"] is False
    assert setup.get(f"/api/watchlists/{_own()}/columns/options").status_code == 404


def test_a_name_with_iv_but_no_quotes_is_pending_with_its_old_iv_date_marked(setup, monkeypatch):
    monkeypatch.setattr(read, "option_coverage", lambda tickers: {"EARN": {"iv_to": date(2026, 12, 9),
                                                                          "iv_source": None}})
    monkeypatch.setattr(board.calendar, "latest_complete_session", lambda: date(2026, 12, 11))
    earn = setup.get(f"/api/watchlists/{VIEW}/columns/options").get_json()["values"]["EARN"]
    assert earn == {"since": "pending", "qto": None, "qto_old": False, "ivto": "2026-12-09", "ivto_old": True}


def test_the_views_other_tabs_read_its_bare_tickers_as_us_listings(setup, monkeypatch):
    """Gemini's review of PR 4: ``columns`` read the view's bare tickers as unsupported, so its Performance,
    Risk, Technicals and Financials tabs were empty."""
    asked = []
    monkeypatch.setattr(board, "_history", lambda tickers, *a, **k: asked.extend(tickers) or {})
    assert setup.get(f"/api/watchlists/{VIEW}/columns/performance").status_code == 200
    assert {"SPX", "AAPL", "EARN"} <= set(asked)


def test_option_coverage_reads_each_tickers_own_first_and_last_session_and_its_last_iv(setup):
    with serving.build("options") as b:
        b.con.execute("CREATE TABLE option_quote (session_date DATE, ticker TEXT)")
        b.con.execute("INSERT INTO option_quote VALUES ('2026-12-07', 'AAPL'), ('2026-12-10', 'AAPL'), "
                      "('2026-12-09', 'NVDA')")
        b.con.execute("CREATE TABLE iv_daily (session_date DATE, ticker TEXT, source TEXT)")
        b.con.execute("INSERT INTO iv_daily VALUES ('2026-12-08', 'AAPL', 'uw'), ('2026-12-10', 'AAPL', 'ibkr')")
        b.swap({"option_quote": 3, "iv_daily": 2})
    found = read.option_coverage(["aapl", "NVDA", "EARN"])
    assert found == {"AAPL": {"first": date(2026, 12, 7), "last": date(2026, 12, 10),
                              "iv_to": date(2026, 12, 10), "iv_source": "ibkr"},
                     "NVDA": {"first": date(2026, 12, 9), "last": date(2026, 12, 9)}}
    assert read.option_coverage([]) == {}


def test_no_write_and_no_export_takes_the_views_id(setup):
    before = len(store.changes(_own()))
    for path, body in ((f"/api/watchlists/{VIEW}/symbol/add", {"symbol": "NASDAQ:NVDA"}),
                       (f"/api/watchlists/{VIEW}/symbol/remove", {"symbol": "AAPL"}),
                       (f"/api/watchlists/{VIEW}/tick/NVDA", {"on": True}),
                       (f"/api/watchlists/{VIEW}", {"name": "Mine"}),
                       (f"/api/watchlists/{VIEW}/delete", {}),
                       (f"/api/watchlists/{VIEW}/section/add", {"name": "X"})):
        answer = setup.post(path, json=body)
        assert answer.status_code == 400 and "read only" in answer.get_json()["error"], path
    assert setup.get(f"/api/watchlists/{VIEW}/export.txt").status_code == 400
    assert store.get_list(VIEW) is None and len(store.changes(_own())) == before
    assert read.watched("option") == {"AAPL"}


def test_an_option_list_that_cannot_be_read_is_an_error_on_the_view_never_an_empty_set(setup, monkeypatch):
    def unreadable(kind):
        raise read.JobListUnreadable("watchlists.duckdb: held")
    monkeypatch.setattr(read, "watched", unreadable)
    page = setup.get(f"/view/module_watchlists?list={VIEW}")
    assert page.status_code == 503 and "could not be read" in page.get_data(as_text=True)
    assert setup.get(f"/api/watchlists/{VIEW}/columns/options").status_code == 503
    other = board.payload(_own())        # the other lists still open; the view's size is unknown
    assert next(r for r in other["lists"] if r["id"] == VIEW)["symbols"] is None
    assert "—" in board.render_html(other)


def test_the_picker_count_never_takes_the_other_lists_down_and_the_guard_leaves_the_option_list_writable(setup,
                                                                                                        monkeypatch):
    def broken(**kw):
        raise RuntimeError("earnings file held")
    monkeypatch.setattr(read, "earnings_events", broken)
    data = board.payload(_own())
    assert next(r for r in data["lists"] if r["id"] == VIEW)["symbols"] is None
    assert setup.post("/api/watchlists/jobs.option/symbol/add", json={"symbol": "NVDA"}).status_code == 200
    assert read.watched("option") == {"AAPL", "NVDA"}


def test_a_dotted_ticker_reads_its_option_data_under_the_spines_spelling(setup, monkeypatch):
    store.job_set("option", "BRK.B", True, by="test")
    monkeypatch.setattr(read, "option_coverage", lambda tickers: {
        t: {"first": date(2026, 12, 7), "last": date(2026, 12, 11)} for t in tickers if t == "BRK-B"})
    monkeypatch.setattr(board.calendar, "latest_complete_session", lambda: date(2026, 12, 11))
    values = setup.get(f"/api/watchlists/{VIEW}/columns/options").get_json()["values"]
    assert values["BRK.B"]["since"] == "2026-12-07" and values["BRK.B"]["qto_old"] is False
