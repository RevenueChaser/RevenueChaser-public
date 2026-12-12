"""The stock list works per stock (plan v6 PR 3, step 13, A14; avo 11 Dec 2026 21:04-21:05: "Job.stock hissesinin
ozelliklerine sahip bir tane daha kuralim", "hisse bazli ekleyip").

One name added on the list's page or by the bookmark reaches every reader the list's label names: the jobs'
``read.watched("stock")``, the boards' ``read.picked()`` (Earnings, Welcome, News), the daily prices fetch's
``watchlist`` group and the prices build's keep set. The ticker is on no list of avo's own, so nothing but the stock
list can be the reason it shows up. Taken off again, the list stays marked and reads as an empty set: no reader fails.
"""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.module_watchlists import board, store
from revenuechaser.rcdata import read
from revenuechaser.rcdata.build import base, prices
from revenuechaser.rcdata.build.prices import universe

NAME = "OKLO"                     # on no own list below, not a benchmark, not on the map


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(prices, "rotation", lambda: ())       # the map list is not what this test is about
    dashboard.app.config["TESTING"] = True
    own = store.create_list("Growth")
    store.add_symbol(own, "NASDAQ:NVDA", section_id=store.DEFAULT_SECTION, by="test")
    return panel_test_client(dashboard.app)


def _reaches_every_reader() -> None:
    assert NAME not in read.job_list("")                                       # not through an own list
    assert NAME in read.watched("stock")
    assert NAME in read.picked() and "NVDA" in read.picked()
    asked = [r["ticker"] for r in prices.scope(rows=[], want=base.Scope(include=("watchlist",)))]
    assert asked == [NAME]
    assert NAME in universe.kept_beside()


def test_the_stock_list_says_what_it_feeds_and_one_name_reaches_every_reader_by_page_and_by_bookmark(client):
    # The label names exactly the readers proven below (A14): no LEAPS, which reads no list.
    spec = board.JOB_LISTS["jobs.stock"]
    assert spec["name"] == "Stock watch · prices, Earnings, News"
    assert all(w in spec["description"] for w in ("prices build keeps", "daily prices fetch", "Earnings", "Welcome",
                                                   "News"))
    assert "LEAPS" not in spec["name"] + spec["description"]

    ways = {
        "page": (lambda: client.post("/api/watchlists/jobs.stock/symbol/add", json={"symbol": NAME}),
                 lambda: client.post("/api/watchlists/jobs.stock/symbol/remove", json={"symbol": NAME})),
        "bookmark": (lambda: client.post(f"/api/watchlists/jobs.stock/tick/{NAME}", json={"on": True}),
                     lambda: client.post(f"/api/watchlists/jobs.stock/tick/{NAME}", json={"on": False})),
    }
    for how, (on, off) in ways.items():
        answer = on()
        assert answer.status_code == 200, (how, answer.get_json())
        _reaches_every_reader()

        assert off().status_code == 200, how
        assert read.watched("stock") == set(), how            # still marked: an empty set, never an error
        assert read.picked() == {"NVDA"}, how
        assert prices.scope(rows=[], want=base.Scope(include=("watchlist",))) == [], how
        assert universe.kept_beside() == set(prices.BENCHMARKS), how
