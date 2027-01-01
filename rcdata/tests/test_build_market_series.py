"""``market_series``: each source parses its fixture to the key shape; the whole dataset builds and serves."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.rcdata import ops, read, serving
from revenuechaser.rcdata.build import base, finnhub, market_series as ms
from revenuechaser.rcdata.build.sources import (bls, cboe, cftc, cftc_schedule, dol, fed, finnhub_country, fred, ssga,
                                                 treasury, yahoo)

from . import dol_fixture


def _keys(rows):
    return {(r["series_id"], r["obs_date"]) for r in rows}


def test_treasury_parses_every_tenor(fixture_text):
    rows = treasury.parse(fixture_text("treasury_2026.csv"), {})
    by = {(r["series_id"], r["obs_date"]): r["value"] for r in rows}
    assert by[("UST_PAR_10Y", date(2026, 10, 27))] == 4.02
    assert by[("UST_PAR_1.5M", date(2026, 10, 26))] == 4.02
    assert ("UST_PAR_1.5M", date(2026, 10, 23)) not in by          # an empty cell is no row
    assert {r["series_id"] for r in rows} >= {"UST_PAR_1M", "UST_PAR_6M", "UST_PAR_1Y", "UST_PAR_30Y"}
    assert treasury.tenor("1 Mo") == "1M" and treasury.tenor("30 Yr") == "30Y" and treasury.tenor("Date") is None


def test_cboe_parses_ohlc_and_single_column_files(fixture_text):
    vix = cboe.parse(fixture_text("VIX_History.csv"), {"symbol": "VIX"})
    last = [r for r in vix if r["obs_date"] == date(2026, 10, 27)][0]
    assert (last["open"], last["high"], last["low"], last["close"], last["value"]) == (17.9, 18.0, 16.9, 17.1, 17.1)
    assert min(r["obs_date"] for r in vix) == date(1990, 1, 2)
    vvix = cboe.parse(fixture_text("VVIX_History.csv"), {"symbol": "VVIX"})
    assert [(r["obs_date"], r["value"], r["close"]) for r in vvix][-1] == (date(2026, 10, 27), 94.8, None)


def test_fred_skips_the_missing_dot(fixture_text):
    rows = fred.parse(fixture_text("fred_DGS10.json"), {"series": "DGS10"})
    assert [(r["obs_date"], r["value"]) for r in rows] == [
        (date(1962, 1, 2), 4.06), (date(2026, 10, 23), 4.04), (date(2026, 10, 26), 4.03)]


def test_cftc_rows_are_keyed_on_the_contract_code_across_the_2022_rename(fixture_text):
    import json
    doc = json.dumps({"tff": json.loads(fixture_text("cftc_tff.json")),
                      "disagg": json.loads(fixture_text("cftc_disagg.json"))})
    rows = cftc.parse(doc, {})
    series = "cftc:tff:13874A:asset_mgr_positions_long"
    assert [(r["obs_date"], r["value"]) for r in rows if r["series_id"] == series] == [
        (date(2022, 2, 1), 1200000.0), (date(2022, 2, 8), 1201000.0), (date(2026, 10, 20), 1300000.0)]
    ids = {r["series_id"] for r in rows}
    assert "cftc:disagg:067651:swap__positions_short_all" in ids and "cftc:tff:13874A:open_interest_all" in ids
    assert not any("pct_" in i or "change_" in i or "market_and_exchange" in i for i in ids)


def test_fed_parses_meetings_across_months_and_skips_notation_votes(fixture_text):
    m = fed.meetings(fixture_text("fomc.htm"))
    assert [d[0] for d in m] == [date(2026, 1, 27), date(2026, 3, 17), date(2026, 4, 28), date(2026, 10, 31),
                                 date(2027, 1, 26)]
    assert m[2] == [date(2026, 4, 28), date(2026, 4, 29)]
    assert m[3] == [date(2026, 10, 31), date(2026, 11, 1)]
    rows = fed.parse(fixture_text("fomc.htm"), {})
    decisions = sorted(r["obs_date"] for r in rows if r["series_id"] == "FOMC_DECISION")
    assert decisions[0] == date(2026, 1, 28) and len(decisions) == 5
    assert all(r["value"] == 1.0 for r in rows)


def test_bls_parses_cpi_release_days_from_folded_lines(fixture_text):
    rows = bls.parse(fixture_text("bls.ics"), {})
    assert [(r["series_id"], r["obs_date"]) for r in rows] == [
        ("CPI_RELEASE", date(2026, 11, 10)), ("CPI_RELEASE", date(2026, 12, 10))]


# ── The whole dataset, every source mocked at the HTTP boundary ──

def _countries(**premium) -> list[dict]:
    """An invented ``/country`` answer: a total of 5.5 for a premium of 0, in per cent as the source writes it."""
    codes = {"US": 0, "CA": 0, "GB": 0.9, "DE": 0, "JP": 1.1, "HK": 0.9, "CN": 1.1, "IN": 3.0, "BR": 4.5, **premium}
    return [{"code2": c, "country": c, "countryRiskPremium": p, "equityRiskPremium": None if p is None else 5.5 + p}
            for c, p in codes.items()]


def _navhist(ticker="XLK", rows=(("27-Oct-2026", 120.5, 687000000.0), ("26-Oct-2026", 119.9, 686500000.0))) -> bytes:
    """An SSGA NAV-history workbook in the live file's layout (two title rows, a blank, the header, newest first)."""
    import io

    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in (("Fund Name:", f"State Street {ticker} Select Sector SPDR ETF"), ("Ticker Symbol:", ticker), (None,),
              ("Date", "NAV", "Shares Outstanding", "Total Net Assets"), *rows):
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_ssga_parses_the_daily_share_count():
    rows = ssga.parse(_navhist(), {"symbol": "XLK"})
    assert {(r["series_id"], r["obs_date"], r["value"]) for r in rows} == {
        ("XLK.shares_outstanding", date(2026, 10, 27), 687000000.0),
        ("XLK.shares_outstanding", date(2026, 10, 26), 686500000.0)}
    with pytest.raises(base.SourceError):
        ssga.parse(b"<html>not the file</html>", {"symbol": "XLK"})


