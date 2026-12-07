"""Every route that takes a ticker validates it (M8 / ADR-X1, #144).

An unvalidated ``/run/quick`` ticker became a file name outside ``.cache/``
(``{ticker}_report.html``), a ``ticker_payload_cache`` key and raw markup. The
shape is ``app/dashboard.py::_valid_ticker`` (``[A-Z0-9][A-Z0-9.\\-]{0,9}`` after
strip and upper-case), the same one the client combobox accepts.

Also the other route-level items of the same lane: the Flask ``.html.j2`` pages render autoescaped (F7);
``/run/uw`` is gone with the UW Interaction board (avo 7 Dec 2026).
"""
from __future__ import annotations

import pytest

from revenuechaser.app import dashboard
from revenuechaser.core.tests.panel_client import panel_test_client

_BAD = [".", "..", "-", "---", "../../X", "..\\..\\X", "<x>", "X<IMG SRC=X ONERROR=ALERT(1)>", "A/B", "TOOLONGTICKER"]


@pytest.fixture
def client():
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


@pytest.fixture
def submitted(monkeypatch):
    seen = []
    monkeypatch.setattr(dashboard.jobs, "submit",
                        lambda module, params: seen.append((module, params)) or "stubjob")
    return seen


class TestRunQuick:
    @pytest.mark.parametrize("ticker", _BAD)
    def test_bad_ticker_is_400_and_no_job(self, client, submitted, ticker):
        r = client.post("/run/quick", data={"ticker": ticker})
        assert r.status_code == 400
        assert r.get_json()["ok"] is False
        assert submitted == []

    @pytest.mark.parametrize("ticker", ["brk.b", "AAC-UN", " wfc-pa ", "BESS-WT"])
    def test_real_symbols_still_run(self, client, submitted, ticker):
        r = client.post("/run/quick", data={"ticker": ticker})
        assert r.status_code == 202
        assert submitted == [("quick", {"ticker": ticker.strip().upper()})]


class TestFinancialsRefresh:
    @pytest.mark.parametrize("ticker", _BAD)
    def test_bad_ticker_is_400_and_nothing_renders(self, client, monkeypatch, ticker):
        calls = []
        monkeypatch.setattr(dashboard.runners, "run_quick_cached",
                            lambda ticker=None: calls.append(ticker))
        r = client.get("/view/module_financials", query_string={"refresh": "1", "ticker": ticker})
        assert r.status_code == 400
        assert calls == []


class TestWatchlistToggle:
    @pytest.mark.parametrize("ticker", ["<x>", "X<IMG SRC=X ONERROR=ALERT(1)>", "TOOLONGTICKER", "A B", "..", "-"])
    def test_bad_ticker_is_400_and_the_watchlist_is_untouched(self, client, rawstore_tmp_db, ticker):
        from urllib.parse import quote

        from revenuechaser.core import rawstore
        r = client.post("/api/watchlist/toggle/" + quote(ticker, safe=""))
        assert r.status_code == 400
        assert r.get_json()["ok"] is False
        assert rawstore.load_watchlist() == set()


class TestSettingsLookup:
    """GET /api/settings/lookup/<t>: the Database tab's Ticker lookup, served files only (#715)."""

    @pytest.mark.parametrize("ticker", ["<x>", "X<IMG SRC=X ONERROR=ALERT(1)>", "TOOLONGTICKER"])
    def test_bad_ticker_is_400(self, client, monkeypatch, ticker):
        from urllib.parse import quote

        from revenuechaser.module_settings import ticker_lookup
        calls = []
        monkeypatch.setattr(ticker_lookup, "lookup", lambda t: calls.append(t))
        r = client.get("/api/settings/lookup/" + quote(ticker, safe=""))
        assert r.status_code == 400
        assert r.get_json() == {"ok": False, "error": "bad ticker"}
        assert calls == []

    def test_a_failed_read_is_a_500_not_an_unknown_ticker(self, client, monkeypatch):
        """DF98: a read error must not look like the 404 an unknown ticker gets."""
        from revenuechaser.module_settings import ticker_lookup

        def boom(t):
            raise RuntimeError("database is locked")
        monkeypatch.setattr(ticker_lookup, "lookup", boom)
        r = client.get("/api/settings/lookup/AAPL")
        assert r.status_code == 500
        assert r.get_json()["error"] == "serving read failed"

    def test_an_unknown_ticker_is_still_a_404(self, client, monkeypatch):
        from revenuechaser.module_settings import ticker_lookup
        monkeypatch.setattr(ticker_lookup, "lookup", lambda t: None)
        assert client.get("/api/settings/lookup/ZZZZ").status_code == 404

    def test_the_old_store_route_is_gone(self):
        """Not "it 404s" (an unseeded store answered that too): the rule itself is off the url map."""
        rules = {str(r) for r in dashboard.app.url_map.iter_rules()}
        assert "/api/settings/ticker/<ticker>" not in rules
        assert "/api/settings/lookup/<ticker>" in rules


class TestUwInteractionRemoved:
    """The UW Interaction (lab) board is gone (avo 7 Dec 2026): no route, no tab, no job, no module."""

    def test_no_run_route(self):
        rules = {str(r) for r in dashboard.app.url_map.iter_rules()}
        assert "/run/uw" not in rules

    def test_no_tab_and_no_job(self):
        assert "module_uw_interaction" not in {t.get("key") for t in dashboard.TABS}
        assert "module_uw_interaction" not in dashboard.NAV_ICONS
        assert "uw" not in dashboard.jobs.registered()

    def test_no_module(self):
        import importlib.util
        assert importlib.util.find_spec("revenuechaser.module_uw_interaction") is None


class TestFlaskJ2Templates:
    """F7 trap 2: Flask autoescapes only .html/.htm/.xml/.xhtml/.svg, so the
    ``.html.j2`` pages rendered raw through ``render_template``."""


    def test_empty_view_escapes_the_label(self):
        with dashboard.app.test_request_context("/"):
            body = dashboard._empty_view("x<b>y")
        assert "X&lt;B&gt;Y" in body
        assert "<B>" not in body
