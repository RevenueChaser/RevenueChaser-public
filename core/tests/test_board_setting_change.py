"""Saved board settings in the ops store (live-funnel plan PR 3, claude-coordinator
``repos/revenuechaser/board_fundamentals/plans/2026-12-11_0010_live-funnel-and-saved-thresholds-plan.md`` section 3):
append-only, a NULL is "back to the default", both backends (CI's default is Redis; ``sqlite_ops`` forces the file)."""
from __future__ import annotations

import pytest

from revenuechaser.core import board_settings, settings_store
from revenuechaser.module_fundamentals import config
from revenuechaser.rcdata import backup, ops

BOARD = "module_fundamentals"


@pytest.fixture(params=["configured", "sqlite"])
def backend(request):
    if request.param == "sqlite":
        request.getfixturevalue("sqlite_ops")
    return ops.backend()


def test_save_reset_and_history_round_trip(backend):
    assert board_settings.values(BOARD)["overridden"] == []
    first = board_settings.save(BOARD, {"ROIC_MIN": 0.2, "RO40_MIN": 45}, by="avo")
    v = board_settings.values(BOARD)
    assert v["overridden"] == ["RO40_MIN", "ROIC_MIN"] and v["values"]["ROIC_MIN"] == 0.2
    second = board_settings.save(BOARD, {"ROIC_MIN": config.ROIC_MIN}, by="avo")     # the default: stored as NULL
    assert second > first
    assert board_settings.values(BOARD)["overridden"] == ["RO40_MIN"]
    rows = ops.setting_changes(BOARD)
    assert [r["value"] for r in rows if r["change_id"] == second] == [None]           # the NULL survives the store
    third = board_settings.reset(BOARD, by="avo")
    assert board_settings.values(BOARD)["overridden"] == [] and third > second
    assert board_settings.reset(BOARD, by="avo") is None                              # nothing left to reset
    h = board_settings.history(BOARD)
    assert [c["change_id"] for c in h] == [third, second, first]
    assert h[1]["changes"] == [{"key": "ROIC_MIN", "from": 0.2, "to": config.ROIC_MIN, "default": True}]
    assert h[2]["by"] == "avo" and {c["key"] for c in h[2]["changes"]} == {"RO40_MIN", "ROIC_MIN"}
    assert len(ops.setting_changes(BOARD)) == 4                                       # nothing updated or deleted


def test_a_save_that_moves_nothing_writes_nothing(backend):
    assert board_settings.save(BOARD, {"GM_MIN": config.GM_MIN}, by="avo") is None
    board_settings.save(BOARD, {"GM_MIN": 0.35}, by="avo")
    assert board_settings.save(BOARD, {"GM_MIN": 0.35}, by="avo") is None
    assert len(ops.setting_changes(BOARD)) == 1


@pytest.mark.parametrize("changes, word", [
    ({"ROIC_MIN": 0.1234}, "decimals"),                 # off the fund-matrix grid (Grok correction 1)
    ({"DIST_52W_MAX": 0.75}, "between 0 and 0.5"),      # the config scale, not the slider's (Grok correction 5)
    ({"RO40_MIN": 250}, "between 0 and 200"),
    ({"NOPE": 1}, "unknown setting"),
])
def test_a_bad_change_is_refused_and_nothing_is_written(changes, word):
    with pytest.raises(board_settings.SettingsError) as exc:
        board_settings.save(BOARD, changes, by="avo")
    assert word in str(exc.value)
    assert ops.setting_changes(BOARD) == []


def test_only_a_saveable_board_saves_or_reads_overrides():
    with pytest.raises(board_settings.SettingsError):
        board_settings.save("module_swing_potential", {"MIN_PRICE": 5}, by="avo")
    assert settings_store.overrides("module_swing_potential") == {}


def test_fold_keeps_each_keys_newest_value():
    rows = [{"key": "A", "value": 1.0}, {"key": "B", "value": 2.0}, {"key": "A", "value": None}, {"key": "B", "value": 3.0}]
    assert settings_store.fold(rows) == {"B": 3.0}


def test_an_unreadable_store_means_the_defaults(monkeypatch):
    def down(_board):
        raise OSError("store down")
    monkeypatch.setattr(ops, "setting_changes", down)
    assert settings_store.overrides(BOARD) == {}
    assert board_settings.values(BOARD)["values"]["RO40_MIN"] == config.RO40_MIN


def test_the_table_is_backed_up():
    assert "board_setting_change" in backup.OPS_BACKUP_TABLES and "board_setting_change" in ops.TABLES


@pytest.fixture
def client():
    from revenuechaser.app import dashboard
    from revenuechaser.core.tests.panel_client import panel_test_client
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def test_the_dashboard_routes_save_reset_and_refuse(client):
    from revenuechaser.app import dashboard
    url = "/api/settings/board/module_fundamentals"
    r = client.post(f"{url}/save", json={"changes": {"RO40_MIN": 45}}, headers={"Tailscale-User-Login": "avo@x"})
    assert r.status_code == 200 and r.get_json()["change_id"]
    got = client.get(url).get_json()
    assert next(s for s in got["settings"] if s["key"] == "RO40_MIN")["overridden"] is True
    assert got["history"][0]["by"] == "avo@x"
    bad = client.post(f"{url}/save", json={"changes": {"RO40_MIN": 45.25}})
    assert bad.status_code == 400 and "decimals" in bad.get_json()["errors"][0]
    assert client.post(f"{url}/save", json={}).status_code == 400
    raw = dashboard.app.test_client()                                    # no X-RC-Panel: refused, nothing written
    assert raw.post(f"{url}/reset").status_code == 403
    assert client.post(f"{url}/reset").get_json()["change_id"]
    assert board_settings.values(BOARD)["overridden"] == []


def test_an_empty_change_set_is_refused_the_same_way_on_both_backends(backend):
    """#2241 xs2-36-I5: Redis read ``ids[0]`` of no ids (IndexError) while the file named a change set with no row."""
    with pytest.raises(ValueError):
        ops.setting_change(BOARD, {}, by="avo")
    assert ops.setting_changes(BOARD) == []
