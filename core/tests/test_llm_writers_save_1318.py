"""#1318 (avo 12 Dec 2026, "provider secilebilir halini"): the LLM writers are chosen and saved on v2 Settings.

Plan: claude-coordinator ``repos/revenuechaser/board_settings/plans/archived/2026-12-12_0420_claude-b_llm-writers-picker-plan-v2.md``
(Fable, then Grok AGREED). A text setting is kept in ``board_setting_change.value_text`` on both backends; a move to a
paid writer needs the Tailscale login and ``confirm_paid``; ``news.reading`` never takes a paid writer; an older file
gains the column without a schema bump, and the reader of before this change reads a text row as the default.
"""
from __future__ import annotations

import sqlite3

import pytest

from revenuechaser.core import board_settings, llm_jobs, settings_store
from revenuechaser.core.tests.panel_client import panel_test_client
from revenuechaser.rcdata import ops

KEY = "LITELLM_RC_KEY"
FUND = "module_fundamentals"
NAMING = llm_jobs.JOBS["relatedness.naming"]
NEWS = llm_jobs.JOBS["news.reading"]
PAID = {NAMING.writer_key: "deepseek", NAMING.model_key: "deepseek-v4-flash"}


@pytest.fixture(params=["configured", "sqlite"])
def backend(request, monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-1318-key")
    if request.param == "sqlite":
        request.getfixturevalue("sqlite_ops")
    return ops.backend()


def test_a_saved_pair_round_trips_as_text_and_the_job_runs_on_it(backend):
    cid = board_settings.save(llm_jobs.BOARD, PAID, by="avo")
    rows = ops.setting_changes(llm_jobs.BOARD)
    assert {(r["key"], r["value"], r["value_text"]) for r in rows} == {
        (NAMING.writer_key, None, "deepseek"), (NAMING.model_key, None, "deepseek-v4-flash")}
    assert settings_store.overrides(llm_jobs.BOARD) == PAID
    assert llm_jobs.pair(NAMING.id) == ("deepseek", "deepseek-v4-flash")
    h = board_settings.history(llm_jobs.BOARD)
    assert h[0]["change_id"] == cid
    assert {c["key"]: (c["from"], c["to"]) for c in h[0]["changes"]} == {
        NAMING.writer_key: ("evren", "deepseek"), NAMING.model_key: ("evren-deepseek-v4.1-flash", "deepseek-v4-flash")}
    board_settings.reset(llm_jobs.BOARD, by="avo")
    assert llm_jobs.pair(NAMING.id) == ("evren", "evren-deepseek-v4.1-flash")


def test_a_number_beside_a_text_row_keeps_its_value_zero_included(backend):
    board_settings.save(llm_jobs.BOARD, PAID, by="avo")
    ops.setting_change(FUND, {"RO40_MIN": 0.0}, by="avo")
    assert settings_store.overrides(FUND) == {"RO40_MIN": 0.0}
    row = [r for r in ops.setting_changes(FUND)][0]
    assert row["value"] == 0.0 and row["value_text"] is None


def test_an_older_sqlite_file_gains_the_column_and_keeps_its_rows(sqlite_ops):
    path = ops.ops_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:          # the table as it was before #1318: no value_text, same stamp
        con.execute(ops._DDL["ops_schema"])
        con.execute("INSERT INTO ops_schema (version, applied_at) VALUES (?, 1.0)", (ops.OPS_SCHEMA_VERSION,))
        con.execute("CREATE TABLE board_setting_change (id INTEGER PRIMARY KEY, change_id INTEGER NOT NULL, "
                    "board TEXT NOT NULL, key TEXT NOT NULL, value REAL, at REAL NOT NULL, by TEXT)")
        con.execute("INSERT INTO board_setting_change VALUES (1, 1, ?, 'RO40_MIN', 0.0, 1.0, 'avo')", (FUND,))
    assert settings_store.overrides(FUND) == {"RO40_MIN": 0.0}   # read before any write: no raise, no column
    ops.ensure(path)
    with sqlite3.connect(path) as con:
        assert "value_text" in {r[1] for r in con.execute("PRAGMA table_info(board_setting_change)")}
    ops.ensure(path)                                               # a second ensure leaves it alone
    assert settings_store.overrides(FUND) == {"RO40_MIN": 0.0}


def test_the_reader_of_before_this_change_reads_a_text_row_as_the_default(backend):
    """The rollback: the old ``fold`` looked at ``value`` alone, so a saved text row is "back to the default" (EVREN)
    there, on either backend, and a number beside it keeps its value."""
    def old_fold(rows):
        out = {}
        for r in rows:
            if r["value"] is None:
                out.pop(r["key"], None)
            else:
                out[r["key"]] = r["value"]
        return out
    board_settings.save(llm_jobs.BOARD, PAID, by="avo")
    ops.setting_change(FUND, {"RO40_MIN": 0.0}, by="avo")
    assert old_fold(ops.setting_changes(llm_jobs.BOARD)) == {}
    assert old_fold(ops.setting_changes(FUND)) == {"RO40_MIN": 0.0}


def test_a_paid_move_is_listed_and_a_free_or_unchanged_one_is_not(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-1318-key")
    assert [(j.id, s, m) for j, s, m in llm_jobs.paid_moves(PAID)] == [(NAMING.id, "deepseek", "deepseek-v4-flash")]
    assert llm_jobs.paid_moves({NAMING.writer_key: "evren", NAMING.model_key: "evren-deepseek-v4.1-flash"}) == []
    text = llm_jobs.paid_text(llm_jobs.paid_moves(PAID))
    assert "Relatedness · theme naming" in text and "until you change it back" in text and "RC_LLM_USD_DAY_CAP" in text


def test_the_hourly_news_reading_never_takes_a_paid_writer(monkeypatch):
    monkeypatch.setenv(KEY, "sentinel-1318-key")
    msgs = board_settings.validate(llm_jobs.BOARD, {NEWS.writer_key: "deepseek", NEWS.model_key: "deepseek-v4-flash"})
    assert any(NEWS.writer_key in m and "paid" in m for m in msgs)
    row = {r["job"]: r for r in llm_jobs.options()}[NEWS.id]
    assert {w["provider"]: w["selectable"] for w in row["writers"]} == {"evren": True, "deepseek": False, "claude": False}
    other = {r["job"]: r for r in llm_jobs.options()}[NAMING.id]
    assert {w["provider"]: w["selectable"] for w in other["writers"]} == {"evren": True, "deepseek": True, "claude": True}


# ── the routes ──────────────────────────────────────────────────────────────

@pytest.fixture
def client(rawstore_tmp_db, monkeypatch):
    from revenuechaser.app import dashboard
    monkeypatch.setenv(KEY, "sentinel-1318-key")
    dashboard.app.config["TESTING"] = True
    return panel_test_client(dashboard.app)


def _save(client, body, login=True):
    headers = {"Tailscale-User-Login": "avo@tailnet.invalid"} if login else {}
    return client.post("/api/settings/llm-writers/save", json=body, headers=headers)


def test_a_paid_save_without_the_login_or_the_confirm_writes_nothing(client):
    r = _save(client, {"changes": PAID})
    assert r.status_code == 400 and "confirm the paid writer first" in " ".join(r.get_json()["errors"])
    assert "until you change it back" in r.get_json()["paid"]
    r = _save(client, {"changes": PAID, "confirm_paid": True}, login=False)
    assert r.status_code == 400 and "Tailscale login" in " ".join(r.get_json()["errors"])
    for padded in (" deepseek", "deepseek ", "deepseek\n"):    # stored stripped, so gated as the paid writer
        r = _save(client, {"changes": {**PAID, NAMING.writer_key: padded}}, login=False)
        assert r.status_code == 400 and "Tailscale login" in " ".join(r.get_json()["errors"])
    assert [(j.id, s) for j, s, _ in llm_jobs.paid_moves({**PAID, NAMING.writer_key: " deepseek"})] == [
        (NAMING.id, "deepseek")]
    assert ops.setting_changes(llm_jobs.BOARD) == []


def test_a_confirmed_paid_save_and_a_free_save_are_written_and_reset_goes_back_to_evren(client):
    r = _save(client, {"changes": PAID, "confirm_paid": True})
    assert r.status_code == 200 and r.get_json()["ok"] is True
    row = {j["job"]: j for j in r.get_json()["jobs"]}[NAMING.id]
    assert (row["provider"], row["model"], row["paid"]) == ("deepseek", "deepseek-v4-flash", True)
    free = {NAMING.writer_key: "evren", NAMING.model_key: "evren-deepseek-v4.1-flash"}
    assert _save(client, {"changes": free}, login=False).status_code == 200      # a free move needs no confirm
    _save(client, {"changes": PAID, "confirm_paid": True})
    r = client.post("/api/settings/llm-writers/reset")
    assert r.status_code == 200
    assert llm_jobs.pair(NAMING.id) == ("evren", "evren-deepseek-v4.1-flash")


def test_a_bad_pair_is_400_with_every_reason_and_writes_nothing(client):
    r = _save(client, {"changes": {NAMING.writer_key: "evren", NAMING.model_key: "deepseek-v4-flash",
                                   NEWS.writer_key: "deepseek", NEWS.model_key: "deepseek-v4-flash"},
                       "confirm_paid": True})
    errors = " ".join(r.get_json()["errors"])
    assert r.status_code == 400 and NAMING.model_key in errors and NEWS.writer_key in errors
    assert _save(client, {"nothing": 1}).status_code == 400
    assert ops.setting_changes(llm_jobs.BOARD) == []
