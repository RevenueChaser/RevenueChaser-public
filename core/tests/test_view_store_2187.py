"""#2187 (avo 13 Dec 2026, "4B", "8A", "5A"): saved views of the v2 screens, and Value Chain's model-only REFRESH.

Plan: claude-coordinator ``repos/revenuechaser/_V2plan/plans/2026-12-13_1205_claude-b_v2-toolbar-plan.md`` (Fable,
Grok AGREED). A view is one append-only row of ``board_setting_change`` under ``v2_views:<screen>``; a delete is a
NULL row; nothing a scan or a job reads changes.
"""
from __future__ import annotations

import json

import pytest

from revenuechaser.core import settings_store, view_store
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import ops

FUND = "module_fundamentals"
GOOD_FUND = {"v": 1, "screen": {"tab": "Quality growth", "sort": {"key": "ro40", "direction": "desc"},
                                "filters": {"index": "sp500", "q": ""}, "query": "", "thresholds": {"ROIC_MIN": 0.15}}}
GOOD_DASH = {"v": 1, "screen": {"layout": [{"i": "ag-top", "x": 0, "y": 0, "w": 6, "h": 12},
                                           {"i": "price-history", "x": 6, "y": 0, "w": 6, "h": 12}]}}


@pytest.fixture(params=["configured", "sqlite"])
def backend(request):
    if request.param == "sqlite":
        request.getfixturevalue("sqlite_ops")
    return ops.backend()


def test_save_replace_delete_round_trip_keeps_every_row(backend):
    first = view_store.save(FUND, "Gün sonu", GOOD_FUND, by="avo")
    assert view_store.views(FUND) == {"Gün sonu": GOOD_FUND}
    changed = {**GOOD_FUND, "screen": {**GOOD_FUND["screen"], "query": "nvda"}}
    second = view_store.save(FUND, "Gün sonu", changed, by="avo")
    assert second > first and view_store.views(FUND) == {"Gün sonu": changed}
    assert view_store.delete(FUND, "Gün sonu", by="avo") is not None
    assert view_store.views(FUND) == {}
    assert view_store.delete(FUND, "Gün sonu", by="avo") is None          # nothing left: nothing written
    rows = ops.setting_changes(view_store.board(FUND))
    assert len(rows) == 3 and rows[-1]["value_text"] is None and rows[-1]["value"] is None


def test_a_view_row_is_invisible_to_every_saved_board(backend):
    before = {b: settings_store.overrides(b) for b in settings_store.SAVEABLE}
    view_store.save(FUND, "a", GOOD_FUND, by="avo")
    view_store.save("dashboard", "a", GOOD_DASH, by="avo")
    assert {b: settings_store.overrides(b) for b in settings_store.SAVEABLE} == before


@pytest.mark.parametrize("name", ["", " ", "x" * 41, "Default", "default", "-lead", "a/b", "a?b", "a\nb"])
def test_a_bad_name_is_refused(backend, name):
    with pytest.raises(view_store.ViewError):
        view_store.save(FUND, name, GOOD_FUND, by="avo")
    assert ops.setting_changes(view_store.board(FUND)) == []


@pytest.mark.parametrize("view", [
    None, [], {"v": 2, "screen": {}}, {"v": 1}, {"v": 1, "screen": {}, "density": "tight"},
    {"v": 1, "screen": {"layout": []}}, {"v": 1, "screen": {"hidden": []}},
    {"v": 1, "screen": {"thresholds": {"ROIC_MIN": float("nan")}}},
    {"v": 1, "screen": {"thresholds": {"a b": 1}}},
    {"v": 1, "screen": {"thresholds": {"ROIC_MIN": True}}},
    {"v": 1, "screen": {"filters": {"evil": 1}}},
    {"v": 1, "screen": {"sort": {"key": "x", "direction": "up"}}},
    {"v": 1, "screen": {"tab": "x" * 61}},
    {"v": 1, "screen": {"query": "x" * 9000}},
])
def test_a_bad_fundamentals_view_is_refused_and_nothing_is_written(backend, view):
    with pytest.raises(view_store.ViewError):
        view_store.save(FUND, "v", view, by="avo")
    assert ops.setting_changes(view_store.board(FUND)) == []


