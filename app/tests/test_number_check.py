"""RC-public #3026: a board's number that contradicts another stored number is named, with what was expected."""
from __future__ import annotations

import ast
import gzip
import json
import math
import os
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import httpx
import pytest

from revenuechaser.app import dashboard, runners
from revenuechaser.app.number_check import checks as number_check
from revenuechaser.core import automations, job_lock, v2_envelope, v2_parts
from revenuechaser.core.calendar import AMS
from revenuechaser.core.reporting_common import write_board
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_spx_gamma import config as spx_config
from revenuechaser.rcdata import ops, serving
from revenuechaser.rcdata.build.options import tables as option_tables, thetadata_spx_chain as chain
from revenuechaser.rcdata.build.spine import wrds
from revenuechaser.rcdata.tests import fund_store, ownership_fixture
from revenuechaser.scripts import board_fetch

WAIT_IDLE = board_fetch._wait_idle
YEAR_END = date.today() - timedelta(days=100)         # the year check looks back from the real day
CHRISTMAS_EVE = date(2026, 12, 24)                    # a Thursday; the next session is Monday the 28th


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The day of the run, set by a test with ``clock[0] = ...``."""
    now = [datetime(2026, 12, 28, 13, 30, tzinfo=AMS)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0].astimezone(tz)
    monkeypatch.setattr(number_check, "datetime", Clock)
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: [])
    return now


def store(kind: str, *statements) -> None:
    path = serving.live_path(kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as con:
        for sql, *rows in statements:
            con.executemany(sql, *rows) if rows else con.execute(sql)


def caps() -> None:
    store("prices", ("CREATE TABLE market_cap_daily (security_id TEXT, cik TEXT, session_date DATE, market_cap DOUBLE, issuer_market_cap DOUBLE)",),
          ("INSERT INTO market_cap_daily VALUES (?, ?, ?, ?, ?)", [
              ["1:01", "1", CHRISTMAS_EVE, 8e8, 1e9], ["1:02", "1", CHRISTMAS_EVE, 2e8, 1e9],        # the preferred was added
              ["2:01", "2", CHRISTMAS_EVE, 3e8, 5e8], ["2:02", "2", CHRISTMAS_EVE, 2e8, 5e8],        # two common classes
              ["3:90", "3", CHRISTMAS_EVE, 7e8, 9e8],                                                # an ADR has no common class
              ["5:01", "5", CHRISTMAS_EVE, 9e8, 1e9], ["5:02", "5", date(2026, 12, 23), 1e8, 9e8],   # B traded on the 23rd only
              ["4:01", "4", CHRISTMAS_EVE, 6e8, 6e8]]))                                              # typed by Compustat only
    names = [["ZQAA", "1", "1", "01", "common"], ["ZQAP", "1", "1", "02", "preferred"], ["ZQBB", "2", "2", "01", "common"],
             ["ZQBC", "2", "2", "02", "common"], ["ZQAD", "3", "3", "90", "adr"], ["ZQUU", "4", "4", "01", "unknown"],
             ["ZQVA", "5", "5", "01", "common"], ["ZQVB", "5", "5", "02", "common"]]
    store("spine", ("CREATE TABLE security (ticker TEXT, cik TEXT, gvkey TEXT, iid TEXT, security_type TEXT, composite_figi TEXT)",),
          ("INSERT INTO security VALUES (?, ?, ?, ?, ?, NULL)", names),
          ("CREATE TABLE my_universe (ticker TEXT, kind TEXT, stock_filter_pass BOOLEAN)",),
          ("INSERT INTO my_universe VALUES (?, 'stock', true)", [[n[0]] for n in names if n[0] != "ZQAP"] + [["ZQCC"], ["ZQDD"], ["ZQEE"]]))
    issues = wrds.parquet_dir("wrds/sec_idhist") / "snapshot=2026-12-01" / "security.parquet"
    issues.parent.mkdir(parents=True)
    with duckdb.connect() as con:
        con.execute(f"COPY (SELECT '4' AS gvkey, '01' AS iid, '0' AS tpci, 1.0 AS fetched_at) TO '{issues}' (FORMAT parquet)")


def facts() -> None:
    def fact(cik, field, kind, end, value, filed=None, days=90, derived=False, form=None):
        return {"cik": cik, "field": field, "period_type": kind, "period_start": end - timedelta(days=days), "period_end": end,
                "value": value, "derived": derived, "preliminary": False, "accn": "0", "filed": filed or end + timedelta(days=30),
                "form": form, "source": "test"}

    def year(cik, field, whole, *parts, end=YEAR_END, days=364, derived=False):
        """``derived``: the last quarter is the year less nine months, as the store works it out."""
        return [fact(cik, field, "annual", end, whole, days=days),
                *(fact(cik, field, "quarterly", end - timedelta(days=91 * n), part, derived=derived and not n) for n, part in enumerate(parts))]
    us = {"ZQAA": 1, "ZQBB": 2, "ZQCC": 3, "ZQDD": 5, "ZQEE": 6, "ZQFF": 7, "ZQHH": 9, "ZQII": 10, "ZQJJ": 11, "ZQKK": 12, "ZQLL": 13}
    companies = [{"ticker": t, "cik": str(cik), "is_us": True, "source": "test"} for t, cik in us.items()]
    companies.append({"ticker": "ZQGG", "cik": "8", "is_us": False, "source": "test"})
    rows = [*year("1", "revenue", 1.5e6, 9.3e6, 10e6, 10e6, 10e6, derived=True), *year("2", "revenue", 4e8, 1e8, 1e8, 1e8, 1.01e8),
            *year("2", "net_income", -4e6, -1e6, -1e6, -1e6, -1e6), *year("3", "revenue", 9e6, 1e6, 1e6, 1e6),      # three quarters
            *year("3", "revenue", 9e6, 1e6, 1e6, 1e6, 1e6, end=YEAR_END - timedelta(days=364)),                      # and an older whole year
            *year("5", "revenue", 5e6, 2.5e6, 2.5e6, 4e6, 4e6, days=180),                                            # a transition year
            *year("6", "revenue", 4e6, 1e6, 1e6, 1e6, 1e6, derived=True),                                            # fits by construction
            fact("2", "revenue", "quarterly", YEAR_END - timedelta(days=364), 7e8),                                  # the year before
            fact("10", "eps_diluted", "annual", date(2026, 9, 30), 1.0, filed=date(2026, 12, 15), form="10-K"),     # ZQII's report
            fact("6", "eps_diluted", "annual", date(2026, 9, 30), 1.0, filed=date(2026, 12, 16), form="DEF 14A"),   # ZQEE's proxy statement
            fact("12", "eps_diluted", "quarterly", date(2026, 9, 30), 1.0, filed=date(2026, 12, 21), form="10-Q")]

    def results(cik, day, at=None, event=None):
        return {"cik": str(cik), "accession": f"{cik}-{day}", "form": "8-K", "filing_date": day, "report_date": event or day, "kind": "item",
                "item": "2.02", "source": "test", "accepted_at": at}
    autumn = [results(cik, date(2026, 9, 21)) for cik in (*us.values(), 8)]
    con = fund_store._connect()
    try:
        fund_store._insert(con, "fundamental_company", companies)
        fund_store._insert(con, "fundamental_fact", rows)
        fund_store.tables.create(con, "earnings_reported")
        fund_store._insert(con, "earnings_reported", [{"cik": "12", "period_end": date(2026, 9, 30), "report_date": date(2026, 12, 17),
                                                        "eps_reported": 1.0, "source": "test"}])
        fund_store._insert(con, "filing_item", [
            *autumn, results(1, date(2026, 12, 17), datetime(2026, 12, 17, 12, 2)),
            results(2, date(2026, 12, 21), datetime(2026, 12, 21, 22, 17), event=date(2026, 12, 17)),
            results(3, date(2026, 12, 17), datetime(2026, 12, 17, 12, 35)), results(5, date(2026, 12, 17), datetime(2026, 12, 17, 21, 15)),
            results(9, date(2026, 12, 17), datetime(2026, 12, 17, 22, 13)), results(10, date(2026, 12, 18), datetime(2026, 12, 18, 22, 6)),
            {**results(13, date(2026, 12, 16), event=date(2026, 9, 30)), "form": "10-Q", "item": None},
            {**results(99, CHRISTMAS_EVE), "item": "8.01"}])
    finally:
        con.close()


#: Card -> its day and half; what the filings above say of it.
CARDS = {
    "ZQAA": (15, ""),        # reported on the 17th
    "ZQBB": (17, ""),        # the release of the 17th was filed on the 21st
    "ZQCC": (16, "PM"),      # filed on the 17th before the open: the session the card means
    "ZQDD": (16, "PM"),      # filed on the 17th after the close: the session after it
    "ZQEE": (17, ""),        # nothing filed
    "ZQFF": (23, "AM"),      # nothing filed yet, two sessions old
    "ZQGG": (15, ""),        # a foreign filer
    "ZQHH": (17, "AM"),      # the right day, reported after the close
    "ZQII": (15, ""),        # the 10-K came on the day, the 8-K on the 18th
    "ZQJJ": (17, ""),        # nothing filed, and the card says "unconfirmed"
    "ZQKK": (17, ""),        # no 8-K, but its result is stored for the day; the 10-Q came later
    "ZQLL": (16, "")}        # its 10-Q is in the list of filings only: the figures are not read yet


def pages(points: float = 60.0) -> None:
    page = runners.EARNINGS_LATEST
    page.parent.mkdir(parents=True, exist_ok=True)
    full = radar_rows.cards()[0]
    radar_rows.write_page(page, [replace(full, ticker=t, earnings_date=date(2026, 12, day), report_time_label=half,
                                           day_state="unconfirmed" if t == "ZQJJ" else "") for t, (day, half) in CARDS.items()])
    cells = {"ZQAA": (1, 1, 419.6), "ZQBB": (4, 4, 10.0), "ZQCC": (1.07, 1, 50.0), "ZQDD": (1, 1, 90.0), "ZQEE": (1, 1, None)}
    rows = [{t: [t, t, "", [["", a], ["", b], ["", shown]]]} for t, (a, b, shown) in cells.items()]
    write_board(runners.SEC_13F_LATEST, "", extras={"ix-000": {}, **{f"rows-{i:03x}": {"rows": row} for i, row in enumerate(rows)}},
                envelope_data={"parts": {"detail": {"prefix": "rows-", "buckets": 5, "cols": ["sh_2026-06-30", "sh_2026-09-30", "price_delta"]}}})
    for path in (page, v2_envelope.envelope_path(runners.SEC_13F_LATEST)):
        os.utime(path, (datetime(2026, 12, 27, 9, tzinfo=AMS).timestamp(),) * 2)
    snapshot = spx_config.PARSED_ROOT / CHRISTMAS_EVE.isoformat() / "snapshot.json"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text(json.dumps({"current_level": 6000.0, "expected_move": {"points": points}}), encoding="utf-8")


def options(front=date(2026, 12, 28), sessions=1) -> None:
    part = option_tables.partition_path(chain.SOURCE, chain.CHAIN_TABLE, CHRISTMAS_EVE)
    part.parent.mkdir(parents=True, exist_ok=True)
    leg = 50 * math.sqrt(2 / math.pi * sessions) / 2   # a straddle that costs a one-day range of 50 points
    rows = [("SPXW", front, 6000, r, leg) for r in "CP"] + [("SPXW", front, 6050, r, 9 * leg) for r in "CP"]
    rows += [("SPXW", front, 5999, "C", 9 * leg), ("SPX", front, 6000, "C", 9 * leg),
             *(("SPXW", front + timedelta(days=1), 6000, r, 9 * leg) for r in "CP")]
    with duckdb.connect() as con:
        con.execute('CREATE TABLE c (trading_class TEXT, expiry DATE, strike DOUBLE, "right" TEXT, mid DOUBLE)')
        con.executemany("INSERT INTO c VALUES (?, ?, ?, ?, ?)", rows)
        con.execute(f"COPY c TO '{part}' (FORMAT parquet)")


def holdings() -> None:
    first, last = "2026-06-30", "2026-09-30"
    ownership_fixture.serve_13f({t: {q: {"value": 100.0, "shares": 1.0} for q in (first, last)} for t in ("ZQAA", "ZQBB", "ZQCC", "ZQDD")})
    filers = {"ZQAA": ([100] * 5, [52] * 5),
              "ZQBB": ([100, 100, 100, .1, .1], [110] * 5),            # two filers wrote thousands for dollars in the first quarter
              "ZQCC": ([100] * 5, [100] * 5),                          # the board's first count is not the filed one: restated since
              "ZQDD": ([100] * 5, [100] * 4)}                          # too few filers for a median
    store("ownership", ("CREATE TABLE sec13f_filer_holdings (cik TEXT, period DATE, ticker TEXT, shares DOUBLE, value DOUBLE)",),
          ("INSERT INTO sec13f_filer_holdings VALUES (?, ?, ?, 3, ?)", [
              [str(n), q, t, 3 * price] for t, both in filers.items() for q, prices in zip((first, last), both) for n, price in enumerate(prices)]),
          ("CREATE TABLE fund_debt_holding (quarter TEXT, value_usd DOUBLE)",),
          ("INSERT INTO fund_debt_holding VALUES (?, ?)", [["2025q4", 1e9], ["2026q1", 6e9], ["2026q1", 4e9], ["2026q2", 4e9], ["2026q3", 9e9]]))


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A wrong and a right number for each check, and the right ones that look wrong."""
    monkeypatch.setattr(spx_config, "PARSED_ROOT", tmp_path / "parsed")
    monkeypatch.setattr(number_check, "TRUTHS", tuple(t._replace(least=1, flood=1) for t in number_check.TRUTHS))
    for write in (caps, facts, pages, options, holdings):
        write()


