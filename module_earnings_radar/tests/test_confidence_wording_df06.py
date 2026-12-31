"""DF06 (#35): the composite Confidence divides by a fixed 0.45, not by the rules that returned data.

Avo chose to reword, not to change the math. ``GOLDEN`` pins what ``compute_composite_scores`` returns today, so
a change of the denominator (or of any score) is red; the wording tests pin what the board and the rules doc now
say the number is. Offline.
"""
from datetime import date
from pathlib import Path

import pytest

from revenuechaser.core.config import RULE_WEIGHTS
from revenuechaser.module_earnings_radar.composite import compute_composite_scores
from revenuechaser.module_earnings_radar.models import RuleResult, TradeCard
from revenuechaser.module_earnings_radar.report import _conf_cell, export_html


def _r(score, coverage=1.0, available=True):
    return RuleResult(score=score, available=available, coverage=coverage)


# name -> (rules, direction, confidence). R8 is given its old 0.10 here, so that the division is seen: with every weight at
# 0 each number is 0. R2, R3 and R7 are in the cases on purpose, because at weight 0 they must move neither number.
GOLDEN = {
    "all_live":         (dict(r2=_r(40), r3=_r(30), r7=_r(20), r8=_r(10)), 10.0, 22.2),
    "r8_missing":       (dict(r2=_r(40), r3=_r(30), r7=_r(20)), 0.0, 0.0),
    "only_r2":          (dict(r2=_r(40)), 0.0, 0.0),
    "r3_r7_oppose":     (dict(r2=_r(40), r3=_r(30), r7=_r(-20), r8=_r(10)), 10.0, 22.2),
    "half_coverage":    (dict(r2=_r(40, .5), r3=_r(30, .5), r7=_r(20, .5), r8=_r(10, .5)), 10.0, 11.1),
    "unavailable_flag": (dict(r2=_r(40), r3=_r(None, 0.0, False), r7=_r(20), r8=_r(10)), 10.0, 22.2),
    "nothing":          ({}, 0.0, 0.0),
}


@pytest.mark.parametrize("name", GOLDEN)
def test_the_composite_numbers_have_not_moved(name, monkeypatch):
    monkeypatch.setitem(RULE_WEIGHTS, "rule8_sentiment", 0.10)
    rules, direction, confidence = GOLDEN[name]
    out = compute_composite_scores(**rules)
    assert out["direction_score"] == direction
    assert out["confidence_score"] == confidence


def _html():
    card = TradeCard(ticker="AAA", name="A Co", cluster="Technology", earnings_date=date(2026, 8, 11),
                     report_time_label="PM")
    return export_html([card], [], {}).read_text(encoding="utf-8")


def test_the_methodology_says_a_missing_rule_still_counts_against_coverage():
    html = _html()
    assert "The denominator is fixed" in html
    assert "still count against Coverage" in html
    assert "no 0 fill." not in html
    assert "Today no rule votes, so Coverage is 0% on every card." in html


def test_the_tooltip_says_the_denominator_is_fixed():
    tip = _conf_cell(0.0)
    assert "÷ a fixed 0.45" in tip
    assert "No rule votes now, so it is 0%" in tip


def test_the_rules_doc_states_what_the_code_divides_by():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "module_earnings_radar" / "00_overview.md").read_text(encoding="utf-8")
    assert "Σ(weight_i × coverage_i) / 0.45" in doc
    assert "while both have a weight above 0" in doc
    assert "when available rules disagree on direction sign" not in doc
