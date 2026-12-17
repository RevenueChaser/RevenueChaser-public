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


def test_inputs_of_hands_every_known_quarter_so_unusable_rows_never_shorten_r2():
    """ER-R2-F1: 6 quarters with no estimate among the newest 14 used to leave R2 fewer than 8 usable ones."""
    rows = [{"period_end": date(2020 + i // 4, 3 * (i % 4) + 1, 28), "report_date": date(2020 + i // 4, 3 * (i % 4) + 2, 1),
             "eps_reported": 1.0, "eps_estimate": None if i >= 10 else 0.9, "source": "x"} for i in range(16)]
    got = report_inputs.inputs_of(rows, date(2030, 1, 1))
    assert len(got) == 16 and sum(r["eps_estimate"] is not None for r in got) == 10
