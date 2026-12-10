"""``nasdaq/earnings_calendar``: daily snapshots of Nasdaq's coming report days for the EC02 measurement (avo, 10 Dec
2026). Invented rows only; no network."""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.rcdata.build import DATASETS
from revenuechaser.rcdata.build.base import SourceError
from revenuechaser.rcdata.build.fundamentals import nasdaq_earnings as ne


def test_the_window_is_the_weekdays_of_the_next_four_weeks():
    got = ne.days(date(2026, 12, 11))                  # a Friday
    assert got[0] == date(2026, 12, 11) and got[1] == date(2026, 12, 14)
    assert all(d.weekday() < 5 for d in got) and len(got) == 21


def test_rows_carry_their_day_and_the_hour_in_one_vocabulary():
    body = json.dumps({
        "2026-12-14": {"data": {"rows": [{"symbol": "aaa", "time": "time-pre-market", "fiscalQuarterEnding": "Oct/2026"},
                                         {"symbol": "BBB", "time": "time-not-supplied"}, {"symbol": ""}]}},
        "2026-12-15": {"data": {"rows": None}}})
    assert ne.parse(body) == [
        {"symbol": "AAA", "report_date": date(2026, 12, 14), "time_of_day": "pre-market", "fiscal_period": "Oct/2026"},
        {"symbol": "BBB", "report_date": date(2026, 12, 14), "time_of_day": None, "fiscal_period": None}]


def test_an_answer_without_data_is_refused():
    with pytest.raises(SourceError):
        ne.parse_day(date(2026, 12, 14), {"status": {"rCode": 400}})


def test_it_is_registered_and_serves_nothing():
    ds = DATASETS[ne.NAME]
    assert ds.providers == ("nasdaq",) and ds.tables == () and ds.feeds == ()