@pytest.fixture
def sources(http_mock, fixture_text, monkeypatch, tmp_path):
    monkeypatch.setenv("FRED_API_KEY", "fred-test-key")
    monkeypatch.setenv("FINNHUB_API_KEY", "finnhub-test-key")
    monkeypatch.setenv("RC_FINNHUB_BASE", "https://finnhub.test/api/v1")
    (tmp_path / "pace").mkdir()
    pace = finnhub.FilePacer(tmp_path / "pace", 0, sleep=lambda s: None)
    monkeypatch.setattr(finnhub, "pacer", lambda ctx: pace)
    http_mock.add("finnhub.test/api/v1/country", json.dumps(_countries()))
    monkeypatch.setattr(treasury, "BASE", "https://treasury.test/csv")
    monkeypatch.setattr(cboe, "BASE", "https://cboe.test/daily")
    monkeypatch.setattr(fred, "BASE", "https://fred.test/obs")
    monkeypatch.setattr(cftc, "TFF_BASE", "https://cftc.test/resource/udgc-27he.json")
    monkeypatch.setattr(cftc, "DISAGG_BASE", "https://cftc.test/resource/72hh-3qpy.json")
    monkeypatch.setattr(fed, "BASE", "https://fed.test")
    monkeypatch.setattr(bls, "BASE", "https://bls.test")
    monkeypatch.setattr(cftc_schedule, "BASE", "https://cftcschedule.test")
    monkeypatch.setattr(ssga, "BASE", "https://ssga.test/fund-data")
    monkeypatch.setattr(dol, "BASE", "https://dol.test")
    history = json.loads(fixture_text("yahoo_history_MOVE.json"))["bars"]
    http_mock.yahoo = []                                    # the symbols yfinance was asked for (no HTTP seam)
    monkeypatch.setattr(yahoo, "_history", lambda symbol: http_mock.yahoo.append(symbol) or history)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(2026, 10, 27, 22, 0, tzinfo=timezone.utc))
    http_mock.add("treasury.test", fixture_text("treasury_2026.csv"))
    http_mock.add("cboe.test/daily/VVIX", fixture_text("VVIX_History.csv"))
    http_mock.add("cboe.test", fixture_text("VIX_History.csv"))
    http_mock.add("fred.test", fixture_text("fred_DGS10.json"))
    http_mock.add("udgc-27he", fixture_text("cftc_tff.json"))
    http_mock.add("72hh-3qpy", fixture_text("cftc_disagg.json"))
    http_mock.add("fed.test", fixture_text("fomc.htm"))
    http_mock.add("bls.test", fixture_text("bls.ics"))
    http_mock.add("cftcschedule.test", fixture_text("cftc_release_schedule.htm"))
    http_mock.add("ssga.test", _navhist())
    http_mock.add("dol.test/agencies", dol_fixture.page())
    http_mock.add("dol.test", dol_fixture.workbook())
    return http_mock


def _run():
    return base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-27"}}, sleep=lambda s: None)


def test_cftc_schedule_keys_each_release_on_the_tuesday_it_reports(fixture_text):
    """#227: one row per release, on the report's Tuesday (the last one before the release), valued in days to the
    release, so a moved release overwrites its own key instead of leaving the old date served."""
    rows = cftc_schedule.parse(fixture_text("cftc_release_schedule.htm"), {})
    lag = {r["obs_date"]: r["value"] for r in rows if r["series_id"] == cftc_schedule.SERIES}
    assert len(lag) == len(rows) == 5 + 4 + 4 + 4
    assert lag[date(2025, 12, 30)] == 6.0                   # Mon 5 Jan 2026, after New Year
    assert lag[date(2026, 1, 6)] == 3.0                     # an ordinary Friday
    assert lag[date(2026, 6, 16)] == 6.0                    # Mon 22 Jun, after Juneteenth
    assert lag[date(2026, 11, 10)] == 6.0                   # Mon 16 Nov, after Veterans Day
    assert lag[date(2026, 11, 24)] == 6.0                   # Mon 30 Nov, the Thanksgiving week of the issue
    assert lag[date(2026, 12, 23)] == 5.0                   # Mon 28 Dec, after Christmas: Wednesday's report by then
    assert all(d.weekday() == 1 for d in lag if d < date(2026, 12, 14))


def test_cftc_schedule_dates_each_table_by_its_own_heading():
    """Review B1: a page with two years (December may show the next one) keeps each table's months in its year,
    in either order, so no past key is overwritten with a wrong lag."""
    table = lambda year, cells: (f"<h3>{year} Release Schedule</h3><table>"
                                 f"<tr><td>January</td>{''.join(f'<td>{c}</td>' for c in cells)}</tr></table>")
    a, b = table(2026, ("05*", "09")), table(2027, ("04*", "08"))
    for page in (a + b, b + a):
        lag = {r["obs_date"]: r["value"] for r in cftc_schedule.parse(page, {})}
        assert lag == {date(2025, 12, 30): 6.0, date(2026, 1, 6): 3.0, date(2026, 12, 30): 5.0, date(2027, 1, 6): 2.0}


def test_cftc_schedule_reads_the_year_from_a_heading_only():
    """Review nit (#355): a sentence naming another year's schedule must not re-date the table under it."""
    page = ("<h3>2027 Release Schedule</h3><p>The 2026 Release Schedule stays below until 31 Dec.</p>"
            "<table><tr><td>January</td><td>08</td></tr></table>")
    assert [r["obs_date"] for r in cftc_schedule.parse(page, {})] == [date(2027, 1, 6)]


@pytest.mark.parametrize("heading", ["<h3>&nbsp;2027 Release Schedule</h3>", "<h3>CFTC 2027 Release Schedule</h3>",
                                     "<h2 class='x'><strong>2027&nbsp;Release\n Schedule</strong></h2>"])
def test_cftc_schedule_reads_the_year_from_the_heading_text(heading):
    """#359 N1: the year is read from the heading's text, so a leading &nbsp; or a word before the year still dates
    the table; in December the 2027 rows must never fall into the 2026 section."""
    page = (f"<h3>2026 Release Schedule</h3><table><tr><td>December</td><td>28*</td></tr></table>"
            f"{heading}<table><tr><td>January</td><td>08</td></tr></table>")
    assert [r["obs_date"] for r in cftc_schedule.parse(page, {})] == [date(2026, 12, 23), date(2027, 1, 6)]


def test_cftc_schedule_ignores_a_year_outside_any_heading():
    """#359 N2: an empty heading followed by a sentence that starts with a year is not a heading for that year."""
    page = ("<h2><a id='t'></a></h2><p>2027 Release Schedule note</p>"
            "<table><tr><td>January</td><td>08</td></tr></table>")
    assert cftc_schedule.parse(page, {}) == []