def asked() -> dict[str, dict]:
    answer = dashboard.app.test_client().get("/api/number-check").get_json()
    assert answer["ok"]
    return {t["key"]: t for t in answer["truths"]}


def said(truth: dict) -> list[tuple]:
    return [(n["name"], n["shown"], n["expected"]) for n in truth["names"]]


WRONG = {
    "market_cap": [("ZQAA", "$1B", "$800M")],
    "year": [("ZQAA revenue", "$1.5M", "$39.3M")],
    "price_delta": [("ZQAA", "+419.6 %", "-48.0 %")],
    "spx": [("24 Dec", "60 points", "50 points")],
    "radar": [("ZQAA", "15 Dec", "17 Dec"), ("ZQDD", "16 Dec", "17 Dec"), ("ZQEE", "17 Dec", "no report at the SEC")],
    "funds": [("2026q2", "$4B", "about $10B")]}
COMPARED = {"market_cap": 5, "year": 3, "price_delta": 2, "spx": 1, "radar": 9, "funds": 3}


def test_each_wrong_number_is_named_with_the_right_one_and_no_right_number_is(world, capsys):
    files = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in serving.live_path("prices").parent.glob("*.duckdb")}
    assert len(files) == 4
    assert number_check.main() == 0
    truths = asked()
    assert {key: sorted(said(t)) for key, t in truths.items()} == WRONG
    assert {key: t["compared"] for key, t in truths.items()} == COMPARED
    assert all((t["state"], t["since"], t["count"]) == ("named", "2026-12-28", len(WRONG[key])) for key, t in truths.items())
    assert files == {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in files}, "a served file was written"
    log = capsys.readouterr().out
    assert "ZQAA" in log and "$" not in log and "points" not in log, "the log names, it says no value"


