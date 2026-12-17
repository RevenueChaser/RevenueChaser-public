"""#2361 (LA4-I1, LA4-F1): ``check`` derives a KPI's direction from its quote instead of trusting the model's label.

LA4-D5 counted a wrong label on 89 of 105 paired answers, mostly a direction whose quote holds no comparison. A
quote with no comparison is a ``stated`` level; a ``beat`` or ``miss`` (``above_plan``, ``below_plan``) needs an
expectation, a plan, a guide or a consensus in the quote, not only last year.
"""
from __future__ import annotations

import json

from revenuechaser.rcdata import call_read as cr

TURNS = [
    {"quarter": "2026Q2", "speaker": "Jane CFO", "title": "CFO",
     "content": "Segment revenue was $40 million, up 8% year-over-year. Backlog rose to $9 million. "
                "Cloud revenue of $12 million came in ahead of our plan. Units grew 5% compared to last year and we "
                "expect that to continue. EPS of $1.10 was above the Street estimate of $1.02. Sales to Target grew "
                "to $40 million."},
]


def _kpis(*items) -> list[dict]:
    body = {f: [] for f in cr.LIST_FIELDS}
    body["segment_kpis"] = [{"name": "kpi", "unit": "", "source": "T0", **i} for i in items]
    return cr.check(cr.parse(json.dumps(body)), cr.build_user("ACME", "2026Q2", TURNS, None))["segment_kpis"]


def test_a_direction_whose_quote_holds_no_comparison_is_stated():
    got = _kpis({"direction": "up", "value": 9, "quote": "Backlog rose to $9 million"})
    assert [(k["direction"], k["compared"]) for k in got] == [("stated", False)]


def test_a_compared_direction_is_kept():
    got = _kpis({"direction": "up", "value": 8, "quote": "Segment revenue was $40 million, up 8% year-over-year"})
    assert [(k["direction"], k["compared"]) for k in got] == [("up", True)]


def test_a_beat_needs_an_expectation_or_plan_not_only_last_year():
    got = _kpis({"direction": "beat", "value": 5, "quote": "Units grew 5% compared to last year"},
                {"direction": "above_plan", "value": 12,
                 "quote": "Cloud revenue of $12 million came in ahead of our plan"})
    assert [k["direction"] for k in got] == ["stated", "above_plan"]


def test_a_beat_against_an_estimate_is_kept_and_a_bare_expect_is_not_an_expectation():
    got = _kpis({"direction": "beat", "value": 1.10, "quote": "EPS of $1.10 was above the Street estimate of $1.02"},
                {"direction": "beat", "value": 5,
                 "quote": "Units grew 5% compared to last year and we expect that to continue"},
                {"direction": "beat", "value": 40, "quote": "Sales to Target grew to $40 million"})
    assert [(k["direction"], k["compared"]) for k in got] == [("beat", True), ("stated", True), ("stated", False)]