@pytest.mark.parametrize("page, dates", [
    # Review S1 (#367): an unclosed heading still dates its own table, and never swallows the next year's heading.
    ("<h3>2026 Release Schedule<table><tr><td>December</td><td>28*</td></tr></table>"
     "<h3>2027 Release Schedule</h3><table><tr><td>January</td><td>08</td></tr></table>",
     [date(2026, 12, 23), date(2027, 1, 6)]),
    # ... nor is its table left to the year heading before it (delta review S1 at 129a004).
    ("<h3>2025 Release Schedule</h3><table><tr><td>March</td><td>07</td></tr></table>"
     "<h3>2026 Release Schedule<table><tr><td>March</td><td>06</td></tr></table>"
     "<h3>2027 Release Schedule</h3><table><tr><td>March</td><td>05</td></tr></table>",
     [date(2025, 3, 4), date(2026, 3, 3), date(2027, 3, 3)]),
    ("<h3>2026 Release Schedule</h4><table><tr><td>March</td><td>06</td></tr></table>", [date(2026, 3, 3)]),
    # A closed table inside the heading does not hide the heading (delta review N1).
    ("<h3>2027 Release Schedule<table></table></h3><table><tr><td>January</td><td>08</td></tr></table>",
     [date(2027, 1, 6)]),
    # Review S2: a heading without a year ends the previous year's section; its table is not dated.
    ("<h3>2026 Release Schedule</h3><table><tr><td>December</td><td>28*</td></tr></table>"
     "<h3>Release Schedule</h3><table><tr><td>January</td><td>08</td></tr></table>", [date(2026, 12, 23)]),
    # Review N1: a numeric no-break space between the year and the words is still a space.
    ("<h3>2027&#160;Release Schedule</h3><table><tr><td>January</td><td>08</td></tr></table>", [date(2027, 1, 6)]),
    # A cell with an entity before its day keeps the day (delta review N2).
    ("<h3>2027 Release Schedule</h3><table><tr><td>January</td><td>&#160;08</td></tr></table>", [date(2027, 1, 6)]),
])
def test_cftc_schedule_never_dates_a_table_with_another_headings_year(page, dates):
    assert [r["obs_date"] for r in cftc_schedule.parse(page, {})] == dates


def test_cftc_schedule_keys_a_tuesday_release_on_the_tuesday_before():
    lag = {r["obs_date"]: r["value"] for r in cftc_schedule.parse(
        "<h3>2026 Release Schedule</h3><table><tr><td>May</td><td>26*</td></tr></table>", {})}
    assert lag == {date(2026, 5, 19): 7.0}


def test_cftc_schedule_without_a_year_heading_parses_to_nothing():
    assert cftc_schedule.parse("<table><tr><td>January</td><td>09</td></tr></table>", {}) == []


def test_cftc_schedule_keeps_both_releases_of_a_week():
    """#3020: since 16 Dec 2026 Monday's report is out on Wednesday and Wednesday's on Friday. The cells are CFTC's own
    page of 26 Dec 2026; the two releases of a week shared one Tuesday key, so one of them was lost."""
    row = lambda month, cells: f"<tr><td>{month}</td>{''.join(f'<td>{c}</td>' for c in cells.split())}</tr>"
    page = ("<h3>2026 Release Schedule</h3><table>" + row("December", "04 11 16 18 23 30") + "</table>"
            "<h3>2027 Release Schedule</h3><table>" + row("January", "04* 06 08") + row("June", "16 21* 23")
            + row("November", "10 15* 17 19 24 29*") + "</table>")
    rows = cftc_schedule.parse(page, {})
    lag = {r["obs_date"]: r["value"] for r in rows}
    assert len(lag) == len(rows) == 6 + 3 + 3 + 6
    assert (lag[date(2026, 12, 1)], lag[date(2026, 12, 8)]) == (3.0, 3.0)                 # the last two Tuesdays
    assert (lag[date(2026, 12, 14)], lag[date(2026, 12, 16)]) == (2.0, 2.0)
    assert (lag[date(2026, 12, 21)], lag[date(2026, 12, 28)]) == (2.0, 2.0)
    assert date(2026, 12, 23) not in lag                    # CFTC lists no release for Christmas week's Wednesday
    assert lag[date(2026, 12, 30)] == 5.0                   # Mon 4 Jan, after New Year
    assert lag[date(2027, 6, 16)] == 5.0                    # Mon 21 Jun, after Juneteenth
    assert (lag[date(2027, 11, 10)], lag[date(2027, 11, 24)]) == (5.0, 5.0)               # Veterans Day, Thanksgiving


def test_cftc_is_asked_for_each_of_the_two_reports_on_its_release_day(sources):
    """#3020: with Wed 16 Dec stored, Monday 21 Dec's report is asked on Wed 23 Dec; the Tuesday rule waited until the
    next Friday."""
    folder = base.raw_root() / "cftc" / "cot"
    ctx = base.RunContext(run_id="r", dataset=ms.NAME, sleep=lambda s: None)

    def asked(as_of):
        before = len(sources.calls("udgc-27he"))
        cftc.fetch(ctx, as_of)
        return len(sources.calls("udgc-27he")) - before

    base.write_raw_json(folder / "2026-12-16.json.gz", {"tff": [], "disagg": []})
    assert [asked(date(2026, 12, d)) for d in (18, 21, 22, 23)] == [0, 0, 0, 1]
    base.write_raw_json(folder / "2026-12-21.json.gz", {"tff": [], "disagg": []})
    assert [asked(date(2026, 12, d)) for d in (23, 24, 25)] == [0, 0, 1]


def test_cftc_schedule_is_fetched_once_a_week(sources, monkeypatch):
    """B1 weekly: one fetch per week (Monday to Sunday); the other days of that week reuse its raw file."""
    _run()                                                  # Tue 27 Oct
    for now, as_of, calls in ((datetime(2026, 10, 28, 22, 0, tzinfo=timezone.utc), "2026-10-28", 1),
                              (datetime(2026, 11, 2, 22, 0, tzinfo=timezone.utc), "2026-11-02", 2)):
        monkeypatch.setattr(calendar, "_now", lambda now=now: now)
        base.run_request({"dataset": ms.NAME, "params": {"as_of": as_of}}, sleep=lambda s: None)
        assert len(sources.calls("cftcschedule.test")) == calls, as_of
    assert "cftc" in ms.DATASET.providers and "cftc_schedule" not in ms.DATASET.providers