def test_a_repaired_number_goes_and_one_still_wrong_keeps_its_first_day(world, clock):
    number_check.main()
    before = len(ops.setting_changes(number_check.STATE))
    clock[0] += timedelta(days=1)
    pages(points=50.0)
    number_check.main()
    assert len(ops.setting_changes(number_check.STATE)) - before == 2, "only the repaired check and the run itself are written"
    truths = asked()
    assert (truths["spx"]["state"], truths["spx"]["count"], truths["spx"]["since"], truths["spx"]["names"]) == ("ok", 0, None, [])
    assert (truths["year"]["state"], truths["year"]["since"]) == ("named", "2026-12-28")


def test_a_quarter_given_anew_after_the_years_report_counts_as_it_stood_then(world):
    # #3442: a 10-Q leaves a business out that was sold since, and the year still holds it until the next 10-K.
    def rows(cik, whole, days):
        """Quarters of 100 m, one of them made 50 m by a report ``days`` after the year's end, 30 days before the 10-K or after it."""
        def fact(kind, end, value, filed, span, first=None):
            return {"cik": cik, "field": "net_income", "period_type": kind, "period_start": end - timedelta(days=span), "period_end": end,
                    "value": value, "derived": False, "preliminary": False, "accn": "0", "filed": filed, "form": None, "source": "test",
                    "first_value": first or value, "first_filed": end + timedelta(days=20)}
        quarters = [YEAR_END - timedelta(days=91 * n) for n in range(4)]
        return [fact("annual", YEAR_END, whole, YEAR_END + timedelta(days=50), 364),
                fact("quarterly", quarters[1], 5e7, YEAR_END + timedelta(days=days), 90, first=1e8),
                *(fact("quarterly", end, 1e8, end + timedelta(days=20), 90) for end in (quarters[0], *quarters[2:]))]
    con = fund_store._connect()
    try:
        fund_store._insert(con, "fundamental_fact", [*rows("1", 4e8, 80), *rows("3", 4e8, 20), *rows("6", 5e8, 80)])
    finally:
        con.close()
    number_check.main()
    anew = (YEAR_END - timedelta(days=91)).strftime("%-d %b %Y")
    assert sorted(said(asked()["year"])) == WRONG["year"] + [
        ("ZQCC net income", "$400M", "$350M"),      # the 10-K knew the new quarter
        ("ZQEE net income", "$500M", f"$400M ($350M with {anew} as given anew)")]       # neither sum is the year


