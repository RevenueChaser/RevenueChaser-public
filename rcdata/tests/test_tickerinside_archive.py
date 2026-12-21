"""#1945: the daily internal archive of TickerInside's fund files and flows files (``tickerinside/archive``).

Mocked at the HTTP boundary. Every fund, holding, weight and flow here is invented (F34: nothing read from
TickerInside goes into this public repository).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops
from revenuechaser.rcdata.build import DATASETS, base, tickerinside_archive as arc

pytestmark = pytest.mark.usefixtures("kinds_full")

NOW = datetime(2031, 9, 2, 12, 0, tzinfo=timezone.utc)


def fund(t: str, holdings: dict, as_of="2031-08-29") -> bytes:
    return json.dumps({"ticker": t, "holdings": holdings, "holdings_as_of": as_of,
                       "source_layer": "issuer"}).encode("utf-8")


def site(http_mock, funds: dict[str, bytes], flows=b"ticker,net\nZZZ,1\n", series=b'{"closes": []}'):
    """The night's files: the manifest names the sum list's sha256 and each flows family's."""
    sums = "".join(f"{hashlib.sha256(b).hexdigest()}  api/v1/fund/{t.lower()}.json\n"
                   for t, b in funds.items()).encode("utf-8")
    manifest = {"files": {"list_sha256": hashlib.sha256(sums).hexdigest()},
                "families": {"flows.csv": {"sha256": hashlib.sha256(flows).hexdigest()},
                             "etf-flows/": {"sha256": hashlib.sha256(series).hexdigest()}}}
    http_mock.routes.clear()
    http_mock.requests.clear()
    http_mock.add("/manifest.json", manifest)
    http_mock.add("/sha256sums.txt.gz", sums)
    http_mock.add("/flows.csv", flows)
    http_mock.add("/etf-flows/series.json", series)
    for t, b in funds.items():
        http_mock.add(f"/fund/{t.lower()}.json", b)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)


def _run(**params) -> dict:
    return base.run_request({"dataset": arc.NAME, "params": params}, sleep=lambda s: None)


def _parquet() -> list[tuple]:
    path = arc.partition(calendar.today_ny())
    return duckdb.sql(f"SELECT fund, ticker_raw, ticker, weight FROM read_parquet('{path}') "
                      "ORDER BY fund, weight DESC").fetchall()


def test_the_first_run_keeps_every_fund_file_and_both_flows_files(http_mock):
    site(http_mock, {"AAA": fund("AAA", {"ZZZ": 60.0, "YY.B": 40.0}), "BBB": fund("BBB", {"ZZZ": 100.0})})
    row = _run()
    assert row["result"] == "changed", row
    day = arc.day_dir(calendar.today_ny())
    assert set(arc.read_funds(day / arc.FUNDS_RAW)) == {"AAA", "BBB"}
    assert (day / "flows.csv.gz").exists() and (day / "etf-flows-series.json.gz").exists()
    assert _parquet() == [("AAA", "ZZZ", "ZZZ", 60.0), ("AAA", "YY.B", "YY-B", 40.0), ("BBB", "ZZZ", "ZZZ", 100.0)]


def test_a_later_night_asks_only_the_fund_files_and_flows_that_changed(http_mock, monkeypatch):
    a, b = fund("AAA", {"ZZZ": 60.0}), fund("BBB", {"ZZZ": 100.0})
    site(http_mock, {"AAA": a, "BBB": b})
    _run()
    monkeypatch.setattr(calendar, "_now", lambda: NOW.replace(day=3))
    site(http_mock, {"AAA": a, "BBB": fund("BBB", {"ZZZ": 90.0, "XXX": 10.0}, as_of="2031-09-02")})
    assert _run()["result"] == "changed"
    asked = [r.url.path for r in http_mock.requests]
    assert not any("/fund/aaa" in p for p in asked), "an unchanged fund file is not asked again"
    assert not any(p.endswith(("/flows.csv", "/series.json")) for p in asked), "unchanged flows are not asked again"
    assert set(arc.read_funds(arc.day_dir(calendar.today_ny()) / arc.FUNDS_RAW)) == {"BBB"}
    assert _parquet() == [("BBB", "ZZZ", "ZZZ", 90.0), ("BBB", "XXX", "XXX", 10.0)]