def test_a_daily_run_builds_every_source_and_a_second_run_makes_no_call(sources):
    row = _run()
    assert row["result"] == "changed", row
    first_calls = len(sources.requests)
    # 1 Treasury year + 8 Cboe + 13 FRED + 2 CFTC reports + 1 FOMC + 1 BLS + 1 CFTC schedule + 1 Finnhub country
    # list + 11 SSGA workbooks + the Department of Labor's page and 2 workbooks over HTTP, and a yfinance read a symbol
    assert first_calls == 1 + len(cboe.SYMBOLS) + len(fred.SERIES) + 2 + 1 + 1 + 1 + 1 + len(ssga.FUNDS) + 3
    assert row["calls"] == first_calls + len(yahoo.SYMBOLS) and len(sources.yahoo) == len(yahoo.SYMBOLS)
    assert row["coverage"] == 1.0 and row["added"] == row["rows"] and row["removed"] == 0
    second = _run()
    assert len(sources.requests) == first_calls, "a second run the same day must not call any source"
    assert len(sources.yahoo) == len(yahoo.SYMBOLS)
    assert second["result"] == "unchanged" and second["calls"] == 0 and second["rows"] == row["rows"]


def test_the_served_rows_carry_session_dates_from_the_calendar(sources):
    _run()
    rows = {(r["series_id"], r["obs_date"]): r for r in read.market_series(["VIX", "DGS10", "FOMC_DECISION"])}
    assert rows[("VIX", date(2026, 10, 27))]["session_date"] == date(2026, 10, 27)
    assert rows[("VIX", date(1990, 1, 2))]["session_date"] is None            # before the calendar's table
    assert rows[("FOMC_DECISION", date(2026, 11, 1))]["session_date"] == date(2026, 10, 30)  # a Sunday
    r = rows[("DGS10", date(2026, 10, 26))]
    assert r["source"] == "fred" and r["source_as_of"] == date(2026, 10, 27) and r["status"] == "changed"
    assert r["frequency"] == "daily" and r["run_id"]


def test_an_in_range_row_typed_without_a_session_gets_one_at_build(sources, monkeypatch):
    """#2250 SC007-P3-K1: a Parquet row written before its year was in the calendar's table keeps an empty session
    date on disk; the served row gets it, and a day the table still does not cover stays empty."""
    to_parquet_all = ms.MarketSeries.to_parquet_all

    def typed_without_a_calendar(self, ctx, raws):
        with monkeypatch.context() as m:
            m.setattr(base, "session_date_of", lambda d: None)
            return to_parquet_all(self, ctx, raws)

    monkeypatch.setattr(ms.MarketSeries, "to_parquet_all", typed_without_a_calendar)
    assert _run()["result"] == "changed"
    rows = {(r["series_id"], r["obs_date"]): r["session_date"] for r in read.market_series(["VIX", "FOMC_DECISION"])}
    assert rows[("VIX", date(2026, 10, 27))] == date(2026, 10, 27)
    assert rows[("FOMC_DECISION", date(2026, 11, 1))] == date(2026, 10, 30)   # a Sunday
    assert rows[("VIX", date(1990, 1, 2))] is None                            # before the calendar's table


def test_the_fred_key_is_sent_but_never_stored_in_the_raw_metadata(sources):
    _run()
    fred_calls = sources.calls("fred.test")
    assert len(fred_calls) == len(fred.SERIES) and all(b"api_key=fred-test-key" in c.url.query for c in fred_calls)
    for meta in base.raw_root().rglob("*.meta.json"):
        assert "fred-test-key" not in meta.read_text()


def test_fred_without_a_key_is_an_issue_and_the_rest_still_build(sources, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "")
    row = _run()
    assert row["result"] == "changed" and sources.calls("fred.test") == []
    kinds = [r["kind"] for r in ops.rows("build_issues") if r["key"] == "fred"]
    assert kinds == ["missing_key"]


def test_one_source_down_is_an_issue_and_its_old_rows_stay_served(sources, http_mock, fixture_text):
    _run()
    before = len(read.market_series(["VIX"]))
    http_mock.routes.insert(0, ("cboe.test", b"down", 503, {}))
    row = base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-28"}}, sleep=lambda s: None)
    assert row["result"] in ("changed", "unchanged") and "cboe" in (row["note"] or "")
    assert len(read.market_series(["VIX"])) == before


def _fed_days(year: int) -> dict[str, list[date]]:
    out: dict[str, list[date]] = {}
    for r in read.market_series(["FOMC_MEETING", "FOMC_DECISION"]):
        if r["obs_date"].year == year:
            out.setdefault(r["series_id"], []).append(r["obs_date"])
    return {k: sorted(v) for k, v in out.items()}


def test_a_moved_fed_meeting_leaves_no_old_coming_day_and_a_past_one_stays(sources, http_mock, fixture_text):
    """#3080: the Fed moved 7-8 Dec 2027 to 16-17 Nov and the store served both. Here January 2027 moves to February,
    and the page also stops listing March 2026, which is past; a page with no 2027 at all takes nothing of it away."""
    _run()
    assert _fed_days(2027) == {"FOMC_MEETING": [date(2027, 1, 26), date(2027, 1, 27)],
                               "FOMC_DECISION": [date(2027, 1, 27)]}
    old = fixture_text("fomc.htm")
    head, tail = old.split("2027 FOMC Meetings")
    moved = (head.replace("<strong>March</strong>", "<strong></strong>") + "2027 FOMC Meetings"
             + tail.replace("January", "February").replace("26-27", "2-3"))
    http_mock.routes.insert(0, ("fed.test", moved.encode(), 200, {}))
    row = base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-28"}}, sleep=lambda s: None)
    want = {"FOMC_MEETING": [date(2027, 2, 2), date(2027, 2, 3)], "FOMC_DECISION": [date(2027, 2, 3)]}
    assert _fed_days(2027) == want, row["note"]
    assert (row["result"], row["added"], row["removed"]) == ("changed", 3, 3)
    assert date(2026, 3, 18) in _fed_days(2026)["FOMC_DECISION"]
    http_mock.routes.insert(0, ("fed.test", head.encode(), 200, {}))
    base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-29"}}, sleep=lambda s: None)
    assert _fed_days(2027) == want


