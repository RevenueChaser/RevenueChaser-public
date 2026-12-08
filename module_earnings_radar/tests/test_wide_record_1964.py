"""The wide forward record of R2 (#1964). Offline; temp store; the two store reads are faked.

Company 0000000001 (AAA) has eight quarters reported, all beats (actual 1.10 against 1.00), so R2 scores it; company
0000000002 (BBB) has two quarters, too few, so it is recorded with ``available`` false. The run is on the New York
evening of 2026-10-16.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import rawstore
from revenuechaser.module_earnings_radar import wide_record
from revenuechaser.module_earnings_radar.rules import rule2_guidance

NOW = datetime(2026, 10, 16, 22, 0, tzinfo=timezone.utc)      # 18:00 New York
DAY = date(2026, 10, 16)


def _quarters(cik, ticker, n, *, first=2024, actual=1.10):
    rows = []
    for i in range(n):
        y, q = first + i // 4, i % 4
        rows.append({"cik": cik, "ticker": ticker, "period_end": date(y, 3 * q + 1, 28),
                     "report_date": date(y, 3 * q + 2, 20), "eps_reported": actual, "eps_estimate": 1.00,
                     "source": "alphavantage/earnings"})
    return rows


@pytest.fixture
def store(monkeypatch):
    data = {"reported": _quarters("0000000001", "AAA", 8) + _quarters("0000000002", "BBB", 2),
            "events": [{"cik": "0000000001", "report_date": date(2026, 11, 5), "confirmed": False}]}
    monkeypatch.setattr(wide_record.market_read, "earnings_reported", lambda cik=None: list(data["reported"]))
    monkeypatch.setattr(wide_record.market_read, "earnings_events",
                        lambda cik=None, start=None, end=None: [e for e in data["events"]
                                                                if start <= e["report_date"] <= end])
    return data


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _rows(cik):
    return rawstore.query("SELECT * FROM earnings_wide_record WHERE cik = ? ORDER BY record_date", [cik],
                          db="forecast")


def test_one_company_with_history_gives_one_row(rawstore_tmp_db, store):
    wide_record.run(now=NOW, run_id="n1")
    got = _rows("0000000001")
    assert len(got) == 1
    r = got[0]
    live = rule2_guidance.score("AAA", wide_record.inputs_of(store["reported"][:8], DAY))
    assert (r["ticker"], r["component"], r["record_date"]) == ("AAA", "rule2_guidance", DAY)
    assert r["available"] is True and r["score"] == live.score and r["score"] > 0
    assert r["expected_report_date"] == date(2026, 11, 5)
    assert len(_json(r["inputs"])) == 8 and r["source"] == "alphavantage/earnings"
    assert r["model_version"] == wide_record.MODEL_VERSION and r["run_id"] == "n1"


def test_a_second_run_the_same_day_adds_nothing(rawstore_tmp_db, store):
    wide_record.run(now=NOW, run_id="n1")
    res = wide_record.run(now=NOW, run_id="n2")
    assert res["new"] == 0 and res["written"] == 0
    assert [r["run_id"] for r in _rows("0000000001")] == ["n1"]


def test_a_name_with_too_little_history_is_stored_unavailable(rawstore_tmp_db, store):
    wide_record.run(now=NOW, run_id="n1")
    (r,) = _rows("0000000002")
    assert r["available"] is False and r["score"] is None


def test_the_input_hash_changes_when_an_input_row_changes(rawstore_tmp_db, store):
    wide_record.run(now=NOW, run_id="n1")
    store["reported"][0] = {**store["reported"][0], "eps_estimate": 1.05}       # a restated estimate
    wide_record.run(now=datetime(2026, 10, 17, 22, 0, tzinfo=timezone.utc), run_id="n2")
    got = _rows("0000000001")
    assert len(got) == 2 and got[0]["input_sha256"] != got[1]["input_sha256"]
    assert [r["record_date"] for r in got] == [DAY, date(2026, 10, 17)]


def test_a_quarter_reported_after_the_record_day_is_not_an_input(rawstore_tmp_db, store):
    late = _quarters("0000000001", "AAA", 1, first=2026)[0] | {"period_end": date(2026, 9, 30),
                                                                 "report_date": date(2026, 10, 20)}
    store["reported"].append(late)
    wide_record.run(now=NOW, run_id="n1")
    (r,) = _rows("0000000001")
    assert all(i["report_date"] <= "2026-10-16" for i in _json(r["inputs"]))


def test_the_first_write_wins_on_the_same_key(rawstore_tmp_db):
    base = {"cik": "0000000009", "component": "rule2_guidance", "model_version": "w1:x", "input_sha256": "h",
            "ticker": "ZZZ", "record_date": DAY, "score": 30.0, "available": True}
    rawstore.write_rows("earnings_wide_record", [base])
    rawstore.write_rows("earnings_wide_record", [base | {"score": -60.0, "record_date": date(2026, 10, 17)}])
    (r,) = _rows("0000000009")
    assert (r["score"], r["record_date"]) == (30.0, DAY)
