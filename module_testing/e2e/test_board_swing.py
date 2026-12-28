"""Swing board, end to end (#145 U21): on an empty store a Refresh and a plain load say so and ask no provider.

The empty-universe case is the one that used to call the Yahoo screener from a GET. One more test runs the page's own
script on a card with no R:R. A scan with stored rows is not run here: the Fetch and Refresh of a screener on the
real server are tested on Asymmetric Growth (``test_board_asymmetric_growth.py``).
"""
from __future__ import annotations


def _refresh(dashboard):
    return dashboard.view("module_swing_potential", refresh=True)


class TestEmptyUniverse:
    def test_refresh_with_no_stored_universe_says_so_and_calls_nothing(self, dashboard, provider_routes):
        before = provider_routes.request_count
        r = _refresh(dashboard)
        assert r.status_code == 200
        assert "No stored universe yet" in r.text and "The identity build writes it" in r.text
        assert "[DEMO/FIXTURE]" not in r.text
        assert dashboard.yf_calls() == [], "a Refresh reached the Yahoo screener"
        assert provider_routes.request_count == before

    def test_a_plain_load_with_no_artifact_does_the_same(self, dashboard):
        """The plain-load self-heal shares the Refresh path (``_MODEL_ONLY_RENDERERS``)."""
        r = dashboard.view("module_swing_potential")
        assert r.status_code == 200
        assert "No stored universe yet" in r.text
        assert dashboard.yf_calls() == []


def test_a_card_with_no_rr_shows_na(tmp_path):
    """#384 SW-S2 (DF81): a null R:R shows "R:R n/a" and no slider, never a made-up 2.0."""
    from revenuechaser.core.tests.board_js import run_board_js
    from revenuechaser.module_swing_potential.pipeline import build_payload
    from revenuechaser.module_swing_potential.report import render_swing_dashboard
    gate = {"passed": True, "score": "1/1", "rules": [{"id": "r", "passed": True, "actual": 1.0}]}
    p = build_payload([], run_stats={})
    p["is_fixture"] = False
    p["candidates"] = [{
        "ticker": "ZETA", "name": "Zeta Corp", "sector": "Tech", "price": 10.0, "change_1w": 0.01,
        "change_1m": 0.01, "market_cap": 2e9, "themes": [], "index": [], "earnings_date": None,
        "quality": 80, "rs_rating": 90, "entry": 10.0, "target": None, "stop": None, "rr": None, "atr": 0.5,
        "methods": ["minervini"], "bucket": "minervini", "direction_ok": True,
        "gates": {k: gate for k in ("minervini", "weinstein", "qullamaggie", "direction")}}]
    grid = run_board_js(render_swing_dashboard(p),
                        "console.log(JSON.stringify(_els['grid'].innerHTML));", tmp_path)
    assert "R:R <b>n/a</b>" in grid
    assert 'type="range"' not in grid