def test_a_half_read_fed_page_takes_no_coming_day_away(sources, http_mock, fixture_text):
    """#3203: four coming meetings of 2027, then a page that lists the first only. All stay served and the build says so;
    the next complete page, without one of them, takes that one away."""
    def page(*months: str) -> bytes:
        head, tail = fixture_text("fomc.htm").split("2027 FOMC Meetings")
        row = tail[tail.index('<div class="row fomc-meeting">'):tail.index("26-27</div></div>") + len("26-27</div></div>")]
        return (head + "2027 FOMC Meetings" + tail.replace(row, "".join(row.replace("January", m) for m in months))).encode()

    def asked(day: str, *months: str) -> list[date]:
        http_mock.routes.insert(0, ("fed.test", page(*months), 200, {}))
        assert base.run_request({"dataset": ms.NAME, "params": {"as_of": day}}, sleep=lambda s: None)["result"] != "failed"
        return _fed_days(2027)["FOMC_DECISION"]

    months = ("January", "March", "June", "July")
    all_four = [date(2027, m, 27) for m in (1, 3, 6, 7)]
    assert asked("2026-10-27", *months) == all_four
    assert asked("2026-10-28", "January") == all_four
    keys = {r["key"] for r in ops.rows("build_issues") if r["kind"] == "page_read_short"}
    assert keys == {"fed:2027"}
    assert asked("2026-10-29", "January", "March", "July") == [date(2027, m, 27) for m in (1, 3, 7)]
    assert not [r for r in ops.rows("build_issues") if r["kind"] == "page_read_short" and r["resolved_on"] is None]
    # One coming meeting left in 2026, and a page that ends before it: nothing of the year is ahead any more.
    head = fixture_text("fomc.htm").replace("<strong>Oct/Nov</strong>", "<strong></strong>")
    http_mock.routes.insert(0, ("fed.test", head.encode(), 200, {}))
    base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-30"}}, sleep=lambda s: None)
    assert date(2026, 11, 1) in _fed_days(2026)["FOMC_DECISION"]
    assert {r["key"] for r in ops.rows("build_issues") if r["resolved_on"] is None and r["kind"] == "page_read_short"} \
        == {"fed:2026", "fed:2027"}


def test_a_moved_fed_meetings_old_days_do_not_come_back_once_they_are_past(sources, http_mock, fixture_text):
    """#3294: 31 Oct to 1 Nov moves to 8-9 Dec, and on 4 Nov the old days read as a meeting that took place. Then December
    moves out of the year: a day later the page may be half read, after two weeks without it, it is not."""
    old = fixture_text("fomc.htm")
    moved = old.replace("Oct/Nov", "December").replace("31-1", "8-9")
    out = old.replace("<strong>Oct/Nov</strong>", "<strong></strong>")

    def asked(day: str, page: str) -> tuple[list[date], bool]:
        http_mock.routes.insert(0, ("fed.test", page.encode(), 200, {}))
        assert base.run_request({"dataset": ms.NAME, "params": {"as_of": day}}, sleep=lambda s: None)["result"] != "failed"
        short = [r for r in ops.rows("build_issues") if r["kind"] == "page_read_short" and r["resolved_on"] is None]
        return _fed_days(2026)["FOMC_DECISION"], bool(short)

    held = [date(2026, 1, 28), date(2026, 3, 18), date(2026, 4, 29)]
    assert asked("2026-10-01", old) == ([*held, date(2026, 11, 1)], False)
    assert asked("2026-10-02", moved) == ([*held, date(2026, 12, 9)], False)
    assert asked("2026-11-04", moved) == ([*held, date(2026, 12, 9)], False)
    assert asked("2026-11-05", out) == ([*held, date(2026, 12, 9)], True)
    assert asked("2026-11-20", out) == (held, False)


def test_an_spx_value_on_a_day_without_a_session_is_not_served(sources, http_mock):
    """#3011: Cboe's SPX file held Friday's close under Sunday 6 Dec 2026 too. A day before the calendar's table stays,
    and so does VIX's own value on Labor Day."""
    http_mock.routes.insert(0, ("cboe.test/daily/SPX", b"DATE,SPX\n01/02/1990,359.69\n10/23/2026,7000.0\n"
                                                       b"10/25/2026,7000.0\n10/27/2026,7010.0\n", 200, {}))
    http_mock.routes.insert(0, ("cboe.test/daily/VIX_", b"DATE,OPEN,HIGH,LOW,CLOSE\n09/07/2026,17.0,18.0,16.0,17.5\n"
                                                        b"10/27/2026,17.0,18.0,16.0,17.0\n", 200, {}))
    _run()
    assert [r["obs_date"] for r in read.market_series(["SPX"])] == [date(1990, 1, 2), date(2026, 10, 23), date(2026, 10, 27)]
    assert [r["obs_date"] for r in read.market_series(["VIX"])] == [date(2026, 9, 7), date(2026, 10, 27)]


def test_a_new_as_of_with_the_same_values_is_unchanged(sources):
    first = _run()
    later = base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-28"}}, sleep=lambda s: None)
    # Every source fetches again for a new as-of date, except CFTC: it already holds the newest report, and the
    # release schedule is fetched once a week (27 and 28 Oct are one week), and Finnhub's country list once a month.
    # The Department of Labor's page is weekly too, and its two workbooks are held.
    assert later["calls"] == first["calls"] - 2 - 1 - 1 - 3
    assert later["result"] == "unchanged" and later["added"] == later["removed"] == 0


def test_a_contract_added_to_the_cftc_list_makes_a_backfill_ask_the_past_years_again(sources, monkeypatch):
    """#64: a finished year stays finished only for the contracts it was asked for; an empty marker names none."""
    ctx = base.RunContext(run_id="r", dataset=ms.NAME)
    start, end = date(2025, 1, 1), date(2026, 10, 27)
    done = base.raw_root() / "cftc" / "cot" / "2025.done"

    def asked_2025() -> int:
        before = len(sources.requests)
        cftc.backfill(ctx, start, end)
        return sum("2025-01-01" in str(c.url) for c in sources.requests[before:])

    assert asked_2025() == 2, "one request per report"
    assert asked_2025() == 0, "the year is done for every contract"
    base.write_raw(done, b"")
    assert asked_2025() == 2, "a marker of before #64 names no contract"
    monkeypatch.setitem(cftc.CONTRACTS, "disagg", (*cftc.CONTRACTS["disagg"], "999999"))
    assert asked_2025() == 2
    assert asked_2025() == 0


@pytest.mark.parametrize("failing", ["2026-01-01", "2026-10-21"])     # the last year; the newest weeks after it
def test_a_cftc_year_is_done_only_when_it_was_asked_whole_and_the_run_did_not_fail(sources, http_mock, failing):
    ctx = base.RunContext(run_id="r", dataset=ms.NAME)
    folder, end = base.raw_root() / "cftc" / "cot", date(2026, 11, 6)
    cftc.backfill(ctx, date(2025, 11, 1), end)
    assert not (folder / "2025.done").exists(), "January to October were never asked"
    http_mock.routes.insert(0, (failing, b"down", 503, {}))
    with pytest.raises(base.SourceError):
        cftc.backfill(base.RunContext(run_id="r", dataset=ms.NAME, sleep=lambda s: None), date(2025, 1, 1), end)
    assert not (folder / "2025.done").exists(), "a failed run types no file, so the next one must ask again"
    http_mock.routes.pop(0)
    cftc.backfill(ctx, date(2025, 1, 1), end)
    assert (folder / "2025.done").exists()


