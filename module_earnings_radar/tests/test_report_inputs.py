"""The pure Earnings Radar input readers left after RC-ER0 (#1250, #1964). No store, no network."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.module_earnings_radar import report_inputs


@pytest.mark.parametrize("word, before", [("premarket", True), ("BMO", True), ("pre-market", True),
                                          ("postmarket", False), ("AMC", False), ("afterhours", False),
                                          ("post-market", False),
                                          ("unknown", None), ("", None), (None, None)])
def test_report_time_words(word, before):
    assert report_inputs.is_before_open(word) is before


def test_inputs_of_keeps_the_newest_quarters_reported_by_the_day_in_print_shape():
    rows = [
        {"period_end": date(2025, 3, 31), "report_date": date(2025, 5, 1), "eps_reported": 1.0,
         "eps_estimate": 0.9, "source": "alphavantage/earnings"},
        {"period_end": date(2025, 6, 30), "report_date": "2025-08-01", "eps_reported": 1.1,
         "eps_estimate": 1.0, "source": "yahoo/earnings"},
        {"period_end": date(2025, 9, 30), "report_date": date(2025, 10, 30), "eps_reported": 1.2,
         "eps_estimate": 1.1, "source": "alphavantage/earnings"},
    ]
    got = report_inputs.inputs_of(rows, date(2025, 9, 1))
    assert got == [
        {"fiscal_date_ending": "2025-03-31", "report_date": "2025-05-01", "eps_reported": 1.0,
         "eps_estimate": 0.9, "source": "alphavantage/earnings"},
        {"fiscal_date_ending": "2025-06-30", "report_date": "2025-08-01", "eps_reported": 1.1,
         "eps_estimate": 1.0, "source": "yahoo/earnings"},
    ]