def test_a_straddle_over_two_sessions_gives_the_range_of_one(world):
    options(front=date(2026, 12, 29), sessions=2)
    pages(points=50.0)
    number_check.main()
    assert (asked()["spx"]["state"], asked()["spx"]["compared"]) == ("ok", 1)


def test_the_newest_spx_day_is_judged_or_none_is(world):
    """An older day that fits must not stand for a newest day that could not be compared."""
    newest = spx_config.PARSED_ROOT / "2026-12-28" / "snapshot.json"
    newest.parent.mkdir()
    for snap, why in (({"current_level": 6000.0, "expected_move": {"points": 90.0}}, "no option chain of 2026-12-28"),
                      ({"current_level": 6000.0, "expected_move": {"points": 90.0}, "historical_live_files": ["interpolated_iv.json"]},
                       "no range on the board for 2026-12-28")):
        newest.write_text(json.dumps(snap), encoding="utf-8")
        number_check.main()
        assert (asked()["spx"]["state"], asked()["spx"]["why"]) == ("no input", why)


def test_a_quarter_far_above_those_that_agree_is_named_itself(world):
    """And two short quarters in a row, #3017's own shape, are named instead of the right one after them."""
    for totals, named in (([10, 10, 12.5, 10, 11], [("2026q1", "$12.5B", "about $10B")]), ([10, 10, 12, 10, 11], []),
                          ([10, 10, 20, 10, 11], [("2026q1", "$20B", "about $10B")]), ([10, 10, 10, 10, 20], [("2026q3", "$20B", "about $10B")]),
                          ([15, 15, 10, 10, 15], [("2026q1", "$10B", "about $15B"), ("2026q2", "$10B", "about $15B")])):
        store("ownership", ("DELETE FROM fund_debt_holding",), ("INSERT INTO fund_debt_holding VALUES (?, ?)", [
            [quarter, total * 1e9] for quarter, total in zip(("2025q3", "2025q4", "2026q1", "2026q2", "2026q3"), totals)]))
        number_check.main()
        assert sorted(said(asked()["funds"])) == named