def test_a_request_that_names_a_source_asks_only_that_source(sources):
    def run(*names):
        return base.run_request({"dataset": ms.NAME, "params": {
            "mode": "backfill", "from": "2025-01-01", "to": "2026-10-27", "names": list(names)}}, sleep=lambda s: None)

    row = run("cftc")
    assert row["result"] == "changed" and "ignored" not in (row["note"] or ""), row
    assert sources.requests and all("cftc.test" in str(c.url) for c in sources.requests) and not sources.yahoo
    assert read.market_series(["cftc:tff:13874A:open_interest_all"]) and not read.market_series(["VIX"])
    calls = len(sources.requests)
    refused = run("nobody")
    assert refused["result"] == "failed" and "NOBODY" in refused["note"] and len(sources.requests) == calls


def test_a_cboe_file_without_its_as_of_close_is_fetched_again_and_the_session_stays_due(sources):
    """The evening pass comes before Cboe adds the close it is for: the next pass fetches Cboe again for the same
    session, so SPX Gamma's 06:30 run finds the close (exit 3 every morning, 11-16 Nov 2026)."""
    assert _run()["next_check_due"] == "2026-10-28"         # the fixtures hold 27 Oct: the next session
    late = {"dataset": ms.NAME, "params": {"as_of": "2026-10-28"}}
    assert base.run_request(late, sleep=lambda s: None)["next_check_due"] == "2026-10-28"
    calls = len(sources.requests)
    again = base.run_request(late, sleep=lambda s: None)
    assert len(sources.requests) - calls == len(cboe.SYMBOLS), "only the Cboe files are fetched again"
    assert again["next_check_due"] == "2026-10-28" and "Cboe SPX to 2026-10-27" in again["note"]


def test_a_run_that_raises_writes_a_failed_check_and_leaves_the_live_file(sources, monkeypatch):
    _run()
    live = serving.live_path("market").read_bytes()
    monkeypatch.setattr(ms.MarketSeries, "check", lambda self, ctx, con: 1 / 0)
    row = base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-27"}}, sleep=lambda s: None)
    assert row["result"] == "failed" and "ZeroDivisionError" in row["note"]
    assert serving.live_path("market").read_bytes() == live


def test_both_datasets_share_the_market_file(sources, http_mock):
    from revenuechaser.rcdata.build import uw_spot_expiry_strike as uw

    from . import uw_fixture
    _run()
    http_mock.add("expiry-strike", uw_fixture.body())
    base.run_request({"dataset": uw.NAME, "params": {"as_of": "2026-10-26"}})
    with serving.open_read("market") as con:
        counts = dict(con.execute("SELECT table_name, estimated_size FROM duckdb_tables()").fetchall())
    assert set(counts) >= {"market_series", "spx_gamma_expiry_strike", "serving_schema_version"}
    assert read.market_series(["VIX"]) and len(read.spx_expiry_strike("2026-10-26")) == 391


def test_b2_an_empty_raw_root_never_swaps_in_an_empty_spx_table(sources, http_mock, monkeypatch, tmp_path):
    """The reviewer's case: the HDD is not mounted (or RC_MARKET_RAW_DIR unset), so a market_series run builds the
    market kind from an empty Parquet tree and would swap in spx_gamma_expiry_strike with 0 rows."""
    from revenuechaser.core import config
    from revenuechaser.rcdata.build import uw_spot_expiry_strike as uw

    from . import uw_fixture
    _run()
    http_mock.add("expiry-strike", uw_fixture.body())
    base.run_request({"dataset": uw.NAME, "params": {"as_of": "2026-10-26"}})
    live = serving.live_path("market").read_bytes()
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "unmounted")
    row = base.run_request({"dataset": ms.NAME, "params": {"as_of": "2026-10-28"}}, sleep=lambda s: None)
    assert row["result"] == "failed" and "spx_gamma_expiry_strike" in row["note"]
    assert serving.live_path("market").read_bytes() == live
    assert len(read.spx_expiry_strike("2026-10-26")) == 391


def test_with_a_raw_disk_marker_set_an_unmounted_disk_is_refused_before_the_fetch(sources, monkeypatch, tmp_path):
    """#292 N-2: the Parquet-root check ran after the fetch had written the tree onto the mount point. With
    ``RC_MARKET_RAW_MARKER`` set, a run whose raw root lacks that file asks nothing and writes nothing."""
    from revenuechaser.core import config
    monkeypatch.setenv(base.RAW_MARKER_ENV, ".rc-raw-disk")
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "unmounted")
    row = _run()
    assert row["result"] == "failed" and "raw disk marker" in row["note"]
    assert sources.requests == [] and not (tmp_path / "unmounted").exists()
    (tmp_path / "unmounted").mkdir()
    (tmp_path / "unmounted" / ".rc-raw-disk").write_text("")
    assert _run()["result"] == "changed"


def test_the_repo_default_raw_root_is_refused_before_the_fetch(sources, monkeypatch, tmp_path):
    """#1557: with ``RC_MARKET_RAW_DIR`` unset the root falls back to ``<repo>/.market_raw``, and a hand-run fetch
    on the server wrote into the live checkout and still answered ``skipped``. The marker of #292 N-2 cannot catch
    that, because it comes from the same environment file. So the fetch gate itself asks for a chosen root: nothing
    is downloaded, and naming the repository path explicitly is still allowed."""
    from revenuechaser.core import config
    monkeypatch.delenv(base.RAW_DIR_ENV, raising=False)
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "checkout" / ".market_raw")
    row = _run()
    assert row["result"] == "failed" and base.RAW_DIR_ENV in row["note"]
    # Not "the folder does not exist": the run writes its own scratch beside the root. What must not exist is raw
    # data in the repository, so the two roots a fetch writes to are what is checked.
    assert sources.requests == [] and not base.raw_root().exists() and not base.parquet_root().exists()
    monkeypatch.setenv(base.RAW_DIR_ENV, str(tmp_path / "checkout" / ".market_raw"))
    assert _run()["result"] == "changed"


def test_b2_a_build_refuses_a_missing_parquet_root(monkeypatch, tmp_path):
    from revenuechaser.core import config
    monkeypatch.setattr(config, "MARKET_RAW_DIR", tmp_path / "nowhere")
    ctx = base.RunContext(run_id="r", dataset=ms.NAME)
    with pytest.raises(base.SourceError, match="Parquet root"):
        base.build_kind(ctx, ms.DATASET)
    assert not serving.live_path("market").exists()


