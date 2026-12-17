"""Lane C4, the theme member rank backfill: #2367 #2337. Offline."""
from __future__ import annotations

import json

from revenuechaser.core import rawstore
from revenuechaser.module_relatedness import __main__ as cli
from revenuechaser.module_relatedness import store_reads as sr, themes

CAPS = {"NVDA": 4000.0, "AAPL": 3500.0, "ADBE": 200.0}


def _unranked_run(run_id="r1", is_current=1):
    rawstore.write_rows(sr.THEME_RUNS, [{"id": run_id, "created_at": "2026-12-01", "k_fine": 1, "k_medium": 1,
                                         "k_coarse": 1, "jaccard": 1.0, "is_current": is_current}])
    rawstore.write_rows(sr.THEME_MEMBERS, [{"ticker": t, "theme_id": f"{run_id}:f0", "weight": 1.0}
                                           for t in ("ADBE", "AAPL", "NVDA")])


def _order(run_id="r1"):
    rows = sr.run_rows(sr.THEME_MEMBERS, run_id)
    assert all(r["rank"] is not None for r in rows)
    return [r["ticker"] for r in sorted(rows, key=lambda r: r["rank"])]


def test_2367_a_cutover_fills_the_null_ranks_in_cap_order(rawstore_tmp_db, monkeypatch):
    _unranked_run(is_current=0)
    monkeypatch.setattr(themes, "_universe_caps", lambda: CAPS)
    themes.cutover_materialize("r1")
    assert _order() == ["NVDA", "AAPL", "ADBE"]


def test_2367_unreadable_caps_leave_the_ranks_null_and_the_cutover_goes_on(rawstore_tmp_db, monkeypatch):
    _unranked_run(is_current=0)
    monkeypatch.setattr(themes, "_universe_caps", lambda: {})
    themes.cutover_materialize("r1")
    assert sr.pinned_run_id() == "r1"
    assert all(r["rank"] is None for r in sr.run_rows(sr.THEME_MEMBERS, "r1"))


def test_2337_the_cli_backfills_the_current_run_once(rawstore_tmp_db, monkeypatch, capsys):
    _unranked_run()
    monkeypatch.setattr(themes, "_universe_caps", lambda: CAPS)
    assert cli.main(["--backfill-member-ranks"]) == 0
    assert json.loads(capsys.readouterr().out) == {"run_id": "r1", "ranked": 3, "unranked_after": 0}
    assert _order() == ["NVDA", "AAPL", "ADBE"]
    assert cli.main(["--backfill-member-ranks"]) == 0
    assert json.loads(capsys.readouterr().out)["ranked"] == 0


def test_2337_the_cli_exits_1_when_the_caps_cannot_be_read(rawstore_tmp_db, monkeypatch, capsys):
    _unranked_run()
    monkeypatch.setattr(themes, "_universe_caps", lambda: {})
    assert cli.main(["--backfill-member-ranks"]) == 1
    assert json.loads(capsys.readouterr().out)["unranked_after"] == 3
