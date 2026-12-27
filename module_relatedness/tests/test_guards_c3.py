"""Lane C3, the Relatedness guards: #2433 #2417 #2257 F1 / #2264 BD-P8-F2 #2369 #2365 #2331 D6. Offline."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from revenuechaser.core import rawstore, universe
from revenuechaser.module_relatedness import __main__ as cli
from revenuechaser.module_relatedness import engine, report, store_reads as sr, themes
from revenuechaser.module_relatedness.tests import service_fixture as svc


def _run(run_id, is_current, members=()):
    rawstore.write_rows(sr.THEME_RUNS, [{"id": run_id, "created_at": "2026-12-01", "k_fine": 1, "k_medium": 1,
                                         "k_coarse": 1, "jaccard": 1.0, "is_current": is_current}])
    if members:
        rawstore.write_rows(sr.THEME_MEMBERS, [{"ticker": t, "theme_id": f"{run_id}:f0", "weight": 1.0}
                                               for t in members])


# ── #2433 ────────────────────────────────────────────────────────────────────
def test_2433_a_missing_store_file_is_an_error_for_the_guards_and_none_for_a_filter(isolate_rawstore):
    assert not rawstore._db_path(sr.DB).exists()
    with pytest.raises(rawstore.RawStoreError):
        sr.pinned_run_id()
    with pytest.raises(rawstore.RawStoreError):
        themes.current_run_id()
    assert universe.current_theme_run() is None


def test_2433_a_store_file_without_theme_runs_is_an_error_not_an_empty_table(isolate_rawstore, monkeypatch):
    import duckdb
    monkeypatch.setenv("RC_STORE_AUTO_ENSURE", "1")   # production's default; conftest turns it off
    path = rawstore._db_path(sr.DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    duckdb.connect(str(path)).close()
    with pytest.raises(duckdb.CatalogException):
        sr.pinned_run_id()
    with duckdb.connect(str(path), read_only=True) as conn:   # the strict read created nothing
        assert not conn.execute("SELECT table_name FROM information_schema.tables").fetchall()


# ── #2417 ────────────────────────────────────────────────────────────────────
def test_2417_cutover_adopts_from_the_live_run_when_told_current(rawstore_tmp_db, monkeypatch, capsys):
    got = {}
    monkeypatch.setattr(themes, "current_run_id", lambda: "cur")
    monkeypatch.setattr(themes, "finalize_run", lambda rid, adopt, coarse="nmf": got.update(adopt=adopt) or
                        {"run_id": rid, "rows": 1})
    assert cli.main(["--cutover", "--run-id", "shadow", "--adopt-medium-from", "current"]) == 0
    assert got["adopt"] == "cur"


# ── #2257 F1 / #2264 BD-P8-F2 ────────────────────────────────────────────────
def test_f1_cutover_refuses_a_run_that_leaves_most_profiled_names_unthemed(rawstore_tmp_db, monkeypatch, capsys):
    _run("live", 1, ["AAA", "BBB", "CCC", "DDD"])
    _run("sparse", 0, ["AAA"])
    svc.seed_profiles(monkeypatch, {t: svc.attributes(products=["x"]) for t in ("AAA", "BBB", "CCC", "DDD")})
    monkeypatch.setattr(engine, "select_pilot", lambda: ["AAA", "BBB", "CCC", "DDD"])
    assert cli.main(["--cutover", "--run-id", "sparse"]) == 1
    assert "not cut over" in capsys.readouterr().out
    assert sr.pinned_run_id() == "live"


def test_f1_members_that_left_the_board_do_not_dilute_the_unthemed_share(rawstore_tmp_db, monkeypatch, capsys):
    board = [f"P{i:02d}" for i in range(20)]
    _run("live", 1, board)
    _run("sparse", 0, board[:17] + [f"GONE{i}" for i in range(30)])   # 3 of 20 unthemed: 15 %, not 3 / 50
    svc.seed_profiles(monkeypatch, {t: svc.attributes(products=["x"]) for t in board})
    monkeypatch.setattr(engine, "select_pilot", lambda: board)
    assert cli.main(["--cutover", "--run-id", "sparse"]) == 1
    assert "15%" in capsys.readouterr().out


def test_f1_a_mistyped_run_id_is_named_as_having_no_members(rawstore_tmp_db, monkeypatch, capsys):
    _run("live", 1, ["AAA", "BBB"])
    svc.seed_profiles(monkeypatch, {t: svc.attributes(products=["x"]) for t in ("AAA", "BBB")})
    monkeypatch.setattr(engine, "select_pilot", lambda: ["AAA", "BBB"])
    monkeypatch.setattr(themes, "finalize_run", lambda *a, **k: pytest.fail("refused before the pipeline"))
    assert cli.main(["--cutover", "--run-id", "typo"]) == 1
    assert "has no members" in capsys.readouterr().out


def test_2433_name_themes_reports_an_unreadable_store_as_an_error(isolate_rawstore, capsys):
    assert cli.main(["--name-themes"]) == 1
    assert "cannot read the current theme run" in capsys.readouterr().out


# ── #2369 ────────────────────────────────────────────────────────────────────
def test_2369_the_dead_stop_machinery_is_gone():
    import inspect
    assert not hasattr(engine, "RunStopped") and not hasattr(engine, "_stop_health")
    assert not hasattr(cli, "_FAILED_STOP_REASONS")
    assert list(inspect.signature(engine.build_profiles).parameters) == ["tickers"]
    assert not {"usd_cap", "max_calls", "run_id"} & set(inspect.signature(engine._run).parameters)


# ── #2365 / BD-P8-F1 ─────────────────────────────────────────────────────────
NOW = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)


def _saved(tmp_path, monkeypatch, **extra):
    payload = {"as_of": NOW.isoformat(), "n": 2, "companies": [{"ticker": "AAA"}, {"ticker": "BBB"}],
               "peers": {"AAA": [], "BBB": []}, "score_rule": engine.config.SCORE_RULE, **extra}
    path = tmp_path / "relatedness_latest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(engine.config, "RELATEDNESS_JSON", path)
    return payload


def _answered(monkeypatch, tickers):
    old = (NOW - timedelta(days=1)).timestamp()
    svc.seed(monkeypatch, [svc.row(t, {"products": ["x"]}, fetched_at=old) for t in tickers])


def test_2365_an_entrant_or_a_departure_is_not_served_from_the_saved_payload(tmp_path, monkeypatch):
    _saved(tmp_path, monkeypatch)
    _answered(monkeypatch, ["AAA", "CCC"])
    assert engine._reusable_payload("evren", None) is None


def test_2365_the_same_run_and_names_reuse_and_a_theme_cutover_does_not(tmp_path, monkeypatch):
    # AAA's share-class twin BBB is served under AAA's row ("also"), so it is no entrant
    saved = _saved(tmp_path, monkeypatch, companies=[{"ticker": "AAA", "also": ["BBB"]}], theme_run="old")
    _answered(monkeypatch, ["AAA", "BBB"])
    monkeypatch.setattr(universe, "current_theme_run", lambda strict=False: "old")
    assert engine._reusable_payload("evren", None) == saved
    monkeypatch.setattr(universe, "current_theme_run", lambda strict=False: "new")
    assert engine._reusable_payload("evren", None) is None


# ── #2331 D6 ─────────────────────────────────────────────────────────────────
def test_d6_a_name_without_a_company_record_is_counted_apart_not_pending(monkeypatch):
    from revenuechaser.rcdata import read
    monkeypatch.setattr(read, "fundamental_companies", lambda tickers: [])
    rows = engine.service_rows(["ZZZ"])
    assert [(r["ticker"], r["status"]) for r in rows] == [("ZZZ", "no_cik")]


def test_d6_the_payload_counts_it_apart_and_the_board_says_so(rawstore_tmp_db, monkeypatch, tmp_path):
    from .test_relatedness import _seed_filings, _seed_universe
    tickers = ["NVDA", "AMD", "TSM"]
    _seed_universe(tickers)
    _seed_filings(tickers)
    monkeypatch.setattr(engine.config, "RELATEDNESS_JSON", tmp_path / "r.json")
    svc.seed(monkeypatch, [svc.row(t, {"products": ["gpu"]}, cik=f"cik-{t}") for t in tickers]
             + [svc.row("ZZZ", status="no_cik")])
    monkeypatch.setattr(engine.vc_engine, "fetch_corpus", lambda *a, **k: {"no_fetch": True})
    payload = engine.run(no_fetch=True, tickers=tickers + ["ZZZ"])
    assert (payload["n"], payload["no_cik"], payload["pending"]) == (3, 1, 0)
    assert "1 without a company record" in report.render_relatedness_dashboard(payload)