def test_the_cftc_sidecar_names_both_report_urls(sources):
    _run()
    metas = [base.read_raw_json(p) for p in (base.raw_root() / "cftc").rglob("*.meta.json")]
    assert metas and all(m["urls"] == [cftc.TFF_BASE, cftc.DISAGG_BASE] for m in metas)


def test_a_date_past_the_calendar_table_has_no_session_date_and_one_issue(tmp_path):
    from revenuechaser.core.calendar import MARKET_HOLIDAYS
    last = max(MARKET_HOLIDAYS)
    html = (f'<h4>{last + 1} FOMC Meetings</h4><div class="fomc-meeting__month"><strong>January</strong></div>'
            '<div class="fomc-meeting__date">26-27</div>')
    ctx = base.RunContext(run_id="r", dataset=ms.NAME)
    raw = base.raw_root() / "fed" / "fomc" / "2026-10-27.htm"
    ms.save_raw(ctx, raw, html.encode(), date(2026, 10, 27), "https://fed.test")
    ms.DATASET.to_parquet_all(ctx, [raw])
    import duckdb
    part = ms.partition_path(fed, last + 1)
    got = duckdb.connect().execute(f"SELECT DISTINCT session_date FROM read_parquet({base.sql_path(part)})").fetchall()
    assert got == [(None,)]
    issues = [(r["kind"], r["key"]) for r in ops.rows("build_issues")]
    assert issues == [("outside_calendar", "fed")]


def test_g1_the_tff_query_asks_for_futures_only_and_the_disaggregated_one_needs_no_filter(sources):
    _run()
    tff = [r for r in sources.calls("udgc-27he")]
    disagg = [r for r in sources.calls("72hh-3qpy")]
    from urllib.parse import parse_qs
    assert tff and all("futonly_or_combined='FutOnly'" in parse_qs(r.url.query.decode())["$where"][0] for r in tff)
    assert disagg and all("futonly_or_combined" not in parse_qs(r.url.query.decode())["$where"][0] for r in disagg)


def test_g1_a_combined_row_beside_the_futures_only_one_yields_one_series_row():
    """The live TFF answer for 13874A on 2026-10-20 held a FutOnly and a Combined row (open interest 1935470 and
    2814190); both gave the same series id, and the build failed on the key."""
    import json
    row = {"report_date_as_yyyy_mm_dd": "2026-10-20T00:00:00.000", "cftc_contract_market_code": "13874A"}
    doc = json.dumps({"tff": [{**row, "futonly_or_combined": "FutOnly", "open_interest_all": "1935470"},
                              {**row, "futonly_or_combined": "Combined", "open_interest_all": "2814190"}],
                      "disagg": []})
    rows = [r for r in cftc.parse(doc, {}) if r["series_id"] == "cftc:tff:13874A:open_interest_all"]
    assert [r["value"] for r in rows] == [1935470.0]


def test_g4_spx_and_ovx_are_one_column_files_like_vvix():
    for sym in ("SPX", "OVX"):
        rows = cboe.parse(f"DATE,{sym}\n10/27/2026,6812.34\n", {"symbol": sym})
        assert [(r["series_id"], r["value"], r["close"]) for r in rows] == [(sym, 6812.34, None)]


# ── PR 9 (G3): MOVE and wheat for the Sector Rotation map, from Yahoo through yfinance ──

def test_yahoo_base_set_after_import_still_keeps_yfinance_out(monkeypatch):
    """Review S2 (PR 270): ``RC_YAHOO_BASE`` is read when ``_history`` runs, not at import, so a test that sets it
    later is not silently sent to the real Yahoo."""
    import sys
    import types

    import httpx
    asked = []

    class _Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"symbol": "^MOVE", "bars": [["2026-10-27", 1.0, 1.0, 1.0, 1.0]]}

    monkeypatch.setenv("RC_YAHOO_BASE", "http://127.0.0.1:9/yahoo")
    monkeypatch.setattr(httpx, "get", lambda url, **kw: asked.append(url) or _Answer())
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(
        Ticker=lambda *a, **k: pytest.fail("yfinance was asked with RC_YAHOO_BASE set")))
    assert yahoo._history("^MOVE") == [["2026-10-27", 1.0, 1.0, 1.0, 1.0]]
    assert asked == ["http://127.0.0.1:9/yahoo/%5EMOVE.json"]


def test_yahoo_parses_daily_closes_by_the_exchange_day(fixture_text):
    fetched = datetime(2026, 10, 28, 1, 0, tzinfo=timezone.utc).timestamp()       # 27 Oct 21:00 in New York
    rows = yahoo.parse(fixture_text("yahoo_history_MOVE.json"), {"series": "MOVE", "fetched_at": fetched})
    assert [(r["obs_date"], r["value"]) for r in rows] == [
        (date(2026, 10, 22), 91.0), (date(2026, 10, 23), 92.0), (date(2026, 10, 27), 94.0)]   # null close skipped
    assert rows[-1] == {"series_id": "MOVE", "obs_date": date(2026, 10, 27), "value": 94.0, "open": 93.0,
                        "high": 95.0, "low": 92.0, "close": 94.0, "frequency": "daily"}


def test_yahoo_skips_the_bar_of_a_day_whose_session_is_not_over(fixture_text):
    fetched = datetime(2026, 10, 27, 18, 0, tzinfo=timezone.utc).timestamp()      # 27 Oct 14:00 in New York
    rows = yahoo.parse(fixture_text("yahoo_history_MOVE.json"), {"series": "MOVE", "fetched_at": fetched})
    assert [r["obs_date"] for r in rows] == [date(2026, 10, 22), date(2026, 10, 23)]
    assert {r["series_id"] for r in rows} == {"MOVE"}


@pytest.mark.parametrize("series, kept", [("MOVE", ["2026-10-26", "2026-10-27"]), ("AUDJPY", ["2026-10-26"]),
                                          ("WHEATF", ["2026-10-26"]),
                                          ("COPPERF", ["2026-10-26"]), ("GOLDF", ["2026-10-26"])])
def test_yahoo_keeps_no_unfinished_or_later_bar(series, kept):
    """#1820 step 6: at 18:25 New York the currency and the metals still trade, and the next day's bar may be open.
    #3068: wheat's bar of the day is a quote of the next contract near an expiry."""
    import json
    fetched = datetime(2026, 10, 27, 22, 25, tzinfo=timezone.utc).timestamp()     # 27 Oct 18:25 in New York
    doc = json.dumps({"bars": [[f"2026-10-{d}", 1.0, 1.0, 1.0, 1.0] for d in (26, 27, 28)]})
    assert [r["obs_date"].isoformat() for r in yahoo.parse(doc, {"series": series, "fetched_at": fetched})] == kept


