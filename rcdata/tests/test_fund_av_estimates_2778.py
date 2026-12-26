"""The ``EARNINGS_ESTIMATES`` lane of the transcripts run (#2778): one answer per company, kept whole, for R1."""
from __future__ import annotations

import hashlib
import json
import os
import time

import pytest

from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.fundamentals import av_earnings, av_estimates, common, transcripts

from . import fund_fixture as fx
from .test_fund_transcripts_1214 import KEY, MEASURED, _asked, av  # noqa: F401 - av is a fixture

#: IBM's answer of 24 Dec 2026 (Alpha Vantage's own demo), one row and fewer fields: a missing count is null.
ANSWER = json.dumps({"symbol": "MSFT", "estimates": [
    {"date": "2027-12-31", "horizon": "fiscal year", "eps_estimate_average": "13.2588",
     "eps_estimate_average_30_days_ago": "13.2386", "eps_estimate_revision_up_trailing_30_days": "17.0000",
     "eps_estimate_revision_down_trailing_30_days": None}]}, indent=4)
E = av_estimates.FUNCTION


COMPANIES = av_estimates.companies                                 # the ``av`` fixture replaces it


def _list(monkeypatch, *names: str) -> None:
    monkeypatch.setattr(av_estimates, "companies", lambda: list(names))


def _meta(ticker: str) -> dict:
    return base.read_raw_json(common.meta_path(common.raw_dir(av_estimates.FOLDER) / ticker / "2026-10-28.json.gz"))


def test_estimates_go_after_the_newest_calls_and_before_the_older_quarters(av, monkeypatch):  # noqa: F811
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"MSFT"})
    monkeypatch.setattr(transcripts, "PILOT_CALLS", 0)
    monkeypatch.setattr(transcripts, "PANEL_SKIP", frozenset())
    monkeypatch.setattr(av_earnings, "labels_between", lambda t, start, end: ["2024Q2"])
    av.add(f"function={E}", ANSWER)
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM", "GONEQ")
    fx.run(transcripts.NAME, "2026-10-28")
    F = transcripts.FUNCTION
    assert _asked(av) == [(F, "MSFT", "2025Q1"), (F, "HEI", "2024Q4"), (E, "TM", None), (E, "GONEQ", None),
                          (F, "MSFT", "2024Q2"), (F, "HEI", "2024Q2")], _asked(av)   # the watch lists' too
    av.requests.clear()
    fx.run(transcripts.NAME, "2026-10-29")
    assert av.requests == []                                       # one answer is enough: never asked again


def test_the_answer_is_kept_whole_and_an_empty_one_too_but_never_a_refusal(av, monkeypatch):  # noqa: F811
    def answer(request):
        t = request.url.params.get("symbol")
        body = {"TM": ANSWER, "NONE": "{}", "BAD": '{"Error Message": "Invalid API call"}',
                "SLOW": '{"Note": "Please spread out your requests."}'}.get(t, MEASURED)
        return 200, body.encode(), {}
    av.add("av.test/query", answer)
    _list(monkeypatch, "TM", "NONE", "BAD", "SLOW")
    check = fx.run(transcripts.NAME, "2026-10-28")
    folder = common.raw_dir(av_estimates.FOLDER)
    assert base.read_raw(folder / "TM" / "2026-10-28.json.gz") == ANSWER.encode()
    meta = _meta("TM")
    assert meta["rows"] == 1 and meta["sha256"] == hashlib.sha256(ANSWER.encode()).hexdigest() and meta["fetched_at"]
    assert _meta("NONE")["rows"] == 0
    assert not [*(folder / "BAD").glob("*.json.gz"), *(folder / "SLOW").glob("*.json.gz")]
    assert "1 answered, 1 empty, 1 unknown, 1 refused, 0 left" in check["note"], check["note"]
    assert av_estimates.waiting() == []
    day_ago = time.time() - 24.1 * 3600
    os.utime(folder / "SLOW" / "refused", (day_ago, day_ago))
    os.utime(folder / "BAD" / "unknown", (day_ago, day_ago))
    assert av_estimates.waiting() == ["SLOW"]                      # a refusal is asked again a day later
    assert KEY.encode() not in b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())


@pytest.mark.parametrize("body, calls", [
    (b'{"Information": "premium endpoint"}', av_estimates.REFUSED_IN_A_ROW),
    (b'{"Error Message": "Invalid API call"}', 12)])
def test_an_endpoint_that_answers_nothing_does_not_eat_the_list(av, monkeypatch, body, calls):  # noqa: F811
    monkeypatch.setattr(av_estimates, "NO_ANSWER_IN_A_ROW", 12)    # under the test key's 25 a day
    def answer(request):
        return 200, (body if request.url.params.get("function") == E else MEASURED.encode()), {}
    av.add("av.test/query", answer)
    _list(monkeypatch, *(f"T{n}" for n in range(calls + 5)))
    for _ in range(2):                                             # the rotation starts a run every two minutes
        fx.run(transcripts.NAME, "2026-10-28")
    assert sum(f == E for f, _, _ in _asked(av)) == calls


def test_a_run_for_a_named_ticker_asks_no_estimate(av, monkeypatch):  # noqa: F811
    av.add("av.test/query", MEASURED)
    _list(monkeypatch, "TM")
    fx.run(transcripts.NAME, "2026-10-28", names=["MSFT"])
    assert av.requests and E not in {f for f, _, _ in _asked(av)}


def test_the_watch_lists_are_asked_first_then_the_rest_of_the_universe(av, monkeypatch):  # noqa: F811
    monkeypatch.setattr(av_estimates, "companies", COMPANIES)
    monkeypatch.setattr(transcripts, "watch_tickers", lambda: {"TM", "HEI-A"})
    assert av_estimates.waiting() == ["HEI-A", "TM", "MSFT", "ORCL"]
