"""#1855: Finnhub's IPO calendar through the builder, served as ``market.ipo_calendar`` (market 8).

Acceptance rows A1-A8 of the #1855 plan. Mocked at the HTTP boundary. Every company, symbol and number in this file
is invented (Finnhub's terms: nothing read from Finnhub goes into this public repository).
"""
from __future__ import annotations

import ast
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import needs, ops, read, scaffold, serving, serving_versions
from revenuechaser.rcdata.build import DATASETS, base, finnhub, state
from revenuechaser.rcdata.build import finnhub_ipo_calendar as ipo
from revenuechaser.rcdata.needs import catalog, screen

pytestmark = pytest.mark.usefixtures("kinds_full")

# Inside the NYSE holiday table (it ends at 2028): ``needs.ask`` counts the lag against a session.
NOW = datetime(2027, 3, 10, 17, 0, tzinfo=timezone.utc)        # Wednesday, noon in New York
DAY = date(2027, 3, 10)
BEFORE = DAY - timedelta(days=1)
TEST_KEY = "test-finnhub-ipo-0000000000"


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """An invented key, a fixed day, and a pace folder of this test's own on a clock that never really waits."""
    monkeypatch.setenv("FINNHUB_API_KEY", TEST_KEY)
    monkeypatch.setattr(calendar, "_now", lambda: NOW)
    folder = tmp_path / "pace"
    folder.mkdir()
    now = [1_900_000_000.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    pace = finnhub.FilePacer(folder, 1.1, clock=lambda: now[0], sleep=sleep)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pace)


def item(name="Example Robotics Corp", symbol="EXRB", day="2027-03-20", price="10.00-12.00", shares=5000000,
         value=60000000, **more) -> dict:
    return {"date": day, "exchange": "NASDAQ Global", "name": name, "numberOfShares": shares, "price": price,
            "status": "expected", "symbol": symbol, "totalSharesValue": value, **more}


def three() -> list[dict]:
    return [item(), item("Sample Biolabs Inc", "SMPB", "2027-03-25", "15", 2000000, 30000000),
            item("Placeholder Energy Ltd", "PLHE", "2027-04-02", None, 1000000, None)]


def _answer(http_mock, body, status: int = 200) -> None:
    http_mock.routes.clear()
    http_mock.add("/calendar/ipo", body, status=status)


def _calendar(http_mock, items: list) -> None:
    _answer(http_mock, {"ipoCalendar": items})


def _run(as_of: date | None = None) -> dict:
    return base.run_request({"dataset": ipo.NAME, "params": {} if as_of is None else {"as_of": as_of.isoformat()}})


def _by_name(rows: list[dict]) -> dict[str, dict]:
    return {r["name"]: r for r in rows}


def _raw_files() -> list[Path]:
    return sorted((base.raw_root() / "finnhub" / "ipo_calendar").rglob("*.json.gz"))


def _issue_kinds() -> set[str]:
    return {i["kind"] for i in ops.open_issues(ipo.NAME, limit=50)[1]}


def _tree() -> ast.AST:
    return ast.parse(Path(ipo.__file__).read_text(encoding="utf-8"))


# ── A1: one answer is served, and the need returns it ────────────────────────────────────────────────────────────

def test_one_answer_is_served_and_the_need_returns_it(http_mock):
    _calendar(http_mock, three())
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 3, row
    got = _by_name(read.ipo_calendar())
    assert set(got) == {"Example Robotics Corp", "Sample Biolabs Inc", "Placeholder Energy Ltd"}
    first = got["Example Robotics Corp"]
    assert (first["snapshot_date"], first["ipo_date"], first["calendar_symbol"]) == (DAY, date(2027, 3, 20), "EXRB")
    assert (first["exchange"], first["ipo_status"], first["source"]) == ("NASDAQ Global", "expected", "finnhub")
    assert (first["shares"], first["total_value"], first["source_as_of"]) == (5000000.0, 60000000.0, DAY)
    answer = needs.ask("market.ipo_calendar")
    assert set(_by_name(answer.rows)) == set(got) and answer.state == "fresh", answer.state


