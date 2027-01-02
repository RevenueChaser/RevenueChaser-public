"""``finra/short_volume`` (#3448): one file a session, refused unless its last line counts its rows, a day with no file
asked again while recent and marked absent later, every session kept in Parquet and the newest ones served. The file's
shape is the one FINRA answered on 31 Dec 2026; the values are chosen for the tests."""
from __future__ import annotations

from datetime import date

import pytest

from revenuechaser.rcdata import needs, ops, read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import short_volume as sv

from . import ownership_fixture as ox

DENIED = (b'<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>AccessDenied</Code><Message>Access Denied</Message></Error>')
HEADER = "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market"


def _file(day: str, rows: list[str], count: int | None = None) -> bytes:
    lines = [HEADER, *(f"{day}|{r}" for r in rows), str(len(rows) if count is None else count)]
    return ("\r\n".join(lines) + "\r\n").encode()


ROWS = ["BRK/B|371913.773112|6004|947663.290990|B,Q,N", "GME|100|0|400|Q", "ZZZZ|2|0|7.963073|Q"]


@pytest.fixture
def cdn(monkeypatch, http_mock):
    """FINRA's file host: ``cdn[<YYYYMMDD>]`` is a day's file; any other day answers the bucket's 403."""
    monkeypatch.setenv("RC_FINRA_CDN_BASE", "https://cdn.finra.test")
    files: dict[str, bytes] = {}

    def answer(request):
        day = str(request.url).rsplit("CNMSshvol", 1)[1][:8]
        return (200, files[day], {}) if day in files else (403, DENIED, {"content-type": "application/xml"})
    http_mock.add("cdn.finra.test/equity/regsho/daily/CNMSshvol", answer)
    ox.make_spine()
    return files


def _run(day: str, **params) -> dict:
    return base.run_request({"dataset": sv.NAME, "params": {"as_of": day, **params}}, sleep=lambda s: None)


def _backfill(first: str, last: str) -> dict:
    return _run(last, mode="backfill", **{"from": first, "to": last})


def _asked(http_mock) -> list[str]:
    return [str(r.url).rsplit("CNMSshvol", 1)[1][:8] for r in http_mock.calls("cdn.finra.test")]


def _served(sql: str) -> list[tuple]:
    with serving.open_read("ownership") as con:
        return con.execute(sql).fetchall()


def test_a_day_is_typed_with_its_decimals_and_named_by_the_spine(cdn):
    cdn["20261028"] = _file("20261028", ROWS)
    row = _run("2026-10-28")
    assert row["result"] == "changed" and row["rows"] == 3 and row["calls"] == 1, row["note"]
    assert _served("SELECT session_date, symbol, ticker, source_symbol, short_volume, short_exempt_volume, total_volume, "
                   "market FROM finra_short_volume ORDER BY symbol") == [
        (date(2026, 10, 28), "BRK-B", "BRK-B", "BRK/B", 371913.773112, 6004.0, 947663.290990, "B,Q,N"),
        (date(2026, 10, 28), "GME", "GME", "GME", 100.0, 0.0, 400.0, "Q"),
        (date(2026, 10, 28), "ZZZZ", None, "ZZZZ", 2.0, 0.0, 7.963073, "Q")]
    got = read.short_volume(["gme"])
    assert [(r["ticker"], r["short_volume"], r["total_volume"], r["source"]) for r in got] == [("GME", 100.0, 400.0, sv.NAME)]
    assert read.short_volume(["GME"], end=date(2026, 10, 27)) == [] and read.short_volume([]) == []
    assert needs.catalog.NEEDS["ownership.short_volume"].dataset == sv.NAME


@pytest.mark.parametrize("body, why", [
    (_file("20261028", ROWS, count=4), "the last line says"),                  # a cut download
    (b"\r\n".join(_file("20261028", ROWS).splitlines()[:-1]), "the last line says"),
    (_file("20261027", ROWS), "another day"),
    (_file("20261028", ["GME|x|0|400|Q"]), "not a number"),
    (_file("20261028", ["GME|nan|0|400|Q"]), "cannot be one"),
    (_file("20261028", []), "no rows"),
    (b"<html>Service unavailable</html>", "not the file")])
