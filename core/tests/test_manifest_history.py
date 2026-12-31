"""Every MANIFEST table declares a history mode (#281); only ``forecast_ledger`` (#286) and the records are flagged
history: the Earnings Radar rules (#1250), the wide forward record (#1964), Lifecycle (#65) and the boards' days (#3019).

``history_mode`` is one of five values (data backbone review ADR-1): event, session_snapshot, change_history,
latest_cache, operational. It is a label only. The pins of the old raw/edgar/history tables (the 22 G1 entries of
#292, the schema-11 change and run tables) went with those files (#860); the board tables are what is left.
"""
from __future__ import annotations

from revenuechaser.core import rawstore

HISTORY_MODES = {"event", "session_snapshot", "change_history", "latest_cache", "operational"}


def test_every_entry_has_one_of_the_five_modes():
    bad = {n: s.get("history_mode") for n, s in rawstore.MANIFEST.items()
           if s.get("history_mode") not in HISTORY_MODES}
    assert not bad, f"entries without a valid history_mode: {bad}"


def test_mode_list_in_rawstore_matches_the_five_values():
    assert set(rawstore.HISTORY_MODES) == HISTORY_MODES


def test_only_the_forecast_ledger_and_the_records_are_flagged_history():
    """The rule record (#1250), the wide record (#1964) and Lifecycle's record (#65) are frozen beside the ledger under
    the same first-write-wins rule; so are the boards' daily records (#3019)."""
    assert sorted(n for n, s in rawstore.MANIFEST.items() if s.get("history")) == [
        "ag_record", "chart_setups_record", "earnings_rule_record", "earnings_wide_record", "forecast_ledger",
        "fundamentals_record", "lifecycle_record", "relatedness_record", "swing_record", "value_chain_record"]
