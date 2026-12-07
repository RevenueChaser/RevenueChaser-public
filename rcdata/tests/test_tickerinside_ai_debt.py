"""#1753: TickerInside's AI infrastructure debt through the builder, served as ``market.ai_debt``.

Mocked at the HTTP boundary. Every borrower, number and data set here is invented (F34: nothing read from
TickerInside goes into this public repository).
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import DATASETS, base, tickerinside_ai_debt as ai

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2031, 9, 1, 12, 0, tzinfo=timezone.utc)


def snap(dataset="2031q2", alpha=2.0e9, conv=0.25):
    return {"dataset": dataset, "value_usd": alpha + 1.0e9, "funds": 12, "periods_ended": ["2031-04-30", "2031-06-30"],
            "borrower_kinds": [{"borrower_kind_key": "gpu", "borrower_kind": "GPU", "borrowers": 1, "value_usd": alpha,
                                "convertible_share": conv, "typical_rate": 9.0},
                               {"borrower_kind_key": "dc", "borrower_kind": "DC", "borrowers": 1, "value_usd": 1.0e9,
                                "convertible_share": 0.0, "typical_rate": 5.5}],
            "borrowers": [{"borrower": "Alpha Compute", "slug": "alpha", "borrower_kind_key": "gpu",
                           "value_usd": alpha, "convertible_share": conv, "funds": 9, "typical_rate": 9.0},
                          {"borrower": "Beta Racks", "slug": "beta", "borrower_kind_key": "dc",
                           "value_usd": 1.0e9, "convertible_share": 0.0, "funds": 4, "typical_rate": 5.5}]}


def hist(*labels):
    return {"data_sets": [{"dataset": d, "value_usd": 1.0e9, "funds": 5, "borrowers": 1,
                           "periods_ended": ["x", "y"],
                           "borrower_kinds": [{"borrower_kind_key": "dc", "value_usd": 1.0e9, "borrowers": 1}],
                           "by_borrower": [{"borrower": "Beta Racks", "slug": "beta", "value_usd": 1.0e9,
                                            "funds": 4}]} for d in labels]}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


def _routes(http_mock, s, h, status=200):
    http_mock.routes.clear()
    http_mock.add("/ai-infrastructure-debt.json", s, status=status)
    http_mock.add("/ai-infrastructure-debt/history.json", h)


def _run() -> dict:
    return base.run_request({"dataset": ai.NAME, "params": {}})


def _by(rows):
    return {(r["dataset"], r["row_kind"], r["row_key"]): r for r in rows}


def test_a_run_serves_each_data_set_the_snapshot_whole_and_the_history_for_the_rest(http_mock):
    _routes(http_mock, snap(), hist("2031q1", "2031q2"))
    row = _run()
    assert row["result"] == "changed", row
    assert len(http_mock.requests) == 2, "two files, one request each"
    got = _by(read.ai_debt())
    total = got[("2031q2", "total", "all")]
    assert total["source"] == "snapshot" and total["value_usd"] == 3.0e9 and total["borrowers"] == 2
    assert total["convertible_share"] == pytest.approx(0.5e9 / 3.0e9) and total["periods_ended"] == "2031-04-30,2031-06-30"
    alpha = got[("2031q2", "borrower", "alpha")]
    assert (alpha["kind_key"], alpha["convertible_share"], alpha["typical_rate"], alpha["funds"]) == ("gpu", 0.25, 9.0, 9)
    assert got[("2031q2", "kind", "gpu")]["convertible_share"] == 0.25
    old = got[("2031q1", "borrower", "beta")]
    assert old["source"] == "history" and old["kind_key"] == "dc" and old["convertible_share"] is None
    assert ("2031q1", "borrower", "alpha") not in got


def test_a_newer_data_set_keeps_the_older_ones_snapshot_and_takes_the_newest_history(http_mock):
    _routes(http_mock, snap(), hist("2031q1", "2031q2"))
    _run()
    restated = hist("2031q1", "2031q2", "2031q3")
    restated["data_sets"][0]["value_usd"] = 1.1e9            # TickerInside restates an old set
    _routes(http_mock, snap("2031q3", alpha=4.0e9), restated)
    assert _run()["result"] == "changed"
    got = _by(read.ai_debt())
    assert got[("2031q2", "borrower", "alpha")]["convertible_share"] == 0.25, "the set read whole stays whole"
    assert got[("2031q2", "total", "all")]["source"] == "snapshot"
    assert got[("2031q3", "borrower", "alpha")]["value_usd"] == 4.0e9
    assert got[("2031q1", "total", "all")]["value_usd"] == 1.1e9, "the newest history is served"


@pytest.mark.parametrize("breaks", ["no value", "bad label", "no borrowers"])
def test_a_file_of_another_shape_fails_the_run_and_the_rows_served_stay(http_mock, breaks):
    _routes(http_mock, snap(), hist("2031q2"))
    _run()
    before = read.ai_debt()
    bad = snap("2031q3")
    if breaks == "no value":
        del bad["borrowers"][0]["value_usd"]
    elif breaks == "bad label":
        bad["dataset"] = "2031q3' OR 1=1 --"
    else:
        bad["borrowers"] = []
    _routes(http_mock, bad, hist("2031q2", "2031q3"))
    assert _run()["result"] in ("failed", "skipped")
    rows = [{k: v for k, v in r.items() if k != "status"} for r in read.ai_debt()]
    assert rows == [{k: v for k, v in r.items() if k != "status"} for r in before]
    assert {r["status"] for r in read.ai_debt()} == {"failed"}, "the reader says the newest run failed"


def test_a_failed_request_fails_the_run_and_serves_nothing(http_mock):
    _routes(http_mock, {}, hist("2031q2"), status=404)
    assert _run()["result"] in ("failed", "skipped")
    assert read.ai_debt() == []


def test_the_dataset_is_a_daily_market_source_and_the_need_reads_it():
    from revenuechaser.rcdata import scaffold
    from revenuechaser.rcdata.needs import catalog, screen
    ds = DATASETS[ai.NAME]
    assert (ds.kind, ds.cadence, ds.providers, ds.starts_by_hand) == ("market", "daily", ("tickerinside",), True)
    assert serving.SERVING_SCHEMA_VERSION["market"] >= 7
    assert scaffold.SCHEMA_OF_KIND["market"][ai.TABLE] == list(ai.SCHEMA)
    assert read.DATASET_OF_TABLE[ai.TABLE] == ai.NAME and read.KIND_OF_TABLE[ai.TABLE] == "market"
    need = catalog.NEEDS["market.ai_debt"]
    assert need.reader is read.ai_debt and need.day_column is None and need.providers == ("tickerinside",)
    assert ai.NAME in screen.DATASETS and ai.NAME in screen.NO_TIER_DATASET_WORDS
    assert ai.TABLE in serving.SHRINKS_BY_CHOICE


def test_no_market_file_reads_as_no_rows():
    assert read.ai_debt() == []