def test_no_market_file_reads_as_no_rows():
    assert read.ipo_calendar() == [] and read.ipo_events() == []


# ── A2: one request, the window in the query, the key only in the header ─────────────────────────────────────────

def test_a_run_sends_one_request_with_the_window_and_the_key_only_in_the_header(http_mock):
    assert (ipo.PAST_DAYS, ipo.AHEAD_DAYS) == (120, 120)
    _calendar(http_mock, three())
    _run()
    assert len(http_mock.requests) == 1, "one call brings the whole window"
    request = http_mock.requests[0]
    assert request.url.path.endswith("/calendar/ipo")
    assert dict(request.url.params) == {"from": (DAY - timedelta(days=120)).isoformat(),
                                        "to": (DAY + timedelta(days=120)).isoformat()}
    assert request.headers["X-Finnhub-Token"] == TEST_KEY
    assert TEST_KEY not in str(request.url)


def test_an_answer_at_the_sources_row_limit_is_served_and_named_as_cut(http_mock):
    """The source answers at most ``ROW_CAP`` rows and drops the oldest: a full answer is kept and said to be cut."""
    assert ipo.ROW_CAP == 200
    _calendar(http_mock, [item(f"Numbered Listing {n} Co", f"N{n}") for n in range(ipo.ROW_CAP)])
    row = _run()
    assert row["result"] == "changed" and row["rows"] == ipo.ROW_CAP, row
    assert "truncated" in _issue_kinds()


def test_an_answer_under_the_row_limit_is_not_named_as_cut(http_mock):
    _calendar(http_mock, three())
    _run()
    assert "truncated" not in _issue_kinds()


def test_the_dataset_module_makes_no_http_call_of_its_own():
    """Every call goes through ``finnhub.get``: the pacer, the stops and the key header live there."""
    tree = _tree()
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    used |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    used |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert "http_get" not in used and "httpx" not in used


# ── A3: a bad answer keeps the served day and writes no raw file ─────────────────────────────────────────────────

def test_an_empty_or_misshapen_answer_keeps_what_is_served_and_writes_no_raw_file(http_mock):
    _calendar(http_mock, three())
    assert _run()["result"] == "changed"
    served, raws = set(_by_name(read.ipo_calendar())), _raw_files()
    assert len(served) == 3 and len(raws) == 1

    _calendar(http_mock, [])
    assert _run()["result"] == "skipped"
    assert "source_empty" in _issue_kinds()
    _answer(http_mock, [item()])                              # a list where the object should be
    assert _run()["result"] == "failed"
    _answer(http_mock, {"ipoCalendar": {"0": item()}})        # the field is there and is not a list
    assert _run()["result"] == "failed"
    _answer(http_mock, "<html>busy</html>")
    assert _run()["result"] == "failed"

    assert set(_by_name(read.ipo_calendar())) == served
    assert _raw_files() == raws, "an answer that is refused is not kept"

    _calendar(http_mock, [item(None), item("No Day Holdings", "NODY", None)])     # a list with no usable listing
    assert _run()["result"] == "failed"
    assert set(_by_name(read.ipo_calendar())) == served


# ── A4: a row the source dropped leaves the newest day and stays in the history ──────────────────────────────────

def test_a_dropped_row_leaves_the_newest_day_and_stays_under_the_day_that_had_it(http_mock):
    _calendar(http_mock, three())
    assert _run(BEFORE)["result"] == "changed"
    _calendar(http_mock, three()[:2])
    second = _run(DAY)
    assert second["result"] == "changed" and second["rows"] == 5, second
    assert state.of("market")["mode"] == "live", "the second build ran on the live copy, so _where really ran"

    newest = read.ipo_calendar()
    assert {r["snapshot_date"] for r in newest} == {DAY}
    assert set(_by_name(newest)) == {"Example Robotics Corp", "Sample Biolabs Inc"}
    assert set(_by_name(read.ipo_calendar(BEFORE))) == {"Example Robotics Corp", "Sample Biolabs Inc",
                                                        "Placeholder Energy Ltd"}
    history = {(r["snapshot_date"], r["name"]) for r in read.ipo_events()}
    assert (BEFORE, "Placeholder Energy Ltd") in history and (DAY, "Placeholder Energy Ltd") not in history
    assert len(history) == 5


