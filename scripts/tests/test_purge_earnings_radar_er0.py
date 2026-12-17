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