def test_an_answer_that_is_not_the_days_whole_file_is_refused_and_not_kept(cdn, body, why):
    cdn["20261028"] = body
    row = _run("2026-10-28")
    assert row["result"] == "failed" and why in row["note"], row["note"]
    assert not sv.raw_path(date(2026, 10, 28)).exists()


@pytest.mark.parametrize("raw, ours", [
    ("TPC", "TPC"), ("TpC", "T-PC"), ("BFp", "BF-P"), ("BF/A", "BF-A"), ("BESS/WS", "BESS-WT"), ("NE/WS/A", "NE-WTA"),
    ("BCSS/U", "BCSS-UN"), ("CELGr", "CELG-RI"), ("XYZw", "XYZ-WI"), ("ABpD/CL", "AB-PD-CL")])
def test_a_symbol_is_read_in_the_spines_form(raw, ours):
    assert sv.symbol_of(raw) == ours


@pytest.mark.parametrize("order", [1, -1], ids=["the common first", "the preferred first"])
def test_a_preferred_never_takes_the_volume_of_the_common_that_spells_the_same(order):
    rows = ["TPC|100|0|200|Q", "TpC|7|0|9|N"][::order]                     # Tutor Perini, and AT&T's series C
    got, repeated = sv.parse(date(2026, 10, 28), _file("20261028", rows))
    assert {r["symbol"]: r["total_volume"] for r in got} == {"TPC": 200.0, "T-PC": 9.0} and repeated == []


def test_a_preferred_the_spine_does_not_hold_gets_no_ticker_of_a_common_with_the_same_letters(cdn):
    serving.live_path("spine").unlink()
    ox.make_spine(tickers=("TPC", "GME"))                                    # Tutor Perini; AT&T's series C is not there
    cdn["20261028"] = _file("20261028", ["TPC|100|0|200|Q", "TpC|7|0|9|N"])
    _run("2026-10-28")
    assert _served("SELECT source_symbol, symbol, ticker FROM finra_short_volume ORDER BY source_symbol") == [
        ("TPC", "TPC", "TPC"), ("TpC", "T-PC", None)]
    assert [r["total_volume"] for r in read.short_volume(["TPC"])] == [200.0]


def test_a_host_that_hands_out_something_else_for_every_day_ends_the_run(cdn, http_mock):
    http_mock.routes.insert(0, ("cdn.finra.test", b"<html>busy</html>", 200, {}))
    row = _backfill("2026-09-01", "2026-10-30")
    assert row["result"] == "failed" and len(_asked(http_mock)) == sv.BAD_RUN


def test_two_rows_that_read_the_same_are_both_left_out_and_named(cdn):
    cdn["20261028"] = _file("20261028", ["ABC/D|1|0|2|Q", "ABC-D|3|0|4|Q", "GME|100|0|400|Q"])
    _run("2026-10-28")
    assert _served("SELECT symbol FROM finra_short_volume") == [("GME",)]
    assert [(i["kind"], i["key"]) for i in ops.open_issues(sv.NAME, limit=9)[1]] == [("symbol_repeated", "2026-10-28")]


def test_a_bad_file_stops_no_other_day_and_is_asked_again(cdn, http_mock):
    for day in ("20261026", "20261028"):
        cdn[day] = _file(day, ROWS)
    cdn["20261027"] = _file("20261027", ROWS, count=9)
    row = _backfill("2026-10-26", "2026-10-28")
    assert row["result"] == "changed" and "1 between them neither held nor absent, first 2026-10-27" in row["note"], row["note"]
    assert [i["key"] for i in ops.open_issues(sv.NAME, limit=9)[1]] == ["2026-10-27"]
    cdn["20261027"] = _file("20261027", ROWS)
    http_mock.requests.clear()
    _backfill("2026-10-26", "2026-10-28")
    assert _asked(http_mock) == ["20261027"] and ops.open_issues(sv.NAME, limit=9)[1] == []


