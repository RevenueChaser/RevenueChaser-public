"""The stored LEAPS year (#2016), read as the evening's own rows. Every answer below is invented (F38)."""
from __future__ import annotations

import gzip
from datetime import date, datetime

import duckdb
import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.build.options import thetadata_far_contracts as fc
from revenuechaser.rcdata.build.options import thetadata_leaps_history as lh
from revenuechaser.rcdata.build.ownership import common

D, NXT = date(2026, 12, 3), date(2026, 12, 4)      # the last two sessions of the stored year
HOLIDAY = date(2026, 9, 7)                         # Labor Day: the stored year has end-of-day rows for it
FAR, NEAR = "2027-12-17", "2027-01-15"
OI = [("AAA", FAR, 50.0, "CALL", 100), ("AAA", FAR, 50.0, "PUT", 40), ("AAA", FAR, 55.0, "CALL", 7),
      ("AAA", NEAR, 50.0, "CALL", 9), ("ZQBB", FAR, 10.0, "PUT", 20)]
OI_NEXT = [("AAA", FAR, 50.0, "CALL", 130), ("ZQBB", FAR, 10.0, "PUT", 15)]
EOD = [("AAA", FAR, 50.0, "CALL", 4.1, 60), ("AAA", FAR, 50.0, "PUT", 3.0, 0), ("AAA", FAR, 55.0, "CALL", 2.5, 8),
       ("AAA", NEAR, 50.0, "CALL", 1.0, 7), ("ZQBB", FAR, 10.0, "PUT", 0.9, 10), ("CCC", FAR, 20.0, "CALL", 1.2, 3)]
COLUMNS = {"oi": "symbol, expiration, strike, \"right\", open_interest",
           "eod": "symbol, expiration, strike, \"right\", close, volume"}


@pytest.fixture(autouse=True)
def env(market_roots, monkeypatch):
    ssd, _ = market_roots
    ssd.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(common, "spine_tickers", lambda: {"AAA", "CCC", "ZQB-B"})


def _store(day: date, oi: list, eod: list) -> None:
    for stem, rows in (("oi", oi), ("eod", eod)):
        path = lh.answer_path(day, stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        values = ", ".join(str(r) for r in rows)
        # the keys in the stored files' own types (read on the server, 24 Dec 2026)
        duckdb.connect().execute("COPY (SELECT * REPLACE (CAST(expiration AS DATE) AS expiration, "
                                 "CAST(strike AS DOUBLE) AS strike) "
                                 f"FROM (VALUES {values}) t({COLUMNS[stem]})) "
                                 f"TO {base.sql_path(path)} (FORMAT parquet)")


def _evening(day: date, oi: list, eod: list) -> None:
    """The same answers as ``thetadata/far_contracts`` keeps them on its evening."""
    for stem, rows in (("oi", oi), ("eod", eod)):
        path = fc.answer_path(day, stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(path, "wt", encoding="utf-8") as f:
            f.write(COLUMNS[stem].replace('"', "").replace(" ", "") + "\n")
            f.writelines(",".join(map(str, r)) + "\n" for r in rows)
    base.write_raw_json(fc.done_path(day), {})


def test_a_stored_session_gives_the_rows_its_evening_would(monkeypatch):
    for put in (_store, _evening):
        put(D, OI, EOD)
        put(NXT, OI_NEXT, EOD)
    monkeypatch.setattr(calendar, "now_ny", lambda: datetime(2026, 12, 25, 12, 0, tzinfo=calendar.NY))
    ctx = base.RunContext(run_id="r", dataset=fc.NAME, sleep=lambda s: None)
    try:
        evening = fc.DATASET.session_rows(ctx, D)
    finally:
        ctx.close()
    stored = lh.session_rows(D)

    def data(rows):
        return sorted(tuple((k, v) for k, v in r.items() if k not in ("run_id", "fetched_at", "oi_fetched_at", "observed"))
                      for r in rows)
    assert data(stored) == data(evening)
    by_symbol = {r["option_symbol"]: r for r in stored}
    assert set(by_symbol) == {"AAA271217C00050000", "AAA271217C00055000", "ZQBB271217P00010000", "CCC271217C00020000"}, \
        "183 days out with volume only"
    call = by_symbol["AAA271217C00050000"]
    assert (call["oi_status"], call["open_interest"], call["oi_next"], call["opened_share"]) == ("matched", 100, 130, 0.5)
    assert by_symbol["AAA271217C00055000"]["oi_status"] == "missing"
    assert by_symbol["CCC271217C00020000"]["open_interest"] is None
    assert by_symbol["ZQBB271217P00010000"]["ticker"] == "ZQB-B", "the spine's spelling (#2824)"
    assert {r["observed"] for r in stored} == {False}


def test_the_last_stored_session_has_no_next_open_interest():
    _store(NXT, OI, EOD)
    assert {r["oi_status"] for r in lh.session_rows(NXT)} == {"stale"}


def test_a_market_holiday_and_a_day_with_one_file_are_no_sessions():
    assert lh.sessions() == [], "no folder yet"
    _store(D, OI, EOD)
    _store(HOLIDAY, OI, EOD)
    _store(NXT, OI, EOD)
    lh.answer_path(NXT, "oi").unlink()
    assert lh.sessions() == [D]
    for day in (HOLIDAY, NXT):
        with pytest.raises(base.SourceError, match="not a stored session"):
            lh.session_rows(day)


def test_the_stored_year_is_not_served():
    """The LEAPS test's rule is fixed before anybody looks at an opened share (#746 step 6)."""
    _store(D, OI, EOD)
    _store(NXT, OI_NEXT, EOD)
    assert lh.session_rows(D)
    assert lh.FOLDER not in tables.OPTION_FAR_CONTRACT.sources, "no source of the served table"
    con = duckdb.connect()
    assert tables.build_tables(con, ["option_far_contract"]) == {"option_far_contract": 0}