def test_a_second_run_of_the_same_day_with_fewer_rows_replaces_the_day(http_mock):
    """A day is its newest fetch: the table shrinks by the source's choice and the guard lets it."""
    _calendar(http_mock, three())
    _run()
    _calendar(http_mock, three()[:1])
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 1, row
    assert set(_by_name(read.ipo_calendar())) == {"Example Robotics Corp"}


def test_where_reads_one_folder_and_one_day_and_refuses_anything_else():
    assert ipo._where("finnhub/2027-03-10") == "source IN ('finnhub') AND snapshot_date = DATE '2027-03-10'"
    for bad in ("other/2027-03-10", "finnhub/2027-03-10' OR 1=1 --", "finnhub/not-a-day"):
        with pytest.raises(ValueError):
            ipo._where(bad)


# ── A5: what a row may look like ─────────────────────────────────────────────────────────────────────────────────

def test_a_row_without_a_date_or_a_name_is_left_out_and_a_repeated_key_keeps_the_last(http_mock):
    _calendar(http_mock, [
        item(),
        item("No Day Holdings", "NODY", None),
        item("Bad Day Holdings", "BDDY", "next spring"),
        item(None, "NONM"),
        item("   ", "BLNK"),
        "not an object",
        item("Twice Listed Co", "TWCE", "2027-03-27", "20"),
        item("Twice Listed Co", "TWCE", "2027-03-27", "22"),
    ])
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 2, row
    got = _by_name(read.ipo_calendar())
    assert set(got) == {"Example Robotics Corp", "Twice Listed Co"}
    assert got["Twice Listed Co"]["price_text"] == "22", "the last of two rows with one key stays"
    assert {"no_date_or_name", "duplicate"} <= _issue_kinds()


def test_a_missing_symbol_is_empty_text_and_a_number_that_does_not_parse_is_null(http_mock):
    no_symbol = item("Keyless Listing Co", None)
    absent = item("Absent Symbol Co", "X")
    del absent["symbol"]
    _calendar(http_mock, [no_symbol, absent,
                          item("Odd Numbers Co", "ODDN", shares="about five million", value={"usd": 1}),
                          item("Huge Number Co", "HUGE", shares=10 ** 400),
                          item("Timestamped Co", "TSMP", "2027-03-21 00:00:00")])
    row = _run()
    assert row["result"] == "changed" and row["rows"] == 5, row
    got = _by_name(read.ipo_calendar())
    assert got["Huge Number Co"]["shares"] is None
    assert got["Keyless Listing Co"]["calendar_symbol"] == "" and got["Absent Symbol Co"]["calendar_symbol"] == ""
    assert got["Odd Numbers Co"]["shares"] is None and got["Odd Numbers Co"]["total_value"] is None
    assert got["Timestamped Co"]["ipo_date"] == date(2027, 3, 21)
    assert "bad_number" in _issue_kinds()


def test_the_price_text_is_kept_and_read_as_a_range_only_when_it_is_one(http_mock):
    _calendar(http_mock, [item("Range Co", "RNGE", price="10.00-12.00"),
                          item("Spaced Range Co", "SPRG", price=" 8.5 - 9 "),
                          item("One Price Co", "ONEP", price="15"),
                          item("Number Price Co", "NUMP", price=12.5),
                          item("Words Price Co", "WRDP", price="to be announced"),
                          item("Three Part Co", "THRP", price="10-12-14"),
                          item("No Price Co", "NOPR", price=None)])
    assert _run()["result"] == "changed"
    got = {name: (r["price_text"], r["price_low"], r["price_high"])
           for name, r in _by_name(read.ipo_calendar()).items()}
    assert got["Range Co"] == ("10.00-12.00", 10.0, 12.0)
    assert got["Spaced Range Co"][1:] == (8.5, 9.0)
    assert got["One Price Co"] == ("15", 15.0, 15.0)
    assert got["Number Price Co"] == ("12.5", 12.5, 12.5)
    assert got["Words Price Co"] == ("to be announced", None, None)
    assert got["Three Part Co"] == ("10-12-14", None, None)
    assert got["No Price Co"] == (None, None, None)


