"""#166: a failed flow request is not "No institutional flow".

Since #1860 the board has no flow tape (UW removed) and every card reads "No flow data"
(``test_pipeline_score.TestR5SqueezeTagWiring``); the label function keeps its rule for a stored tape.
"""
from __future__ import annotations

from revenuechaser.module_earnings_radar.pipeline import _institutional_flow_comment

FAILED_LABEL = "Flow unavailable (provider failure)"


def test_the_failed_label_is_neutral_and_says_why():
    assert _institutional_flow_comment({}, failed=True) == (FAILED_LABEL, 0.0, "neutral")
    assert _institutional_flow_comment({"inst_call": 9e6, "inst_put": 0}, failed=True)[0] == FAILED_LABEL


def test_without_a_failure_the_label_is_unchanged():
    assert _institutional_flow_comment({})[0] == "No institutional flow"
    assert _institutional_flow_comment({}, failed=False)[0] == "No institutional flow"
