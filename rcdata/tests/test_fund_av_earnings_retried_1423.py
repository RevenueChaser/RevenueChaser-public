"""#1423 G-13: ``alphavantage/earnings`` closes a refused company's row when a later run asks it again and gets an
answer. ``ctx.issue`` only added rows, so a company refused once stayed open after it was read (3 open on 6 Dec
2026). Alpha Vantage is mocked at the HTTP boundary."""
from __future__ import annotations

import json
from datetime import date

import pytest

from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build.fundamentals import av_earnings

from . import fund_fixture as fx

REFUSAL = '{"Note": "Thank you for using Alpha Vantage!"}'
ANSWER = json.dumps({"symbol": "MSFT", "quarterlyEarnings": [
    {"fiscalDateEnding": "2026-09-30", "reportedDate": "2026-10-27", "reportedEPS": "3.30",
     "estimatedEPS": "3.10", "surprise": "0.2", "surprisePercentage": "6.45", "reportTime": "post-market"}]})


@pytest.fixture
def av(monkeypatch, http_mock):
    monkeypatch.setenv("RC_ALPHAVANTAGE_BASE", "https://av.test")
    monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "av-test-key-not-a-real-one")
    fx.spine()
    from revenuechaser.rcdata import read
    events = [{"cik": "789019", "report_date": date(2026, 10, 27)},
              {"cik": "1341439", "report_date": date(2026, 10, 26)}]
    monkeypatch.setattr(read, "earnings_events", lambda **kw: list(events))
    return http_mock


def _refused_open() -> list[str]:
    return sorted(i["key"] for i in ops.open_issues(av_earnings.NAME, limit=20)[1] if i["kind"] == "source")


def test_a_refused_company_answered_by_the_next_run_closes_its_row(av):
    av.add("av.test/query", REFUSAL)
    fx.run(av_earnings.NAME, "2026-10-28")
    assert _refused_open() == ["MSFT", "ORCL"]
    av.routes.clear()
    av.add("symbol=ORCL", REFUSAL)
    av.add("av.test/query", ANSWER)
    fx.run(av_earnings.NAME, "2026-10-29")
    assert av_earnings._newest("MSFT") == date(2026, 10, 29)
    assert _refused_open() == ["ORCL", "ORCL"]                    # refused again: both of its rows stay open