def test_news_after_an_early_close_belongs_to_the_next_session(world, clock):
    """A card of the 23rd after the close means the session of Christmas Eve, which ended at 13:00."""
    clock[0] = datetime(2026, 12, 29, 13, 30, tzinfo=AMS)
    page = runners.EARNINGS_LATEST
    radar_rows.write_page(page, [replace(radar_rows.cards()[0], ticker="ZQFF", earnings_date=date(2026, 12, 23), report_time_label="PM", day_state="")])
    os.utime(page, (clock[0].timestamp(),) * 2)
    for hour, named in ((17, []), (19, [("ZQFF", "23 Dec", "24 Dec")])):         # 12:30 and 14:30 in New York
        store("fundamentals", ("DELETE FROM filing_item WHERE cik = '7' AND filing_date > '2026-12-01'",),
              ("""INSERT INTO filing_item (cik, accession, form, filing_date, report_date, kind, item, source, accepted_at)
                  VALUES ('7', ?, '8-K', ?, ?, 'item', '2.02', 'test', ?)""",
               [[str(hour), CHRISTMAS_EVE, CHRISTMAS_EVE, datetime(2026, 12, 24, hour, 30)]]),
              ("UPDATE filing_item SET filing_date = '2026-12-28' WHERE cik = '99'",))
        number_check.main()
        assert said(asked()["radar"]) == named