@pytest.mark.parametrize("item", [
    {"i": "ag-top", "x": -1, "y": 0, "w": 6, "h": 12},       # x below 0
    {"i": "ag-top", "x": 12, "y": 0, "w": 1, "h": 12},       # x past the last column
    {"i": "ag-top", "x": 0, "y": 0, "w": 0, "h": 12},        # w below 1
    {"i": "ag-top", "x": 0, "y": 0, "w": 13, "h": 12},       # w over 12
    {"i": "ag-top", "x": 7, "y": 0, "w": 6, "h": 12},        # x + w over 12
    {"i": "ag-top", "x": 0, "y": -1, "w": 6, "h": 12},       # y below 0
    {"i": "ag-top", "x": 0, "y": 201, "w": 6, "h": 12},      # y over the cap
    {"i": "ag-top", "x": 0, "y": 0, "w": 6, "h": 0},         # h below 1
    {"i": "ag-top", "x": 0, "y": 0, "w": 6, "h": 61},        # h over the cap
    {"i": "ag-top", "x": 0.5, "y": 0, "w": 6, "h": 12},      # not an integer
    {"i": "AG TOP", "x": 0, "y": 0, "w": 6, "h": 12},        # not a panel id
    {"i": "ag-top", "x": 0, "y": 0, "w": 6, "h": 12, "z": 1},  # an extra key
])
def test_each_grid_bound_is_enforced(backend, item):
    with pytest.raises(view_store.ViewError):
        view_store.validate("dashboard", {"v": 1, "screen": {"layout": [item]}})


def test_path_values_follow_the_door_segment_rule_and_focal_may_be_null():
    view_store.validate("module_value_chain", {"v": 1, "screen": {"focal": None, "allEvidence": False}})
    view_store.validate("module_value_chain", {"v": 1, "screen": {"focal": "BRK.B"}})
    view_store.validate("module_watchlists", {"v": 1, "screen": {"list": "wl-1", "tab": "price"}})
    for bad in ({"focal": "A/B"}, {"focal": "x y"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_value_chain", {"v": 1, "screen": bad})
    for bad in ({"list": "../x"}, {"tab": "Price tab"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_watchlists", {"v": 1, "screen": bad})
    # Fundamentals' tab is a title, not a path value: a space is fine.
    view_store.validate(FUND, {"v": 1, "screen": {"tab": "Quality growth"}})


def test_the_cap_of_thirty_views_refuses_a_new_name_but_replaces_an_old_one(backend):
    for n in range(view_store.VIEWS_MAX):
        view_store.save(FUND, f"v{n}", GOOD_FUND, by="avo")
    with pytest.raises(view_store.ViewError):
        view_store.save(FUND, "one more", GOOD_FUND, by="avo")
    view_store.save(FUND, "v0", GOOD_FUND, by="avo")                       # a replace is not a new view
    assert len(view_store.views(FUND)) == view_store.VIEWS_MAX


def test_the_size_cap_is_enforced_at_eight_kilobytes():
    filters = {"q": "x" * 8200}
    with pytest.raises(view_store.ViewError):
        view_store.validate(FUND, {"v": 1, "screen": {"filters": filters}})


# ── the routes ──────────────────────────────────────────────────────────────

@pytest.fixture
def client(rawstore_tmp_db):
    from revenuechaser.app import dashboard
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


LOGIN = {"Tailscale-User-Login": "avo@tailnet.invalid"}


def test_routes_save_list_delete_and_record_who(client):
    assert client.get(f"/api/settings/views/{FUND}").get_json() == {"ok": True, "screen": FUND, "views": {}}
    r = client.post(f"/api/settings/views/{FUND}/save", json={"name": "Sabah", "view": GOOD_FUND}, headers=LOGIN)
    assert r.status_code == 200 and r.get_json()["views"] == {"Sabah": GOOD_FUND}
    assert ops.setting_changes(view_store.board(FUND))[-1]["by"] == "avo@tailnet.invalid"
    r = client.post(f"/api/settings/views/{FUND}/delete", json={"name": "Sabah"}, headers=LOGIN)
    assert r.status_code == 200 and r.get_json()["views"] == {}
    assert client.post(f"/api/settings/views/{FUND}/delete", json={"name": "Sabah"}).status_code == 404


def test_routes_refuse_a_bad_body_or_screen_and_write_nothing(client):
    r = client.post(f"/api/settings/views/{FUND}/save", json={"name": "x", "view": {"v": 9}})
    assert r.status_code == 400 and r.get_json()["errors"]
    assert client.post(f"/api/settings/views/{FUND}/save", data="not json").status_code == 400
    assert client.get("/api/settings/views/module_swing_potential").status_code == 404
    assert client.post("/api/settings/views/nope/save", json={"name": "x", "view": GOOD_FUND}).status_code == 404
    assert ops.setting_changes(view_store.board(FUND)) == []


def test_value_chain_refresh_reaches_the_runner_as_model_only_whatever_the_body(client, monkeypatch):
    """Through the queue's own invoke (``jobs.execute``), not by calling the runner by hand."""
    from revenuechaser.app import jobs
    seen = []
    monkeypatch.setitem(jobs._RUNNERS, "module_value_chain", lambda uw, **params: seen.append(params))
    monkeypatch.setattr(jobs, "_WORKER_STARTED", True)       # no background worker: this test runs the job
    monkeypatch.setattr(jobs, "_LONG_STARTED", True, raising=False)
    r = client.post("/run/module_value_chain/refresh", data={"no_fetch": "0", "force": "1"})
    assert r.status_code == 202
    jobs.execute(r.get_json()["job_id"])
    assert seen == [{"no_fetch": True}]
    assert json.dumps(seen)                                  # plain data, nothing else rode along
