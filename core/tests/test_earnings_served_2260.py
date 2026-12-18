"""#2260 BC-SWING-F4: the served earnings calendars (``fundamentals.earnings_event``) behind the next-date fallback."""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from revenuechaser.core import earnings_dates as ed
from revenuechaser.rcdata import needs

TODAY = date(2026, 12, 18)


def _row(ticker, report_date, source=ed.FINNHUB_CALENDAR_SOURCE, source_as_of=TODAY):
    return {"ticker": ticker, "report_date": report_date, "source": source, "source_as_of": source_as_of}


def test_fresh_finnhub_calendar_is_read_and_past_dates_are_dropped(monkeypatch):
    rows = [
        _row("AAA", TODAY + timedelta(days=20)),
        _row("AAA", TODAY + timedelta(days=10)),
        _row("BBB", TODAY - timedelta(days=1)),
    ]
    calls = []

    def fake_ask(need, **kw):
        calls.append((need, kw))
        return SimpleNamespace(rows=rows)

    monkeypatch.setattr(needs, "ask", fake_ask)
    assert ed.served_next_dates(TODAY) == {"AAA": TODAY + timedelta(days=10)}
    assert calls == [("fundamentals.earnings_event",
                      {"as_of": TODAY, "start": TODAY, "end": TODAY + timedelta(days=ed.SERVED_HORIZON_DAYS)})]


def test_a_finnhub_snapshot_too_old_and_no_av_rows_is_empty(monkeypatch):
    old = TODAY - timedelta(days=10)
    rows = [_row("AAA", TODAY + timedelta(days=10), source_as_of=old)]
    monkeypatch.setattr(needs, "ask", lambda *a, **k: SimpleNamespace(rows=rows))
    assert ed.served_next_dates(TODAY) == {}


def test_a_failed_calendar_read_returns_empty(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no store")

    monkeypatch.setattr(needs, "ask", boom)
    assert ed.served_next_dates(TODAY) == {}