def test_a_13f_draw_half_written_is_not_judged(world):
    """The files of two draws stand side by side while the second is written: their rows are no board."""
    part = v2_parts.part_path(runners.SEC_13F_LATEST, "rows-000")
    part.write_bytes(gzip.compress(json.dumps({**json.loads(gzip.decompress(part.read_bytes())), "built_at": "later"}).encode()))
    number_check.main()
    assert (asked()["price_delta"]["state"], asked()["price_delta"]["why"]) == ("no input", "13F files half written")
    part.unlink()
    number_check.main()
    assert asked()["price_delta"]["state"] == "no input"


def test_a_13f_quarter_still_arriving_is_waited_for(world, clock, monkeypatch):
    """Until the deadline few names have enough filers in the newest quarter. Enough of them are judged on any day."""
    for day, enough, state in ((date(2026, 11, 20), 3, "waiting"), (date(2026, 11, 20), 2, "named"), (date(2026, 12, 28), 3, "named")):
        monkeypatch.setattr(number_check, "PRICE_DELTAS", enough)
        clock[0] = datetime(day.year, day.month, day.day, 13, 30, tzinfo=AMS)
        number_check.main()
        assert asked()["price_delta"]["state"] == state


def test_a_check_that_cannot_judge_says_why_and_keeps_the_last_names(world, clock, monkeypatch):
    number_check.main()

    def broken(_con):
        raise duckdb.CatalogException("no such table")
    monkeypatch.setattr(number_check, "TRUTHS", tuple(t._replace(read=broken) if t.key == "year" else t for t in number_check.TRUTHS))
    serving.live_path("prices").unlink()
    clock[0] += timedelta(days=4)
    assert number_check.main() == number_check.EXIT_FAILED
    truths = asked()
    assert {key: (t["state"], t["why"]) for key, t in truths.items()} == {
        "market_cap": ("no input", "prices.duckdb"), "year": ("failed", "CatalogException"), "price_delta": ("named", None),
        "spx": ("old", "data of 2026-12-24"), "radar": ("old", "data of 2026-12-24"), "funds": ("named", None)}
    assert {key: sorted(said(t)) for key, t in truths.items()} == WRONG


def test_a_busy_store_is_not_read(world, monkeypatch):
    monkeypatch.setattr(board_fetch, "_wait_idle", lambda *_: ["job lock rcdata_build"])
    monkeypatch.setattr(serving, "connect_scratch", lambda: pytest.fail("read a store that is being written"))
    assert number_check.main() == number_check.EXIT_NOT_RUN
    assert {(t["state"], t["why"]) for t in asked().values()} == {("not run", "job lock rcdata_build")}


@pytest.mark.parametrize("held, kept", [
    (["sec_reads_ask", "rcdata_fetch_sec_companyfacts"], []), (["sec_reads_ask", "rcdata_build"], ["rcdata_build"]),
    (["rcdata_kind_prices"], ["rcdata_kind_prices"]), (["rcdata_fetch_wrds_sec_idhist"], ["rcdata_fetch_wrds_sec_idhist"]),
    (["rcdata_fetch_thetadata_spx_chain"], ["rcdata_fetch_thetadata_spx_chain"]), (["sec_13f"], ["sec_13f"]), (["a_new_writer"], ["a_new_writer"])])