def test_a_fund_file_of_another_shape_is_not_kept_and_is_asked_again(http_mock, monkeypatch):
    site(http_mock, {"AAA": fund("AAA", {"ZZZ": 1.0}), "BBB": fund("CCC", {"ZZZ": 1.0})})
    _run()
    assert set(arc.read_funds(arc.day_dir(calendar.today_ny()) / arc.FUNDS_RAW)) == {"AAA"}
    assert "BBB" not in arc.read_kept()["fund"]
    monkeypatch.setattr(calendar, "_now", lambda: NOW.replace(day=3))
    http_mock.requests.clear()
    _run()
    assert any("/fund/bbb" in r.url.path for r in http_mock.requests)


def test_a_funds_file_cut_by_a_kill_keeps_its_whole_lines_and_the_next_run_asks_the_rest(http_mock):
    """#2273 item 24: a kill while a line is appended leaves a gzip member without its end. Reading keeps the lines
    before it instead of raising, and the next run rewrites the file so the lines it appends are read too."""
    site(http_mock, {"AAA": fund("AAA", {"ZZZ": 60.0}), "BBB": fund("BBB", {"ZZZ": 100.0})})
    _run()
    funds = arc.day_dir(calendar.today_ny()) / arc.FUNDS_RAW
    funds.write_bytes(funds.read_bytes()[:-20])           # BBB's line was being written when the run was killed
    arc.kept_path().unlink()                              # a killed run never wrote its kept list
    assert set(arc.read_funds(funds)) == {"AAA"}
    http_mock.requests.clear()
    assert _run()["result"] == "changed"
    asked = [r.url.path for r in http_mock.requests]
    assert any("/fund/bbb" in p for p in asked) and not any("/fund/aaa" in p for p in asked)
    assert set(arc.read_funds(funds)) == {"AAA", "BBB"}
    assert _parquet() == [("AAA", "ZZZ", "ZZZ", 60.0), ("BBB", "ZZZ", "ZZZ", 100.0)]
    assert [r["kind"] for r in ops.rows("build_issues") if r["dataset"] == arc.NAME] == ["raw_unreadable"]


def test_a_sum_list_the_manifest_does_not_name_fails_the_run_and_keeps_nothing(http_mock):
    site(http_mock, {"AAA": fund("AAA", {"ZZZ": 1.0})})
    http_mock.routes.insert(0, ("/sha256sums.txt.gz", b"0" * 64 + b"  api/v1/fund/aaa.json\n", 200, {}))
    assert _run()["result"] in ("failed", "skipped")
    assert not arc.day_dir(calendar.today_ny()).exists()


def test_the_backfill_keeps_each_listed_funds_history_once(http_mock):
    http_mock.add("/history.json", {"funds": [{"t": "AAA"}, {"t": "BBB"}]})
    http_mock.add("/history/aaa.json", b'{"ticker": "AAA"}')
    http_mock.add("/history/bbb.json", b'{"ticker": "BBB"}')
    _run(mode="backfill")
    assert {p.name for p in arc.history_dir().iterdir()} == {"AAA.json.gz", "BBB.json.gz"}
    http_mock.requests.clear()
    _run(mode="backfill")
    assert not any("/history/" in r.url.path for r in http_mock.requests), "a kept history is not asked again"


def test_the_dataset_is_a_hand_started_daily_market_source_with_no_served_table():
    from revenuechaser.rcdata.needs import screen
    ds = DATASETS[arc.NAME]
    assert (ds.kind, ds.cadence, ds.providers, ds.starts_by_hand, ds.tables) == (
        "market", "daily", ("tickerinside",), True, ())
    assert arc.NAME in screen.DATASETS and arc.NAME in screen.NO_TIER_DATASET_WORDS
