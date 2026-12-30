"""Persistence & population tests — the DB is correctly filled after functions run.

Coverage model (plan Phase 6):
- Group A (illustrative): DB is correctly filled after a representative set of
  functions runs (mocked at the HTTP boundary).
- Group B: data is never "unwired" — durability across connections, round-trip
  integrity, write failures propagate, idempotency, and no module writes raw
  files directly anymore.
- Group C (gate): every table in the rawstore manifest has a population test.
- Group D: TTL / no_fetch behaviour preserved.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from revenuechaser.rcdata.tests import universe_store
from revenuechaser.core import rawstore


# ── Group A: DB filled after a function runs ─────────────────────────────────







def test_ticker_store_populated(rawstore_tmp_db):
    from revenuechaser.core import ticker_store
    ticker_store.write_from_cards([{
        "ticker": "ETON", "name": "Eton", "sector": "Health Care", "market_cap": 1.8e9,
        "total_points": 9, "themes": ["Biotech"], "signals": [],
    }], asof="2026-08-22")
    assert ticker_store.count() == 1
    assert ticker_store.get("ETON")["themes"] == ["Biotech"]        # its as-of lived in raw.duckdb (#860)


def test_rotation_snapshot_populated(rawstore_tmp_db):
    from datetime import date
    from revenuechaser.module_sector_rotation.models import ETFRotationSnapshot
    from revenuechaser.module_sector_rotation import store as rs
    snap = ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker="XLK", group_name="sector",
                               close_price=100.0, rs_1w=1.0, rs_1m=2.0, rs_3m=3.0,
                               rs_ratio=2.0, rs_momentum=1.0, rs_ratio_z=1.0, rs_momentum_z=0.5,
                               rrg_quadrant="LEADING")
    rs.save_snapshot([snap], as_of=date(2026, 8, 14))
    data = rs.load_snapshot(date(2026, 8, 14))
    assert data["etfs"][0]["ticker"] == "XLK"
    assert data["etfs"][0]["quadrant"] == "LEADING"
    # regression: quoted-identifier column ("group" is a SQL reserved word) must
    # round-trip — a NULL here blanks the RRG map's sector filter
    assert data["etfs"][0]["group"] == "sector"




def test_watchlist_populated(rawstore_tmp_db):
    rawstore.save_watchlist({"AAPL", "MSFT"})
    assert rawstore.load_watchlist() == {"AAPL", "MSFT"}


def test_rotation_holdings_populated(rawstore_tmp_db):
    from datetime import date
    from revenuechaser.module_sector_rotation import store as rs
    rs.save_holdings_cache("XLK", [{"ticker": "AAPL", "weight": 0.2}])
    row = rawstore.get("rotation_holdings", "XLK")
    assert row["date"] == date.today().isoformat()
    assert rs.load_holdings_cache("XLK") == [{"ticker": "AAPL", "weight": 0.2}]


































# ── Group B: data is never unwired ───────────────────────────────────────────









def test_same_day_snapshot_overwrites(rawstore_tmp_db):
    from datetime import date
    from revenuechaser.module_sector_rotation.models import ETFRotationSnapshot
    from revenuechaser.module_sector_rotation import store as rs

    def _snap(ticker):
        return ETFRotationSnapshot(as_of_date=date(2026, 8, 14), ticker=ticker, group_name="sector",
                                   close_price=100.0, rs_1w=1.0, rs_1m=2.0, rs_3m=3.0,
                                   rs_ratio=2.0, rs_momentum=1.0, rs_ratio_z=1.0, rs_momentum_z=0.5,
                                   rrg_quadrant="LEADING")

    rs.save_snapshot([_snap("XLK")], as_of=date(2026, 8, 14))
    rs.save_snapshot([_snap("XLF")], as_of=date(2026, 8, 14))
    rows = rawstore.query("SELECT ticker FROM rotation_snapshots WHERE as_of_date='2026-08-14'", db="sector_rotation")
    assert [r["ticker"] for r in rows] == ["XLF"]


# ── Group C: every table has a population test ───────────────────────────────
# table -> the pytest nodeid (file::function) that FILLS it. These are checked
# to resolve, so a prose placeholder can no longer pass the gate.
_HERE = "core/tests/test_db_persistence.py"

_ROOT = Path(__file__).resolve().parent.parent.parent

POPULATION: dict[str, str] = {
    "rotation_holdings": f"{_HERE}::test_rotation_holdings_populated",
    "comov_runs": "module_comovement/tests/test_comovement.py"
                   "::test_engine_run_persists_and_clusters",
    "comov_nodes": "module_comovement/tests/test_comovement.py"
                    "::test_engine_run_persists_and_clusters",
    "comov_members": "module_comovement/tests/test_comovement.py"
                      "::test_engine_run_persists_and_clusters",
    "comov_lag": "module_comovement/tests/test_comovement.py"
                  "::test_fetch_persists_the_lagged_test_and_load_payload_returns_it",
    "chain_filings": "module_value_chain/tests/test_value_chain.py"
                      "::test_run_persists_corpus_and_edges",
    "chain_mentions": "module_value_chain/tests/test_value_chain.py"
                       "::test_run_persists_corpus_and_edges",
    "chain_meta": "module_value_chain/tests/test_value_chain.py"
                   "::test_run_persists_corpus_and_edges",
    "store_schema": "core/tests/test_store_schema_stamp.py::test_an_existing_unstamped_file_is_stamped_with_the_current_version",
    "rotation_snapshots": f"{_HERE}::test_rotation_snapshot_populated",
    "ticker_scores": f"{_HERE}::test_ticker_store_populated",
    "ticker_themes": "core/tests/test_ticker_themes.py::test_backfill_writes_legacy_rows",
    "fundamentals_scores": "module_fundamentals/tests/test_fundamental_scores.py::test_persist_writes_both",
    "fundamentals_gates": "module_fundamentals/tests/test_fundamental_scores.py::test_persist_writes_both",
    "swing_scores": "module_swing_potential/tests/test_swing_scores.py::test_persist_writes_both",
    "swing_gates": "module_swing_potential/tests/test_swing_scores.py::test_persist_writes_both",
    "llm_cache": "core/tests/test_relatedness_store.py::test_llm_cache",
    # ``relatedness_profiles`` / ``relatedness_attributes`` are retired (#1520): no row is written any more.
    "relatedness_embeddings": "core/tests/test_schema_v13_relatedness.py::test_the_vector_holds_bytes",
    "relatedness_scores": "core/tests/test_relatedness_store.py::test_relatedness_scores",
    "theme_runs": "module_relatedness/tests/test_themes.py::test_build_shadow_writes_nested_themes",
    "relatedness_themes": "module_relatedness/tests/test_themes.py::test_build_shadow_writes_nested_themes",
    "relatedness_theme_tags": "module_relatedness/tests/test_themes.py::test_build_shadow_writes_nested_themes",
    "relatedness_theme_members": "module_relatedness/tests/test_themes.py::test_build_shadow_writes_nested_themes",
    "relatedness_theme_etfs": "module_relatedness/tests/test_themes.py::test_match_theme_etfs",
    "forecast_ledger": "core/tests/test_schema_v8_migration.py::test_forecast_ledger_first_write_wins_within_one_bulk_batch",
    "lifecycle_record": "module_lifecycle/tests/test_freeze.py::test_a_press_freezes_every_listed_name_and_its_record",
    "swing_record": "core/tests/test_board_record.py::test_every_scored_name_is_recorded_with_what_it_came_from",
    "ag_record": "core/tests/test_board_record.py::test_asymmetric_growth_cards_and_fundamentals_rows_fit_their_records",
    "fundamentals_record": "core/tests/test_board_record.py"
                           "::test_asymmetric_growth_cards_and_fundamentals_rows_fit_their_records",
    "chart_setups_record": "module_chart_setups/tests/test_record.py::test_a_scan_records_its_matches_once_a_session",
    "value_chain_record": "module_value_chain/tests/test_record_3019.py"
                          "::test_the_first_fetch_records_every_link_and_a_later_one_only_what_changed",
    "relatedness_record": "module_relatedness/tests/test_record_3019.py"
                          "::test_a_run_is_recorded_whole_and_only_when_it_changed_a_score",
    "earnings_rule_record": "module_earnings_radar/tests/test_record.py::test_a_run_writes_every_rule_and_result_of_every_report",
    "news_events": "module_news/tests/test_calendar.py::test_first_build_upserts_every_event_into_the_board_file",
    "news_earnings": "module_news/tests/test_earnings_886.py::test_the_pass_writes_one_row_a_watch_list_name_reporting_next_week",
    "news_highlight": "module_news/tests/test_calendar.py::test_the_highlight_is_the_most_important_live_event_earliest_on_a_tie",
    "news_meta": "module_news/tests/test_calendar.py::test_a_second_build_reads_only_new_rows_and_keeps_first_seen",
    "news_headlines": "module_news/tests/test_headlines.py::test_fetch_stores_clean_headlines_with_their_tickers_once",
    "news_reading": "module_news/tests/test_reading_1234.py"
                     "::test_a_pass_stores_one_row_a_field_each_with_the_sentence_it_came_from",
    "news_reading_second": "module_news/tests/test_reading_1234.py"
                            "::test_an_hour_with_late_headlines_is_read_a_second_time_and_the_first_reading_stays_3044",
    "news_sentiment": "module_news/tests/test_sentiment_llm.py::test_a_run_labels_the_waiting_non_x_headlines",
    "welcome_snapshot": "module_welcome/tests/test_build.py::test_the_snapshot_keeps_the_last_close_its_change_and_a_20_day_line",
    "spx_raw_days": "module_spx_gamma/tests/test_store.py::test_a_raw_day_round_trips_byte_exact",
    "spx_raw_files": "module_spx_gamma/tests/test_store.py::test_a_replaced_day_keeps_no_old_file",
    "spx_brier": "module_spx_gamma/tests/test_store.py::test_a_scored_brier_record_is_never_changed",
    "spx_gex_daily": "module_spx_gamma/tests/test_store.py::test_every_gex_day_is_kept",
    "spx_meta": "module_spx_gamma/tests/test_store.py::test_meta_round_trips",
    "credit_report_reports": "module_credit_report/tests/test_ingest.py::test_a_pdf_without_its_reading_waits",
    "credit_report_fields": "module_credit_report/tests/test_ingest.py"
                            "::test_a_reading_is_checked_and_stored_and_a_rejected_cell_marks_the_report",
    "portfolio_reports": "module_portfolio/tests/test_job.py::test_a_report_is_stored_whole_and_the_same_day_again_replaces_it",
    "portfolio_positions": "module_portfolio/tests/test_job.py::test_a_report_is_stored_whole_and_the_same_day_again_replaces_it",
    "portfolio_cash": "module_portfolio/tests/test_job.py::test_a_report_is_stored_whole_and_the_same_day_again_replaces_it",
    "portfolio_values": "module_portfolio/tests/test_job.py::test_a_report_is_stored_whole_and_the_same_day_again_replaces_it",
    "portfolio_status": "module_portfolio/tests/test_job.py::test_a_failed_run_keeps_its_fixed_sentence_for_the_screen",
    "backtest_runs": "module_backtest/tests/test_store.py::test_the_same_rule_again_is_no_new_try",
    "sec13f_board_cells": "module_sec_13f/tests/test_sec13f_board_file_732.py::test_a_sync_writes_the_builders_rows_and_the_board_then_reads_the_file",
    "sec13f_board_breaks": "module_sec_13f/tests/test_sec13f_board_file_732.py::test_a_sync_writes_the_builders_rows_and_the_board_then_reads_the_file",
    "sec13f_board_meta": "module_sec_13f/tests/test_sec13f_board_file_732.py::test_a_sync_writes_the_builders_rows_and_the_board_then_reads_the_file",
    "wl_list": "module_watchlists/tests/test_watchlist_store_786.py::test_a_new_list_gets_a_slug_id_a_description_and_a_default_section",
    "wl_section": "module_watchlists/tests/test_watchlist_store_786.py::test_sections_keep_avos_order_not_the_alphabet",
    "wl_item": "module_watchlists/tests/test_watchlist_store_786.py::test_a_symbol_is_stored_as_avo_wrote_it_split_into_its_parts",
    "wl_change": "module_watchlists/tests/test_watchlist_store_786.py::test_every_add_and_remove_leaves_a_change_row",
    "welcome_earnings":
        "module_welcome/tests/test_build.py::test_the_earnings_card_is_written_from_the_screeners_newest_session",
    "welcome_breadth": "module_welcome/tests/test_build.py::test_breadth_counts_each_session_over_the_universe",
    "welcome_freshness":
        "module_welcome/tests/test_build.py::test_the_freshness_rows_are_the_builder_files_not_the_dashboard_jobs",
}


#: Board tables nothing writes. #643 PR 5b and PR 6 gave Welcome's earnings and freshness cards their new writers
#: (the options screener, and the builder's run ledger in ops), and emptied this set; a table that loses its writer
#: goes in here with the issue that will give it one.
#:
#: Four forecast tables whose writers left in RC-ER0 are here: their rows are kept for rollback, and nothing
#: writes them now.
UNWRITTEN: frozenset[str] = frozenset({
    "forecast_outcomes", "forecast_baselines", "earnings_report_move", "earnings_wide_record",
})


def test_every_manifest_table_has_a_population_test():
    missing = [t for t in rawstore.MANIFEST if t not in POPULATION and t not in UNWRITTEN]
    assert not missing, f"tables without a population test: {sorted(missing)}"


def test_population_entries_point_at_tests_that_exist():
    """The gate has to bite: a free-text placeholder used to satisfy it."""
    broken = []
    for table, nodeid in sorted(POPULATION.items()):
        path, sep, func = nodeid.partition("::")
        f = _ROOT / path
        if not sep or not f.exists():
            broken.append(f"{table}: {nodeid} — file not found")
            continue
        if f"def {func}(" not in f.read_text(encoding="utf-8"):
            broken.append(f"{table}: {nodeid} — no such test function")
    assert not broken, "POPULATION must name real tests:\n" + "\n".join(broken)


def test_manifest_tables_start_empty_in_an_isolated_db(rawstore_tmp_db):
    """Sanity for the autouse isolation fixture: no test may see another's rows,
    and none may see the developer's real store."""
    for table in rawstore.MANIFEST:
        if table == "store_schema":     # #26 PL7: every ensure stamps each board file's own schema version
            for db in rawstore.BOARD_DBS:
                (row,) = rawstore.query("SELECT value FROM store_schema WHERE key = 'schema_version'", db=db)
                assert row["value"] == rawstore.schema_version()
            continue
        assert rawstore.count(table) == 0, f"{table} leaked state across tests"


# ── Group D: TTL / no_fetch behaviour ────────────────────────────────────────