def test_yahoo_is_counted_under_yfinance_and_served_by_series(sources):
    """Yahoo's chart endpoint refuses the builder's User-Agent and answers ``range=max`` monthly (measured
    29 Oct 2026), so the series come through the yfinance library, counted under its provider and day cap."""
    _run()
    assert sources.yahoo == list(yahoo.SYMBOLS.values())
    assert "yfinance" in ms.DATASET.providers and "yahoo" not in ms.DATASET.providers
    assert ops.calls_today("yfinance") == len(yahoo.SYMBOLS)
    rows = {r["series_id"]: r for r in read.market_series(["MOVE", "WHEATF"]) if r["obs_date"] == date(2026, 10, 27)}
    assert rows["MOVE"]["source"] == rows["WHEATF"]["source"] == "yahoo" and rows["MOVE"]["value"] == 94.0


def test_yahoo_down_is_an_issue_and_the_other_sources_still_build(sources, monkeypatch):
    def refused(symbol):
        raise RuntimeError("Too Many Requests")
    monkeypatch.setattr(yahoo, "_history", refused)
    row = _run()
    assert row["result"] == "changed" and "yahoo" in (row["note"] or "")
    assert not read.market_series(["MOVE"]) and read.market_series(["VIX"])


# ── Finnhub's country risk premiums (#1859): invented answers, never the source's own numbers ──

def _crp(code: str) -> list[tuple]:
    return [(r["obs_date"], r["value"], r["source"], r["frequency"]) for r in read.market_series([f"CRP_{code}"])]


@pytest.fixture
def country(sources):
    return sources


def _on(day: str):
    return base.run_request({"dataset": ms.NAME, "params": {"as_of": day}}, sleep=lambda s: None)


def test_a_country_premium_is_served_as_a_fraction_on_the_day_it_was_fetched(country):
    _run()
    assert _crp("GB") == [(date(2026, 10, 27), 0.009, "finnhub", "monthly")]     # 0.9 per cent, not 0.9
    assert _crp("US") == [(date(2026, 10, 27), 0.0, "finnhub", "monthly")] and _crp("BR")[0][1] == 0.045
    assert not [r for r in ops.rows("build_issues") if r["key"].startswith("finnhub")]


def test_the_country_list_is_asked_once_a_month_and_every_snapshot_stays(country):
    _run()
    _on("2026-11-25")                                    # 29 days on: not due
    assert len(country.calls("finnhub.test")) == 1
    country.routes.insert(0, ("finnhub.test/api/v1/country", json.dumps(_countries(GB=1.2)).encode(), 200, {}))
    _on("2026-11-27")                                    # 31 days on
    assert len(country.calls("finnhub.test")) == 2
    assert [(d, v) for d, v, _, _ in _crp("GB")] == [(date(2026, 10, 27), 0.009), (date(2026, 11, 27), 0.012)]


@pytest.mark.parametrize("answer, word", [
    (_countries(GB=None), "GB"),                         # an anchor without a premium
    ([c for c in _countries() if c["code2"] != "IN"], "IN"),
    (_countries(US=0.4), "US"),                          # a list that does not rest on a US premium of 0
    ({"error": "no"}, "lacks"),
])
def test_an_answer_that_is_not_whole_stores_nothing_and_the_other_sources_build(country, answer, word):
    country.routes.insert(0, ("finnhub.test/api/v1/country", json.dumps(answer).encode(), 200, {}))
    row = _run()
    assert row["result"] == "changed" and "finnhub" in (row["note"] or "") and read.market_series(["VIX"])
    assert not _crp("CA") and not finnhub_country._snapshots()
    issue = [r for r in ops.rows("build_issues") if r["key"] == "finnhub"]
    assert [r["kind"] for r in issue] == ["source_failed"] and word in issue[0]["detail"]


def test_a_cut_answer_does_not_replace_the_snapshot_before_it(country):
    wide = _countries(**{f"X{chr(65 + i)}": 2.0 for i in range(20)})
    country.routes.insert(0, ("finnhub.test/api/v1/country", json.dumps(wide).encode(), 200, {}))
    _run()
    country.routes.insert(0, ("finnhub.test/api/v1/country", json.dumps(_countries()).encode(), 200, {}))
    row = _on("2026-11-27")                              # 9 of the 29 countries of the snapshot before
    assert "finnhub" in (row["note"] or "") and [d for d, *_ in _crp("XA")] == [date(2026, 10, 27)]
    assert [d for d, *_ in _crp("GB")] == [date(2026, 10, 27)]


def test_a_row_that_does_not_add_up_or_is_met_twice_is_left_out_and_named(country):
    body = _countries(FR=0.7, IT=2.0, ES=1.5)
    next(c for c in body if c["code2"] == "IT")["equityRiskPremium"] = 9.9      # not the US total plus its premium
    body += [{"code2": "ES", "countryRiskPremium": 1.6, "equityRiskPremium": 7.1},
             {"code2": "ZZ", "countryRiskPremium": None, "equityRiskPremium": None},   # no premium: not a bad row
             {"code2": "PT", "countryRiskPremium": 60.0, "equityRiskPremium": 65.5}]
    kept, dropped = finnhub_country.rows_of(body)
    assert kept["FR"] == 0.007 and dropped == ["ES", "IT", "PT"] and "ZZ" not in kept
    country.routes.insert(0, ("finnhub.test/api/v1/country", json.dumps(body).encode(), 200, {}))
    _run()
    assert _crp("FR") and not _crp("IT") and not _crp("ES")
    issue = [r for r in ops.rows("build_issues") if r["kind"] == "bad_row"]
    assert len(issue) == 1 and "ES, IT, PT" in issue[0]["detail"]


@pytest.mark.parametrize("status", [429, 401])
def test_a_finnhub_stop_is_this_sources_issue_and_the_others_build(country, status):
    country.routes.insert(0, ("finnhub.test/api/v1/country", b"{}", status, {}))
    row = _run()
    assert row["result"] == "changed" and "finnhub" in (row["note"] or "") and read.market_series(["VIX"])


def test_without_a_finnhub_key_the_list_is_not_asked_and_the_rest_build(country, monkeypatch):
    monkeypatch.setenv("FINNHUB_API_KEY", "")
    row = _run()
    assert row["result"] == "changed" and country.calls("finnhub.test") == []
    assert [r["kind"] for r in ops.rows("build_issues") if r["key"] == "finnhub"] == ["missing_key"]
