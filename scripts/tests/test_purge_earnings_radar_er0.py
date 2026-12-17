"""The RC-ER0 purge's before-count refusal rule, with no live store."""
from __future__ import annotations

from revenuechaser.scripts import purge_earnings_radar_er0 as purge

GOOD = {
    "forecast_ledger": 55863,
    "forecast_ledger.earnings_radar": 100,
    "forecast_outcomes": 111726,
    "forecast_outcomes.earnings_radar": 200,
    "earnings_rule_record": 627,
    "earnings_wide_record": 5529,
    "earnings_report_move": 100,
    "forecast_baselines": 264,
}


def test_the_expected_before_counts_pass_the_guard():
    assert purge.refusal(GOOD) is None


def test_a_mismatched_before_count_refuses_and_names_the_count():
    bad = {**GOOD, "earnings_rule_record": 626}
    why = purge.refusal(bad)
    assert why and "earnings_rule_record" in why and "626" in why and "627" in why


def test_force_overrides_a_mismatched_before_count():
    bad = {**GOOD, "forecast_ledger.earnings_radar": 99}
    assert purge.refusal(bad, force=True) is None


def test_check_after_refuses_a_delete_that_reached_another_source():
    after = {**{k: 0 for k in purge.EXPECTED_BEFORE}, "forecast_ledger": 55763, "forecast_outcomes": 111525,
             "forecast_baselines": 264}
    assert purge.check_after(GOOD, {**after, "forecast_outcomes": 111526}) is None
    assert "forecast_outcomes" in purge.check_after(GOOD, after)


def test_main_deletes_only_the_radar_rows_on_a_real_store(rawstore_tmp_db, capsys):
    """Through the history guard on a real temp store: the Radar rows go, another board's rows stay."""
    from datetime import date

    from revenuechaser.core import rawstore

    day = date(2026, 12, 1)
    with rawstore.connect(db="forecast") as conn:
        for source in ("earnings_radar", "swing"):
            conn.execute("INSERT INTO forecast_ledger (source, forecast_date, subject, target_type, target_date) "
                         "VALUES (?, ?, 'AAA', 'pick', ?)", [source, day, day])
            conn.execute("INSERT INTO forecast_outcomes (source, forecast_date, subject, target_type, target_date, "
                         "horizon_days) VALUES (?, ?, 'AAA', 'pick', ?, 30)", [source, day, day])
        conn.execute("INSERT INTO earnings_report_move (forecast_date, subject) VALUES (?, 'AAA')", [day])
    assert purge.main(["--dry-run"]) == purge.REFUSED_EXIT    # 1 Radar ledger row, not 100: refused
    assert purge.main(["--dry-run", "--force"]) == 0
    with rawstore.connect(db="forecast") as conn:
        assert conn.execute("SELECT count(*) FROM forecast_ledger").fetchone()[0] == 2      # dry run wrote nothing
    assert purge.main(["--force"]) == 0
    with rawstore.connect(db="forecast") as conn:
        assert conn.execute("SELECT source FROM forecast_ledger").fetchall() == [("swing",)]
        assert conn.execute("SELECT source FROM forecast_outcomes").fetchall() == [("swing",)]
        assert conn.execute("SELECT count(*) FROM earnings_report_move").fetchone()[0] == 0


def test_main_writes_nothing_while_another_run_holds_the_lock(monkeypatch):
    from contextlib import contextmanager

    @contextmanager
    def busy(name, wait=0):
        yield False

    monkeypatch.setattr(purge.job_lock, "acquire", busy)
    assert purge.main(["--force"]) == purge.BUSY_EXIT
