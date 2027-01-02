"""#1819: Kalshi's odds for Fed decisions and inflation through the builder, served as ``market.prediction_odds``.

Mocked at the HTTP boundary. Every ticker suffix, label and number in this file is invented: Kalshi's permission keeps
its data on one machine, so nothing read from Kalshi may stand in this public repository.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.module_settings import newdata
from revenuechaser.rcdata import needs, ops, read, scaffold, serving_versions
from revenuechaser.rcdata.build import DATASETS, base, state
from revenuechaser.rcdata.build import kalshi_macro_odds as odds
from revenuechaser.rcdata.needs import catalog, screen

pytestmark = pytest.mark.usefixtures("kinds_full")

# Inside the NYSE holiday table (it ends at 2028).
NOW = datetime(2027, 3, 10, 17, 0, tzinfo=timezone.utc)        # Wednesday, noon in New York
DAY = date(2027, 3, 10)
BEFORE = DAY - timedelta(days=1)
REPO = Path(odds.__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    monkeypatch.setattr(odds, "PAUSE_S", 0.0)


def contract(ticker: str, bid="0.4100", ask="0.4300", **more) -> dict:
    return {"ticker": ticker, "yes_sub_title": "Invented label", "strike_type": "greater", "floor_strike": 9.1,
            "yes_bid_dollars": bid, "yes_ask_dollars": ask, "last_price_dollars": "0.4200", "volume_fp": "77.00",
            "volume_24h_fp": "5.00", "open_interest_fp": "33.00", "close_time": "2027-03-17T18:00:00Z",
            "status": "active", **more}


def event(series: str, *markets: dict, tag: str = "99XYZ") -> dict:
    return {"event_ticker": f"{series}-{tag}", "title": "Invented question?", "sub_title": "Invented month",
            "markets": list(markets)}


def three() -> dict[str, list]:
    return {s: [event(s, contract(f"{s}-99XYZ-A"), contract(f"{s}-99XYZ-B"))] for s in odds.SERIES}


def _serve(http_mock, series: dict[str, list], cursor: str = "") -> None:
    http_mock.routes.clear()
    for name, events in series.items():
        http_mock.add(f"series_ticker={name}&", {"events": events, "cursor": cursor})


def _run(as_of: date | None = None, *, wait: bool = True) -> dict:
    """One run; ``wait`` lets the hour since the last one pass first."""
    if wait:
        odds._gate().unlink(missing_ok=True)
    return base.run_request({"dataset": odds.NAME, "params": {} if as_of is None else {"as_of": as_of.isoformat()}})


def _raw_files() -> list[Path]:
    return sorted(odds.raw_dir().rglob("*.json.gz"))


def _issues() -> list[dict]:
    return ops.open_issues(odds.NAME, limit=50)[1]


# ── What is asked, and what is served ───────────────────────────────────────────────────────────────────────────

def test_one_run_asks_each_series_once_and_serves_its_contracts(http_mock):
    _serve(http_mock, three())
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 6, row
    assert [dict(r.url.params) for r in http_mock.requests] == [
        {"series_ticker": s, "status": "open", "with_nested_markets": "true", "limit": "200"} for s in odds.SERIES]
    got = {r["market_ticker"]: r for r in read.prediction_odds()}
    one = got["KXCPIYOY-99XYZ-A"]
    assert (one["snapshot_date"], one["series_ticker"], one["event_ticker"]) == (DAY, "KXCPIYOY", "KXCPIYOY-99XYZ")
    assert (one["yes_bid"], one["yes_ask"], one["last_price"], one["floor_strike"], one["cap_strike"]) == \
        (0.41, 0.43, 0.42, 9.1, None)
    assert (one["volume"], one["volume_24h"], one["open_interest"], one["market_status"]) == (77.0, 5.0, 33.0, "active")
    assert (one["event_title"], one["event_subtitle"], one["label"]) == \
        ("Invented question?", "Invented month", "Invented label")
    assert one["closes_at"] == datetime(2027, 3, 17, 18, tzinfo=timezone.utc).timestamp()
    answer = needs.ask("market.prediction_odds")
    assert len(answer.rows) == 6 and answer.state == "fresh", answer.state


def test_the_request_names_a_generic_reader_and_no_contact(http_mock, monkeypatch):
    monkeypatch.setenv(base.CONTACT_ENV, "someone@example.org")
    _serve(http_mock, three())
    _run()
    assert {r.headers["User-Agent"] for r in http_mock.requests} == {"market-data-reader/1.0 (personal, non-commercial)"}
    assert {r.url.host for r in http_mock.requests} == {"external-api.kalshi.com"}


def test_a_second_page_is_asked_with_the_cursor_and_a_run_of_pages_without_end_fails(http_mock):
    pages = {"": ([event("KXCPIYOY", contract("KXCPIYOY-99XYZ-A"))], "next1"),
             "next1": ([event("KXCPIYOY", contract("KXCPIYOY-98XYZ-A"), tag="98XYZ")], "")}

    def paged(request):
        events, cursor = pages[request.url.params.get("cursor", "")]
        return 200, {"events": events, "cursor": cursor}, {}

    _serve(http_mock, {s: e for s, e in three().items() if s != "KXCPIYOY"})
    http_mock.add("series_ticker=KXCPIYOY&", paged)
    assert _run()["rows"] == 6
    assert len(http_mock.calls("KXCPIYOY")) == 2
    _serve(http_mock, three(), cursor="more")
    http_mock.requests.clear()
    assert _run()["result"] == "failed"
    assert len(http_mock.requests) == odds.MAX_PAGES


def test_no_market_file_reads_as_no_rows():
    assert read.prediction_odds() == []


# ── The gate and the refusals ───────────────────────────────────────────────────────────────────────────────────

def test_a_second_run_within_the_hour_asks_nothing(http_mock):
    _serve(http_mock, three())
    _run()
    asked = len(http_mock.requests)
    assert _run(wait=False)["result"] == "skipped"
    assert len(http_mock.requests) == asked and len(read.prediction_odds()) == 6


def test_a_run_that_failed_holds_the_next_one_back_too(http_mock):
    _serve(http_mock, three())
    http_mock.routes.insert(0, ("KXFEDDECISION", {"error": "busy"}, 503, {}))
    assert _run()["result"] == "failed"
    assert len(http_mock.requests) == 1, "a 5xx is not asked again in the run"
    assert _run(wait=False)["result"] == "skipped" and len(http_mock.requests) == 1


@pytest.mark.parametrize("header,at_least", [({}, 3600), ({"Retry-After": "7200"}, 7200), ({"Retry-After": "5"}, 3600),
                                             ({"Retry-After": "soon"}, 3600),
                                             ({"Retry-After": "99999999999"}, 99999999999)])
def test_a_429_stops_the_run_at_once_and_its_wait_is_kept_whole(http_mock, header, at_least):
    _serve(http_mock, three())
    _run()
    raws, asked = _raw_files(), len(http_mock.requests)
    http_mock.routes.insert(0, ("KXCPIYOY", {"error": "slow down"}, 429, header))
    now = datetime.now(timezone.utc).timestamp()
    row = _run()
    assert row["result"] == "skipped", "not failed: a failed fetch is tried again an hour later"
    assert len(http_mock.requests) == asked + 2, "the series before it, the 429, and nothing after"
    assert now + at_least <= odds.not_before() <= now + at_least + 120
    assert _raw_files() == raws and len(read.prediction_odds()) == 6
    assert bool(_issues()) == (at_least > 86_400), "a wait that stops the reads for days is raised"
    assert _run(wait=False)["result"] == "skipped" and len(http_mock.requests) == asked + 2


def test_retry_after_may_be_a_date():
    import httpx
    r = httpx.Response(429, headers={"Retry-After": "Wed, 10 Mar 2027 20:00:00 GMT"})
    assert odds.retry_after(r, NOW.timestamp()) == datetime(2027, 3, 10, 20, tzinfo=timezone.utc).timestamp()


def test_a_gate_that_does_not_read_stops_the_run_before_a_request(http_mock):
    _serve(http_mock, three())
    odds._hold(0.0)
    odds._gate().write_text("not a time", encoding="utf-8")
    assert _run(wait=False)["result"] == "failed" and http_mock.requests == []


def test_a_bad_answer_keeps_what_is_served_and_writes_no_raw_file(http_mock):
    _serve(http_mock, three())
    _run()
    raws = _raw_files()
    for body, status, result in (("<html>busy</html>", 200, "failed"), ({"events": {}}, 200, "failed"),
                                 ([], 200, "failed"), ("", 302, "failed"), ({"events": [], "cursor": ""}, 200, "skipped")):
        http_mock.routes.clear()
        http_mock.add("external-api.kalshi.com", body, status=status, headers={"Location": "https://other.example/"})
        assert _run()["result"] == result, (body, status)
    assert _raw_files() == raws and len(read.prediction_odds()) == 6
    assert not http_mock.calls("other.example"), "a redirect is not followed"


# ── What a row may look like ────────────────────────────────────────────────────────────────────────────────────

def test_a_number_that_is_missing_or_wrong_is_null_and_a_row_without_a_ticker_is_left_out(http_mock):
    series = three()
    series["KXCPIYOY"] = [event("KXCPIYOY", contract("KXCPIYOY-1", bid=None, ask=""),
                                contract("KXCPIYOY-2", bid="1.4100", ask="x"),
                                contract("KXCPIYOY-3", bid="0.0000", ask="1.0000", close_time=None),
                                contract(None), "text",
                                contract("KXCPIYOY-1", bid="0.0900", ask=None)), {"title": "no markets"}, "text"]
    _serve(http_mock, series)
    assert _run()["rows"] == 7
    got = {r["market_ticker"]: r for r in read.prediction_odds()}
    assert (got["KXCPIYOY-1"]["yes_bid"], got["KXCPIYOY-1"]["yes_ask"]) == (0.09, None), "the last of two stays"
    assert (got["KXCPIYOY-2"]["yes_bid"], got["KXCPIYOY-2"]["yes_ask"]) == (None, None)
    third = got["KXCPIYOY-3"]
    assert (third["yes_bid"], third["yes_ask"], third["closes_at"]) == (0.0, 1.0, None)
    assert {"unkeyed", "bad_number", "duplicate"} == {i["kind"] for i in _issues()}


def test_a_series_with_no_open_event_is_named_by_count_and_the_others_are_served(http_mock):
    _serve(http_mock, {**three(), "KXCPICOREYOY": []})
    assert _run()["rows"] == 4
    assert [i["detail"] for i in _issues()] == ["1 of 3 series came back with no open event"]


# ── A day is its newest fetch, and the days before stay ─────────────────────────────────────────────────────────

def test_a_closed_contract_leaves_the_newest_day_and_stays_under_the_day_that_had_it(http_mock, monkeypatch):
    _serve(http_mock, three())
    monkeypatch.setattr(calendar, "_now", lambda: NOW - timedelta(days=1))
    assert _run()["result"] == "changed"
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    _run()
    fewer = {**three(), "KXCPIYOY": [event("KXCPIYOY", contract("KXCPIYOY-99XYZ-A"))]}
    _serve(http_mock, fewer)
    second = _run()
    assert second["result"] == "changed" and second["rows"] == 11, "the shrink guard lets the day have fewer rows"
    assert state.of("market")["mode"] == "live", "the build ran on the live copy, so _where really ran"
    assert len(read.prediction_odds()) == 5 and len(read.prediction_odds(BEFORE)) == 6
    with pytest.raises(ValueError):
        odds._where("2027-03-10' OR 1=1 --")


def test_a_day_typed_again_keeps_its_evening_fetch():
    # #3512: a day's folder is New York's and a file's name the UTC time, so the evening's 003000 sorts before the morning's 140000.
    raws = []
    for name, at, bid in (("140000", datetime(2027, 3, 10, 14, 0, tzinfo=timezone.utc), "0.1100"),
                          ("003000", datetime(2027, 3, 11, 0, 30, tzinfo=timezone.utc), "0.2200")):
        series = {s: [event(s, contract(f"{s}-99XYZ-A", bid=bid))] for s in odds.SERIES}
        raws.append(base.write_raw_json(odds.raw_dir() / DAY.isoformat() / f"{name}.json.gz", {
            "snapshot_date": DAY.isoformat(), "fetched_at": at.timestamp(), "run_id": name, "series": series}))
    path = odds.KalshiMacroOdds().to_parquet_all(base.RunContext(run_id="again", dataset=odds.NAME), raws)[-1]
    with duckdb.connect() as con:
        assert con.execute("SELECT DISTINCT yes_bid FROM read_parquet(?)", [str(path)]).fetchall() == [(0.22,)]


def test_a_past_day_is_never_written_over_with_todays_odds(http_mock):
    _serve(http_mock, three())
    assert _run(BEFORE)["result"] == "failed" and http_mock.requests == []


# ── Kalshi's rows stay where they are ───────────────────────────────────────────────────────────────────────────

def test_no_log_line_issue_or_check_holds_a_price_a_label_or_a_contract(http_mock, caplog):
    caplog.set_level(logging.DEBUG)
    series = three()
    series["KXCPIYOY"] = [event("KXCPIYOY", contract("KXCPIYOY-SECRET", bid="0.123456", volume_fp="987654.00"),
                                contract("KXCPIYOY-SECRET", bid="0.123456", yes_sub_title="Private label",
                                         floor_strike="odd-strike"))]
    _serve(http_mock, series)
    row = _run()
    http_mock.routes.insert(0, ("KXCPIYOY", '{"events": KXCPIYOY-SECRET 0.123456', 200, {}))
    failed = _run()
    assert failed["result"] == "failed"
    said = " ".join([caplog.text, str(row), str(failed), str(_issues()), str(ops.recent_checks(odds.NAME, 10))])
    for private in ("SECRET", "0.123456", "987654", "Private label", "odd-strike", "Invented"):
        assert private not in said, private


def test_no_code_outside_the_store_and_the_board_names_the_odds():
    """A mail, prompt or job that starts to read the table shows here: its names stand in no other file."""
    name = re.compile(r"\bprediction_odds\b|\bprediction_market\b|\bkalshi_macro_odds\b")
    found = {p.relative_to(REPO).as_posix() for p in REPO.rglob("*.py")
             if not {"tests", "node_modules", ".venv"} & set(p.relative_to(REPO).parts)
             and p.relative_to(REPO).parts[0] not in {"rcdata", "module_oipd"} and name.search(p.read_text(encoding="utf-8"))}
    assert found <= {"module_settings/newdata.py"}, "that one only says why the rows are not shown"


def test_the_data_api_refuses_the_rows_and_its_summary_has_none(http_mock):
    from revenuechaser.app import dashboard
    _serve(http_mock, three())
    _run()
    client = dashboard.app.test_client()
    refused = client.get("/needs/market.prediction_odds")
    assert refused.status_code == 403 and "KX" not in refused.get_data(as_text=True)
    summary = client.get("/needs/market.prediction_odds?summary=1&sample=50")
    assert summary.get_json()["row_count"] == 6 and summary.get_json()["sample_rows"] == []


def test_the_settings_example_block_shows_its_columns_and_no_row():
    con = duckdb.connect()
    con.execute("CREATE TABLE prediction_market AS SELECT DATE '2027-03-10' AS snapshot_date, 0.41 AS yes_bid")
    con.execute("CREATE TABLE ipo_event AS SELECT DATE '2027-03-10' AS snapshot_date")
    sample = newdata._read_sample(con, "prediction_market", "snapshot_date")
    assert [c["name"] for c in sample["columns"]] == ["snapshot_date", "yes_bid"] and sample["rows"] == []
    assert len(newdata._read_sample(con, "ipo_event", "snapshot_date")["rows"]) == 1
    assert newdata.SAMPLE_NOTES["prediction_market"]


# ── Registered ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_dataset_is_an_hourly_market_source_that_starts_by_hand():
    ds = DATASETS[odds.NAME]
    assert ds is odds.DATASET and (ds.kind, ds.cadence, ds.starts_by_hand, ds.providers, ds.tables) == \
        ("market", "hourly", True, ("kalshi",), ("prediction_market",))
    assert ds.default_as_of() == DAY
    assert serving_versions.SERVING_SCHEMA_VERSION["market"] >= 10
    assert odds.TABLE in serving_versions.SHRINKS_BY_CHOICE
    assert odds.TABLE not in serving_versions.EMPTIES_BY_CHOICE, "every day is kept, so an empty table is a fault"
    assert scaffold.SCHEMA_OF_KIND["market"][odds.TABLE] == list(odds.SCHEMA)
    assert "status" not in {c for c, _ in odds.SCHEMA}, "rcdata.read stamps a status of its own on every row"


def test_the_need_catalog_and_the_screen_know_the_table():
    need = catalog.NEEDS["market.prediction_odds"]
    assert (need.table, need.day_column, need.max_lag, need.max_lag_unit) == \
        (odds.TABLE, "snapshot_date", 1, catalog.DAYS)
    assert need.reader is read.prediction_odds and need.providers == ("kalshi",) and need.board_only
    assert read.DATASET_OF_TABLE[odds.TABLE] == odds.NAME and read.KIND_OF_TABLE[odds.TABLE] == "market"
    assert isinstance(screen.DATASETS[odds.NAME], screen.DatasetCard) and "kalshi" in screen.PROVIDERS
