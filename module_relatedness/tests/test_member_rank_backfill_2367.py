"""Lane C4, the theme member rank backfill: #2367 #2337. Offline."""
from __future__ import annotations

import json

from revenuechaser.core import rawstore
from revenuechaser.module_relatedness import __main__ as cli
from revenuechaser.module_relatedness import store_reads as sr, themes

CAPS = {"NVDA": 4000.0, "AAPL": 3500.0, "ADBE": 200.0}


def _unranked_run(run_id="r1", is_current=1, tickers=("ADBE", "AAPL", "NVDA")):
    rawstore.write_rows(sr.THEME_RUNS, [{"id": run_id, "created_at": "2026-12-01", "k_fine": 1, "k_medium": 1,
                                         "k_coarse": 1, "jaccard": 1.0, "is_current": is_current}])
    rawstore.write_rows(sr.THEME_MEMBERS, [{"ticker": t, "theme_id": f"{run_id}:f{i % 3}", "weight": 0.5 + i}
                                           for i, t in enumerate(tickers)])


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
    out = json.loads(capsys.readouterr().out)
    assert {k: out[k] for k in ("run_id", "ranked", "members", "with_cap", "unranked_after")} == \
        {"run_id": "r1", "ranked": 3, "members": 3, "with_cap": 3, "unranked_after": 0}
    assert _order() == ["NVDA", "AAPL", "ADBE"]
    assert cli.main(["--backfill-member-ranks"]) == 0
    assert json.loads(capsys.readouterr().out)["ranked"] == 0


def test_2337_the_cli_exits_1_when_the_caps_cannot_be_read(rawstore_tmp_db, monkeypatch, capsys):
    _unranked_run()
    monkeypatch.setattr(themes, "_universe_caps", lambda: {})
    assert cli.main(["--backfill-member-ranks"]) == 1
    assert json.loads(capsys.readouterr().out)["unranked_after"] == 3


def test_2367_caps_that_are_all_none_count_as_unreadable(rawstore_tmp_db, monkeypatch, capsys):
    # the universe answers a row per name with market_cap None when market data is missing
    _unranked_run()
    monkeypatch.setattr(themes, "_universe_caps", lambda: {t: None for t in CAPS})
    assert cli.main(["--backfill-member-ranks"]) == 1
    assert json.loads(capsys.readouterr().out)["ranked"] == 0
    assert all(r["rank"] is None for r in sr.run_rows(sr.THEME_MEMBERS, "r1"))


def test_2367_a_bulk_backfill_keeps_every_member_its_theme_and_weight(rawstore_tmp_db, monkeypatch):
    # 100 rows take rawstore's bulk write (delete + insert), the path the 5,110 live rows take
    tickers = [f"T{i:03d}" for i in range(100)]
    _unranked_run(tickers=tickers)
    before = {(r["ticker"], r["theme_id"]): r["weight"] for r in sr.run_rows(sr.THEME_MEMBERS, "r1")}
    monkeypatch.setattr(themes, "_universe_caps", lambda: {t: float(i) for i, t in enumerate(tickers)})
    assert themes.backfill_member_ranks("r1") == 100
    after = sr.run_rows(sr.THEME_MEMBERS, "r1")
    assert {(r["ticker"], r["theme_id"]): r["weight"] for r in after} == before
    assert [r["ticker"] for r in sorted(after, key=lambda r: r["rank"])] == tickers[::-1]


def test_2367_an_unknown_run_id_is_an_error(rawstore_tmp_db, capsys):
    _unranked_run()
    assert cli.main(["--backfill-member-ranks", "--run-id", "emb-typo"]) == 1
    assert "unknown theme run" in capsys.readouterr().out


def test_2433_the_backfill_reports_an_unreadable_store_as_an_error(isolate_rawstore, capsys):
    assert cli.main(["--backfill-member-ranks"]) == 1
    assert "cannot read the current theme run" in capsys.readouterr().out
