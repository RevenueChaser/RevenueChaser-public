"""Which board each job feeds (app/activity.py), for the Grafana boards; the Activity page itself closed on 11 Nov 2026."""
from __future__ import annotations

import pytest

from revenuechaser.app import activity
from revenuechaser.app.dashboard import app
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import read as wl_read


@pytest.fixture()
def client():
    return panel_test_client(app)




def test_a_board_feeds_on_a_table_only_by_its_whole_name(monkeypatch):
    from revenuechaser.core import automations
    entry = automations.AutomationEntry(name="RC-Test", label="t", args=(), time="01:00", description="",
                                        tables_written=("bars",))
    monkeypatch.setattr(automations, "REGISTRY", (entry,))
    monkeypatch.setattr(activity, "_board_code", lambda: {"module_a": 'q("price_bars")', "module_b": 'read("bars")'})
    got = activity.job_boards()
    assert [b["key"] for b in got["boards"] if b["jobs"]] == ["module_b"]


def test_a_boards_own_nightly_fetch_stands_under_that_board_in_menu_order():
    """avo, 17 Nov 2026: the four board Fetch jobs write no table, so they were all under System; each belongs to the
    board it fetches, and the boards keep the menu's order."""
    got = activity.job_boards()
    by_key = {b["key"]: b["jobs"] for b in got["boards"]}
    for name, key in (("RC-Fetch-AsymmetricGrowth", "module_asymmetric_growth"), ("RC-Fetch-Swing", "module_swing_potential"),
                      ("RC-Fetch-Fundamentals", "module_fundamentals"), ("RC-Fetch-Co-movement", "module_comovement"),
                      ("RC-Fetch-SectorRotation", "module_sector_rotation"),
                      ("RC-Fetch-EarningsRadar", "module_earnings_radar"),
                      ("RC-Record-EarningsRadar", "module_earnings_radar")):
        assert name in by_key[key], name
        assert name not in by_key[activity.SYSTEM], name
        assert got["jobs"][name]["boards"] == [key]
    from revenuechaser.app import dashboard
    menu = [t["key"] for t in dashboard.TABS if t.get("type") == "tab"]
    keys = [b["key"] for b in got["boards"] if b["key"] != activity.SYSTEM]
    assert keys == sorted(keys, key=menu.index)
    assert got["boards"][-1]["key"] == activity.SYSTEM


def test_pressed_runs_count_per_board_and_others_are_system():
    rows = [{"module": "module_news", "status": "done", "started_at": 10.0},
            {"module": "module_news", "status": "failed", "started_at": 20.0},
            {"module": "settings_refresh", "status": "lost", "started_at": 5.0}]
    got = activity.pressed_by_board(rows)
    assert got["module_news"] == {"runs": 2, "last": 20.0, "bad": 1}
    assert got[activity.SYSTEM]["bad"] == 1


def test_the_boards_route_answers_the_grouping_with_the_pressed_counts(client):
    body = client.get("/api/activity/boards").get_json()
    assert body["ok"] and body["boards"][-1]["key"] == activity.SYSTEM
    assert all({"runs", "last", "bad"} <= set(b["pressed"]) for b in body["boards"])


def test_add_never_removes_and_remove_never_adds(client):
    from revenuechaser.rcdata import ops
    r = client.post("/api/watchlist/option/add/nvda").get_json()
    assert r["ok"] and r["added"] is True and r["ticker"] == "NVDA"
    assert client.post("/api/watchlist/option/add/NVDA").get_json()["added"] is False
    assert [w["ticker"] for w in wl_read.watchlists()["option"]] == ["NVDA"], "a second Add keeps the name"
    assert client.post("/api/watchlist/nope/add/NVDA").status_code == 404
    assert client.post("/api/watchlist/option/add/bad%20t").status_code == 400


def test_the_activity_page_is_closed_and_its_address_leads_to_settings(client):
    from revenuechaser.app import dashboard
    assert "activity" not in {t.get("key") for t in dashboard.TABS}
    r = client.get("/view/activity")
    assert r.status_code == 302 and r.headers["Location"].endswith("/view/module_settings")
    assert not hasattr(activity, "render_page")


def test_the_table_rule_runs_once_for_the_same_code_and_registry(monkeypatch):
    """12 Dec 2026 (avo, "ne kadar kazanirsak"): the regex pass over every board's code took 0.5 s a call; the same
    code and registry answer from the first pass, and each answer's lists are its own."""
    from revenuechaser.core import automations
    entry = automations.AutomationEntry(name="RC-Test", label="t", args=(), time="01:00", description="",
                                        tables_written=("bars",))
    monkeypatch.setattr(automations, "REGISTRY", (entry,))

    class Code(dict):
        reads = 0

        def items(self):
            Code.reads += 1
            return super().items()

    code = Code({"module_b": 'read("bars")'})
    monkeypatch.setattr(activity, "_board_code", lambda: code)
    first = activity.job_boards()
    first["jobs"]["RC-Test"]["boards"].append("changed")
    second = activity.job_boards()
    assert Code.reads == 1
    assert second["jobs"]["RC-Test"]["boards"] == ["module_b"]
    monkeypatch.setattr(activity, "_board_code", lambda: Code({"module_a": 'q("bars")'}))   # new code: worked anew
    assert activity.job_boards()["jobs"]["RC-Test"]["boards"] == ["module_a"]