def test_only_what_writes_a_file_the_checks_read_is_waited_for(world, monkeypatch, held, kept):
    """An SEC reads round held its lock for hours on 27 Dec 2026 and would have cost the day's check."""
    monkeypatch.setattr(board_fetch, "_wait_idle", WAIT_IDLE)
    monkeypatch.setattr(number_check, "WAIT_S", -1)
    body = {"idle": False, "reasons": [f"job lock {name} held by pid 1" for name in held]}
    monkeypatch.setattr(httpx, "get", lambda *_, **__: httpx.Response(200, json=body))
    assert number_check.main() == (number_check.EXIT_NOT_RUN if kept else 0)
    if kept:
        assert {t["why"] for t in asked().values()} == {"; ".join(f"job lock {name} held by pid 1" for name in kept)}


def test_a_dashboard_that_does_not_answer_is_no_run(world, monkeypatch):
    def down(*_):
        raise httpx.ConnectError("8000")
    monkeypatch.setattr(board_fetch, "_wait_idle", down)
    assert number_check.main() == number_check.EXIT_NOT_RUN
    assert {t["state"] for t in asked().values()} == {"not run"}


@pytest.mark.parametrize("lock, code, state", [("rcdata_kind_prices", 3, "not run"), ("rcdata_build", 3, "not run"), ("rcdata_fetch_sec", 0, "named")])
def test_only_a_build_that_starts_meanwhile_stops_the_run(world, monkeypatch, lock, code, state):
    monkeypatch.setattr(job_lock, "holders", lambda: [(lock, 1)])
    assert number_check.main() == code
    assert {t["state"] for t in asked().values()} == {state}


def test_a_check_that_never_ran_is_not_ok():
    assert {(t["state"], t["why"], t["count"]) for t in asked().values()} == {("not run", "never", 0)}


def test_an_unreadable_ops_store_is_an_answer(monkeypatch):
    def down(_topic):
        raise OSError("no ops store")
    monkeypatch.setattr(ops, "setting_changes", down)
    answer = dashboard.app.test_client().get("/api/number-check")
    assert (answer.status_code, answer.get_json()) == (200, {"ok": False, "error": "OSError"})


def judged(*aparts, hollow=False):
    truth = number_check.TRUTHS[0]._replace(least=2, limit=.05, flood=.5)
    rows = [number_check.Row(f"ZQ{i:02d}", "a", "b", apart, hollow) for i, apart in enumerate(aparts)]
    return number_check.judged(truth, date(2026, 12, 24), rows, {}, date(2026, 12, 28))


def test_the_limit_itself_fits_and_a_number_that_cannot_be_compared_does_not():
    assert judged(.05, .02)["state"] == "ok"
    assert judged(.05, .051, float("nan"))["count"] == 2


def test_too_few_rows_are_not_judged():
    assert judged(.9)["state"] == "no input"
    assert judged(.01, .01, .9, hollow=True)["state"] == "no input", "a fit that proves nothing is no comparison"


def test_a_flood_is_marked_and_its_count_is_whole():
    entry = judged(*[.1] * 30, .01)
    assert (entry["flood"], entry["count"], len(entry["names"])) == (True, 30, number_check.KEPT)
    assert judged(.1, .01, .01)["flood"] is False


def test_the_check_works_out_its_numbers_itself():
    """A check that calls the board's own calculation, or the builder's, shares its fault."""
    tree = ast.parse(Path(number_check.__file__).read_text(encoding="utf-8"))
    used = {f"{node.module}.{name.name}" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for name in node.names}
    used = {name.removeprefix("revenuechaser.") for name in used if ".module_" in name or ".build." in name}
    assert used == {"module_spx_gamma.config.PARSED_ROOT", "module_earnings_radar.v2_split.read_page", "rcdata.build.spine.wrds",
                    "rcdata.build.options.tables", "rcdata.build.options.thetadata_spx_chain"}


def test_the_fetch_switch_does_not_stop_the_check():
    """A run it skips ends as a success, and Home would show the day before for 36 hours."""
    assert automations.switch_for("RC-Check-Numbers") is None


def test_the_jobs_list_says_why_a_run_did_not_start():
    entry = automations.entry("RC-Check-Numbers")
    assert automations._not_ready(entry, 3, ['{"status": "not_ready", "reason": "job lock rcdata_build"}']) == "did not run: job lock rcdata_build"
