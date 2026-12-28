"""#2377 (NC2-I1): the five sec form needs judge the whole table by its newest filing day.

One company's newest annual report may be 400 days old (``max_lag``), but a table whose newest filing is weeks old
means the nightly fetch stopped, and the Data screen read it ``fresh`` for 400 days. The summary now uses
``table_max_lag`` (14 days, release 35); ``ask`` for named companies keeps ``max_lag``.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from revenuechaser.rcdata import needs

SEC = ("sec.whole", "sec.business", "sec.proxy", "sec.release", "sec.note")
TODAY = date(2026, 12, 17)


def _summary(monkeypatch, need: str, newest: date) -> dict:
    monkeypatch.setattr(needs.serve, "reference_session", lambda: TODAY)
    monkeypatch.setattr(needs.serve.read, "table_summary", lambda *a, **kw: {
        "row_count": 5, "key_count": 5, "newest_day": newest, "status": "ok", "dataset": "sec/forms",
        "sample_rows": []})
    return needs.summary(need, count=False)


@pytest.mark.parametrize("need", SEC)
def test_a_table_with_nothing_new_past_its_bound_is_stale(monkeypatch, need):
    bound = needs.catalog.NEEDS[need].table_max_lag
    assert bound == (needs.catalog.RELEASE_TABLE_MAX_LAG_DAYS if need == "sec.release"
                     else needs.catalog.TABLE_MAX_LAG_DAYS)
    got = _summary(monkeypatch, need, TODAY - timedelta(days=bound + 7))
    assert got["state"] == "stale" and got["freshness"]["max_lag"] == bound


def test_a_release_gap_of_four_weeks_is_not_a_stopped_fetch(monkeypatch):
    assert _summary(monkeypatch, "sec.release", TODAY - timedelta(days=28))["state"] == "fresh"


@pytest.mark.parametrize("need", SEC)
def test_a_table_filed_into_this_week_is_fresh(monkeypatch, need):
    assert _summary(monkeypatch, need, TODAY - timedelta(days=2))["state"] == "fresh"


def test_a_company_asked_by_ticker_is_served_and_as_old_as_its_last_report(monkeypatch):
    """#3071: the tickers asked were compared with the rows' CIKs, and a company read at its last filing was stale."""
    monkeypatch.setattr(needs.serve, "reference_session", lambda: TODAY)
    monkeypatch.setattr(needs.serve.read, "dataset_status", lambda name: "ok")
    monkeypatch.setattr(needs.serve.read, "fundamental_companies", lambda tickers: [
        {"cik": "320193", "ticker": "AAPL", "facts_as_of": date(2026, 11, 5)}])
    got = needs.ask("fundamentals.companies", tickers=["AAPL", "NOPE"])
    assert got.coverage["missing"] == ["NOPE"] and got.coverage["served"] == 1
    assert got.state == "fresh"
    assert _summary(monkeypatch, "fundamentals.companies", TODAY - timedelta(days=21))["state"] == "stale"


def test_a_need_without_a_table_bound_still_uses_its_own_lag(monkeypatch):
    spec = needs.catalog.NEEDS["sec.read"]
    assert spec.table_max_lag is None
    assert _summary(monkeypatch, "sec.read", TODAY - timedelta(days=21))["state"] == "fresh"