def test_a_host_that_answers_access_denied_for_everything_marks_no_day_absent(cdn, http_mock):
    row = _backfill("2026-09-01", "2026-10-30")
    assert row["result"] == "failed" and "none is marked absent" in row["note"], row["note"]
    assert not list(sv.raw_dir().glob("*.none")) and len(_asked(http_mock)) == base.MISSING_RUN


def test_a_day_without_a_file_is_asked_again_while_recent_and_marked_absent_later(cdn, http_mock):
    cdn["20261026"] = _file("20261026", ROWS)
    cdn["20261028"] = _file("20261028", ROWS)
    row = _backfill("2026-10-26", "2026-10-30")
    assert row["result"] == "changed" and "FINRA has no file for 2026-10-27" in row["note"], row["note"]
    assert sv.none_path(date(2026, 10, 27)).exists() and not sv.none_path(date(2026, 10, 30)).exists()
    http_mock.requests.clear()
    cdn["20261030"] = _file("20261030", ROWS)
    _backfill("2026-10-26", "2026-10-30")
    assert _asked(http_mock) == ["20261029", "20261030"]
    assert [d for d, in _served("SELECT DISTINCT session_date FROM finra_short_volume ORDER BY 1")] == [
        date(2026, 10, 26), date(2026, 10, 28), date(2026, 10, 30)]


def test_a_refusal_ends_the_run_and_marks_no_day_absent(cdn, http_mock):
    http_mock.routes.insert(0, ("cdn.finra.test", b"<html>blocked</html>", 403, {"content-type": "text/html"}))
    row = _backfill("2026-10-20", "2026-10-30")
    assert row["result"] == "failed" and len(_asked(http_mock)) == 1
    assert not sv.none_path(date(2026, 10, 20)).exists()


def test_a_daily_run_asks_the_sessions_missing_since_the_last_one_and_none_before_the_first(cdn, http_mock):
    for day in ("20261027", "20261028", "20261029", "20261030"):
        cdn[day] = _file(day, ROWS)
    _run("2026-10-27")
    assert _asked(http_mock) == ["20261027"]                    # the first run: its own day
    http_mock.requests.clear()
    _run("2026-10-30")
    assert _asked(http_mock) == ["20261028", "20261029", "20261030"]


def test_a_backfill_starts_no_earlier_than_the_first_file(cdn, http_mock):
    cdn["20180801"] = _file("20180801", ROWS)
    _backfill("2018-07-01", "2018-08-01")
    assert _asked(http_mock) == ["20180801"]


def test_parquet_keeps_every_session_and_the_table_the_newest_ones(cdn, monkeypatch):
    monkeypatch.setattr(sv, "SERVED_SESSIONS", 2)
    days = ("20261026", "20261027", "20261028", "20261029")
    for day in days:
        cdn[day] = _file(day, ROWS)
    _backfill("2026-10-26", "2026-10-28")
    held = "SELECT DISTINCT session_date FROM finra_short_volume ORDER BY 1"
    assert _served(held) == [(date(2026, 10, 27),), (date(2026, 10, 28),)]
    row = _run("2026-10-29")
    assert row["result"] == "changed" and "built on the live file" in row["note"], row["note"]
    assert _served(held) == [(date(2026, 10, 28),), (date(2026, 10, 29),)]
    on_copy = _served("SELECT * FROM finra_short_volume ORDER BY ALL")
    monkeypatch.setenv("RC_BUILD_WHOLE", "1")
    whole = _run("2026-10-29")
    assert "built whole" in whole["note"], whole["note"]
    assert _served("SELECT * FROM finra_short_volume ORDER BY ALL") == on_copy
    assert len(list(sv.parquet_dir().glob("date=*"))) == 4


def test_a_raw_day_left_untyped_is_typed_without_asking_again(cdn, http_mock):
    cdn["20261028"] = _file("20261028", ROWS)
    _run("2026-10-28")
    part = sv.parquet_dir() / "date=2026-10-28" / "part-0.parquet"
    part.unlink()
    http_mock.requests.clear()
    _run("2026-10-28")
    assert part.exists() and _asked(http_mock) == []