def test_the_table_has_the_plans_columns_and_none_a_reader_would_hide():
    assert ipo.SCHEMA == [("snapshot_date", "DATE"), ("ipo_date", "DATE"), ("name", "TEXT"),
                          ("calendar_symbol", "TEXT"), ("exchange", "TEXT"), ("ipo_status", "TEXT"),
                          ("price_text", "TEXT"), ("price_low", "DOUBLE"), ("price_high", "DOUBLE"),
                          ("shares", "DOUBLE"), ("total_value", "DOUBLE"), ("source", "TEXT"),
                          ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
    assert tuple(ipo.KEY) == ("snapshot_date", "ipo_date", "name", "calendar_symbol", "source")
    # ``rcdata.read`` stamps a ``status`` of its own on every row; ``ticker`` and ``symbol`` would promise an
    # identity the calendar does not give (the symbol is the source's text, not a spine ticker).
    assert not {"status", "ticker", "symbol"} & {c for c, _ in ipo.SCHEMA}
    assert scaffold.SCHEMA_OF_KIND["market"][ipo.TABLE] == list(ipo.SCHEMA)


# ── A6: a provider stop ends the run as skipped ──────────────────────────────────────────────────────────────────

def test_a_429_skips_the_run_and_the_served_day_stays(http_mock):
    _calendar(http_mock, three())
    assert _run()["result"] == "changed"
    raws = _raw_files()
    _answer(http_mock, {"error": "limit"}, status=429)
    assert _run()["result"] == "skipped"
    assert len(read.ipo_calendar()) == 3 and _raw_files() == raws


def test_the_dataset_module_never_catches_a_provider_stop():
    for handler in (n for n in ast.walk(_tree()) if isinstance(n, ast.ExceptHandler)):
        assert handler.type is not None, "a bare except would swallow a provider stop"
        caught = {n.id for n in ast.walk(handler.type) if isinstance(n, ast.Name)}
        caught |= {n.attr for n in ast.walk(handler.type) if isinstance(n, ast.Attribute)}
        assert not {"BaseException", "ProviderStop"} & caught


# ── A7: the serving version and the shrink rule ──────────────────────────────────────────────────────────────────

def test_market_is_version_8_and_the_table_may_shrink_by_the_sources_choice():
    assert serving_versions.SERVING_SCHEMA_VERSION["market"] == 8
    assert ipo.TABLE == "ipo_event" and ipo.TABLE in serving.SHRINKS_BY_CHOICE


# ── A8: registered, started by hand, shown on the screen ─────────────────────────────────────────────────────────

def test_the_dataset_is_a_daily_market_source_that_starts_by_hand():
    ds = DATASETS[ipo.NAME]
    assert ds is ipo.DATASET and ipo.NAME == "finnhub/ipo_calendar"
    assert (ds.kind, ds.cadence, ds.starts_by_hand, ds.providers, ds.tables) == \
        ("market", "daily", True, ("finnhub",), (ipo.TABLE,))
    assert ds.default_as_of() == DAY, "a method: read when the run starts, not when the module loads"
    assert read.DATASET_OF_TABLE[ipo.TABLE] == ipo.NAME and read.KIND_OF_TABLE[ipo.TABLE] == "market"


def test_the_need_catalog_and_the_screen_know_the_table():
    need = catalog.NEEDS["market.ipo_calendar"]
    assert (need.table, need.day_column, need.max_lag, need.max_lag_unit) == \
        (ipo.TABLE, "snapshot_date", 2, catalog.DAYS)
    assert need.reader is read.ipo_calendar and need.providers == ("finnhub",)
    assert isinstance(screen.DATASETS[ipo.NAME], screen.DatasetCard)
    assert screen.WRITTEN_COLUMN[ipo.TABLE] == "snapshot_date"
    assert ipo.NAME in screen.NO_TIER_DATASET_WORDS and "finnhub" in screen.PROVIDERS
