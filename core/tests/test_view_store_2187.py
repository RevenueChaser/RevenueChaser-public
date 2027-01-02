"""#2187 (avo 13 Dec 2026, "4B", "8A", "5A"): saved views of the v2 screens, and Value Chain's model-only REFRESH.

Plan: claude-coordinator ``repos/revenuechaser/_V2plan/plans/archived/2026-12-13_1205_claude-b_v2-toolbar-plan.md`` (Fable,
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


def test_swing_potential_keeps_the_same_screen_as_fundamentals(backend):
    view = {"v": 1, "screen": {"tab": "Setups", "sort": {"key": "rr", "direction": "desc"}, "hidden": ["levels"],
                               "filters": {"rules": {"minervini": True, "weinstein": False, "qullamaggie": False}}}}
    view_store.save("module_swing_potential", "a", view, by="avo")
    assert view_store.views("module_swing_potential") == {"a": view}
    assert view_store.views(FUND) == {}


def test_asymmetric_growth_keeps_its_thresholds_and_tabs_as_numbers(backend):
    view = {"v": 1, "screen": {"tab": "Candidates", "thresholds": {"rev_growth": 0.35, "fcf": 0, "tier": 4}}}
    view_store.save("module_asymmetric_growth", "a", view, by="avo")
    assert view_store.views("module_asymmetric_growth") == {"a": view}


def test_comovement_keeps_its_four_settings_and_refuses_one_that_is_no_path_segment(backend):
    setting = {"view": "all", "benchmark": "qqq", "horizon": 5, "window": 126}
    view = {"v": 1, "screen": {"setting": setting, "level": 2, "only": True, "sort": {"key": "n", "direction": "asc"},
                               "filters": {"index": "all", "earn": "0", "earnFilter": False}}}
    view_store.save("module_comovement", "a", view, by="avo")
    view_store.save("module_comovement", "b", {"v": 1, "screen": {"setting": None}}, by="avo")
    assert view_store.views("module_comovement") == {"a": view, "b": {"v": 1, "screen": {"setting": None}}}
    for bad in ({"setting": {**setting, "view": "../x"}}, {"setting": {**setting, "horizon": 0}},
                {"setting": {**setting, "window": True}}, {"setting": {"view": "all"}}, {"level": -1}, {"only": 1},
                {"query": "x"}):
        with pytest.raises(view_store.ViewError):
            view_store.save("module_comovement", "c", {"v": 1, "screen": bad}, by="avo")
    assert set(view_store.views("module_comovement")) == {"a", "b"}


def test_relatedness_keeps_its_company_fold_and_sort(backend):
    view = {"v": 1, "screen": {"focal": "BRK-B", "allPeers": True, "sort": {"key": "d5", "direction": "desc"},
                               "query": "", "filters": {"index": "all"}}}
    view_store.save("module_relatedness", "a", view, by="avo")
    assert view_store.views("module_relatedness") == {"a": view}
    for bad in ({"focal": "a/b"}, {"allPeers": 1}, {"allEvidence": True}):
        with pytest.raises(view_store.ViewError):
            view_store.save("module_relatedness", "b", {"v": 1, "screen": bad}, by="avo")


def test_sec13f_keeps_its_sort_by_a_quarter_and_the_rows_with_no_shares(backend):
    view = {"v": 1, "screen": {"filters": {"index": "all"}, "query": "bank", "showEmpty": True,
                               "sort": {"key": "ch_2026-09-30", "direction": "asc"}}}
    view_store.save("module_sec_13f", "a", view, by="avo")
    assert view_store.views("module_sec_13f") == {"a": view}
    for bad in ({"showEmpty": 1}, {"sort": {"key": "sh_2026/09", "direction": "asc"}}, {"focal": "AAA"}):
        with pytest.raises(view_store.ViewError):
            view_store.save("module_sec_13f", "b", {"v": 1, "screen": bad}, by="avo")


def test_sec13f_keeps_its_tab_with_the_picks_of_every_tab(backend):
    view = {"v": 1, "screen": {"tab": "investors", "mode": "filer", "filer": "1067983", "window": "all", "type": None,
                               "etf": "VTI", "etfQuarter": None, "congressQuery": "hale & sons",
                               "insiderQuery": "brio", "insiderTrades": "all"}}
    view_store.save("module_sec_13f", "a", view, by="avo")
    assert view_store.views("module_sec_13f") == {"a": view}
    for bad in ({"tab": "a/b"}, {"mode": None}, {"filer": "../x"}, {"window": 12}, {"etf": "a b"},
                {"congressQuery": "x" * 61}, {"insiderQuery": "x" * 61}, {"insiderTrades": "a/b"}):
        with pytest.raises(view_store.ViewError):
            view_store.save("module_sec_13f", "b", {"v": 1, "screen": bad}, by="avo")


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
    {"v": 1, "screen": {"layout": []}},
    {"v": 1, "screen": {"thresholds": {"ROIC_MIN": float("nan")}}},
    {"v": 1, "screen": {"thresholds": {"a b": 1}}},
    {"v": 1, "screen": {"thresholds": {"ROIC_MIN": True}}},
    {"v": 1, "screen": {"filters": {"evil": 1}}},
    {"v": 1, "screen": {"sort": {"key": "x", "direction": "up"}}},
    {"v": 1, "screen": {"tab": "x" * 61}},
    {"v": 1, "screen": {"query": "x" * 61}},
    {"v": True, "screen": {}}, {"v": 1.0, "screen": {}},
    {"v": 1, "screen": {"sort": {"key": "", "direction": "asc"}}},
    {"v": 1, "screen": {"sort": {"key": "a\nb", "direction": "asc"}}},
    {"v": 1, "screen": {"filters": {"q": {"x": 1}}}},
    {"v": 1, "screen": {"filters": {"rules": "x"}}},
    {"v": 1, "screen": {"filters": {"rules": {"quality": "yes"}}}},
    {"v": 1, "screen": {"filters": {"mc": {"b": ["micro"], "min": float("inf"), "max": None}}}},
    {"v": 1, "screen": {"filters": {"gics": {"key": "45", "label": "IT", "level": "x"}}}},
    {"v": 1, "screen": {"filters": {"earn": "soon"}}},
    {"v": 1, "screen": {"filters": {"earn": []}}},
    {"v": 1, "screen": {"query": "\ud800"}},
    {"v": 1, "screen": {"filters": {"earnFilter": 1}}},
    {"v": 1, "screen": {"filters": {"index": "x" * 61}}},
    {"v": 1, "screen": {"thresholds": {"ROIC_MIN": 10 ** 400}}},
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
def test_each_grid_bound_is_enforced(item):
    with pytest.raises(view_store.ViewError):
        view_store.validate("dashboard", {"v": 1, "screen": {"layout": [item]}})


def test_the_grid_edges_themselves_are_allowed_and_a_panel_twice_is_not():
    edge = [{"i": "a", "x": 11, "y": 200, "w": 1, "h": 60}, {"i": "b", "x": 0, "y": 0, "w": 12, "h": 1}]
    view_store.validate("dashboard", {"v": 1, "screen": {"layout": edge}})
    twice = [{"i": "a", "x": 0, "y": 0, "w": 6, "h": 1}, {"i": "a", "x": 6, "y": 0, "w": 6, "h": 1}]
    with pytest.raises(view_store.ViewError, match="twice"):
        view_store.validate("dashboard", {"v": 1, "screen": {"layout": twice}})


@pytest.mark.parametrize("screen, ids", [("dashboard", ["ag-top", "price-history"]), (FUND, ["rev_growth_ttm", "period"])])
def test_the_hidden_list_is_kept_and_its_bounds_are_enforced(backend, screen, ids):
    """#2198: the panels or columns ADD took off the screen; ids only, each once, at most 40."""
    for hidden in ([], ids, [f"c{n}" for n in range(view_store.HIDDEN_MAX)]):
        view = {"v": 1, "screen": {"hidden": hidden}}
        view_store.save(screen, "h", view, by="avo")
        assert view_store.views(screen) == {"h": view}
    for bad in (None, "period", {}, [1], [""], ["a b"], ["a/b"], ["x" * 41], [ids[0], ids[0]],
                [f"c{n}" for n in range(view_store.HIDDEN_MAX + 1)]):
        with pytest.raises(view_store.ViewError, match="hidden"):
            view_store.validate(screen, {"v": 1, "screen": {"hidden": bad}})
    for other in ("module_value_chain", "module_watchlists"):
        with pytest.raises(view_store.ViewError, match="do not keep"):
            view_store.validate(other, {"v": 1, "screen": {"hidden": []}})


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
    oipd = {"tab": "map", "measure": "vanna", "focal": "SPY", "query": "", "filters": {"index": "all"}}
    view_store.validate("module_oipd", {"v": 1, "screen": oipd})
    for bad in ({"tab": "a b"}, {"measure": "a/b"}, {"measure": None}, {"expiry": "2026-12-31"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_oipd", {"v": 1, "screen": bad})
    view_store.validate("module_financials", {"v": 1, "screen": {"focal": "BRK.B", "query": "", "filters": {"index": "all"}}})
    for bad in ({"focal": "a b"}, {"tab": "dcf"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_financials", {"v": 1, "screen": bad})
    leaps = {"tab": "prints", "product": "etfs", "side": "P", "leveraged": True, "list": "+any", "floor": 100_000,
             "query": "SPY", "sort": {"key": "chg", "direction": "desc"}}
    view_store.validate("module_leaps", {"v": 1, "screen": leaps})
    for bad in ({"tab": "a b"}, {"product": "a/b"}, {"side": None}, {"leveraged": 1}, {"floor": -1}, {"floor": True},
                {"session": "2026-12-22"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_leaps", {"v": 1, "screen": bad})
    news = {"page": "heads", "tab": "fda"}
    view_store.validate("module_news", {"v": 1, "screen": news})
    for bad in ({"page": "a/b"}, {"page": None}, {"tab": "a b"}, {"day": "2026-12-22"}, {"focal": "SPY"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_news", {"v": 1, "screen": bad})
    rotation = {"page": "trail", "group": "theme", "theme": "Machines & Robots", "weeks": 4, "tab": "flows",
                "universe": "wl:sample", "period": "1Y", "scale": "by-spread", "look": "list",
                "start": "2027-01-17", "end": "2027-03-14",
                "sort": {"key": "rank", "direction": "asc"}}
    view_store.validate("module_sector_rotation", {"v": 1, "screen": rotation})
    for bad in ({"page": "a/b"}, {"group": "a b"}, {"weeks": 0}, {"weeks": True}, {"tab": "a b"}, {"universe": "a b"},
                {"scale": None}, {"start": "a b"}, {"focal": "XLK"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_sector_rotation", {"v": 1, "screen": bad})
    view_store.validate("module_spx_gamma", {"v": 1, "screen": {"folds": ["g6b", "g11"]}})
    for bad in ({"folds": ["g7", "g7"]}, {"folds": "g7"}, {"folds": ["a b"]}, {"day": "2026-12-22"}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_spx_gamma", {"v": 1, "screen": bad})
    earnings = {"tab": "full", "page": "gex", "sort": {"key": "edge", "direction": "desc"}, "hidden": ["price"], "window": "4", "filters": {"index": "all"}}
    view_store.validate("module_earnings_radar", {"v": 1, "screen": earnings})
    for bad in ({"page": "a/b"}, {"window": 4}, {"hidden": ["a b"]}, {"days": ["2026-12-22"]}):
        with pytest.raises(view_store.ViewError):
            view_store.validate("module_earnings_radar", {"v": 1, "screen": bad})
    # Fundamentals' tab is a title, not a path value: a space is fine.
    view_store.validate(FUND, {"v": 1, "screen": {"tab": "Quality growth"}})


def test_the_cap_of_thirty_views_refuses_a_new_name_but_replaces_an_old_one(backend):
    for n in range(view_store.VIEWS_MAX):
        view_store.save(FUND, f"v{n}", GOOD_FUND, by="avo")
    with pytest.raises(view_store.ViewError):
        view_store.save(FUND, "one more", GOOD_FUND, by="avo")
    view_store.save(FUND, "v0", GOOD_FUND, by="avo")                       # a replace is not a new view
    assert len(view_store.views(FUND)) == view_store.VIEWS_MAX


def test_the_size_cap_counts_utf8_bytes(monkeypatch):
    """Every field is capped, so no valid view reaches 8 KB today; the cap is the backstop for a later key. Pinned
    here on a lowered cap: the bytes counted are UTF-8, so four-byte characters count four."""
    view = {"v": 1, "screen": {"query": "𝕏" * 50}}                       # 50 characters, 200 bytes of text
    size = len(json.dumps(view, separators=(",", ":"), ensure_ascii=False).encode())
    monkeypatch.setattr(view_store, "VIEW_BYTES_MAX", size)
    view_store.validate(FUND, view)
    monkeypatch.setattr(view_store, "VIEW_BYTES_MAX", size - 1)
    with pytest.raises(view_store.ViewError, match=f"over {size - 1} bytes"):
        view_store.validate(FUND, view)


def test_a_value_that_is_not_plain_json_is_a_400_not_a_500(client):
    r = client.post(f"/api/settings/views/{FUND}/save", data='{"name":"x","view":{"v":1,"screen":{"filters":{"mc":'
                    '{"b":[],"min":1e309,"max":null}}}}}', content_type="application/json")
    assert r.status_code == 400
    r = client.post(f"/api/settings/views/{FUND}/save", json={"name": "", "view": {"v": 9}})
    assert r.status_code == 400 and len(r.get_json()["errors"]) == 2      # the name and the view, both named


def test_each_screen_keeps_its_own_views(backend):
    view_store.save(FUND, "a", GOOD_FUND, by="avo")
    view_store.save("dashboard", "a", GOOD_DASH, by="avo")
    assert view_store.views(FUND) == {"a": GOOD_FUND} and view_store.views("dashboard") == {"a": GOOD_DASH}
    assert view_store.views("module_value_chain") == {}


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
    assert client.post(f"/api/settings/views/{FUND}/delete", json=["Sabah"]).status_code == 400
    assert client.post(f"/api/settings/views/{FUND}/delete", json={"name": 3}).status_code == 400


def test_routes_refuse_a_bad_body_or_screen_and_write_nothing(client):
    r = client.post(f"/api/settings/views/{FUND}/save", json={"name": "x", "view": {"v": 9}})
    assert r.status_code == 400 and r.get_json()["errors"]
    assert client.post(f"/api/settings/views/{FUND}/save", data="not json").status_code == 400
    assert client.get("/api/settings/views/nope").status_code == 404
    assert client.post("/api/settings/views/nope/save", json={"name": "x", "view": GOOD_FUND}).status_code == 404
    assert ops.setting_changes(view_store.board(FUND)) == []


@pytest.fixture
def queued_jobs_only(monkeypatch):
    """The house pattern (app/tests/test_writer_locks_pl6a.py): no worker, an empty registry and a queue of this
    test's own, so a live worker thread of another test in the same process can never take the job."""
    import queue

    from revenuechaser.app import jobs
    monkeypatch.setattr(jobs, "_ensure_worker", lambda: None)
    monkeypatch.setattr(jobs, "_ensure_long_worker", lambda: None)
    monkeypatch.setattr(jobs, "_JOBS", {})
    monkeypatch.setattr(jobs, "_SEQ", {})
    monkeypatch.setattr(jobs, "_JOB_QUEUE", queue.Queue())
    return jobs


class _Stop(Exception):
    pass


@pytest.mark.parametrize("body", [{"data": {"no_fetch": "0", "force": "1"}},
                                  {"json": {"no_fetch": False, "force": True}}])
def test_value_chain_refresh_reaches_the_real_runner_as_model_only_whatever_the_body(client, monkeypatch, body,
                                                                                    queued_jobs_only):
    """Through the queue's own invoke (``jobs.execute``) into the registered ``run_value_chain``: the engine is asked
    for the zero-network path and no freeze. The engine is stopped there, so nothing is read or written."""
    from revenuechaser.app import jobs, runners
    from revenuechaser.module_value_chain import engine
    asked = []

    def stop(**kwargs):
        asked.append(kwargs)
        raise _Stop

    assert jobs._RUNNERS["module_value_chain"] is runners.run_value_chain
    assert jobs._REQUIRES_UW["module_value_chain"] is False                 # no UW client on this path
    monkeypatch.setattr(engine, "run", stop)
    r = client.post("/run/module_value_chain/refresh", **body)
    assert r.status_code == 202
    jobs.execute(r.get_json()["job_id"])
    assert asked == [{"no_fetch": True, "run_id": None}]


def test_the_fetch_route_is_unchanged_and_still_submits_a_fetch(client, monkeypatch, queued_jobs_only):
    from revenuechaser.app import dashboard
    sent = []
    monkeypatch.setattr(dashboard, "_submit", lambda module, params: sent.append((module, params)) or ("", 202))
    client.post("/run/module_value_chain", data={"mode": "fetch"})
    client.post("/run/module_value_chain/refresh")
    assert sent == [("module_value_chain", {}), ("module_value_chain", {"no_fetch": True})]
