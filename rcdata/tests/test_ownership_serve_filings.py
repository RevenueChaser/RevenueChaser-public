"""``ownership/serve`` over the filings themselves: VALUE still reported in thousands after 2023 found from the 13F's
own prices, the quarters served, a share count above the cover total, each filer's style and the filer families.
Exits, starts, stops, successions, the investor types and the ``short_interest`` bridge are
``test_ownership_serve_flows.py`` (split for time, #1552).

Each of these builds its own small world instead of the shared one (``ownership_serve_world.store``, 13-25 s a test),
which is why they are a file of their own (#1153).
"""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from revenuechaser.core.providers import sec_edgar
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import sec, sec13f, serve

from . import ownership_fixture as ox
from .ownership_serve_world import (
    PRICES, Q2, Q3, _book, _book_day, _f, _h, _issues, _serve, _served, _thirteen_f
)  # noqa: F401 (the shared world: its helpers and the fixtures a test asks for by name)


def test_a_filers_value_off_by_1000_is_rescaled_once_its_prices_agree(monkeypatch, http_mock):
    """Real data, 2026-10-28: 332 of 8,848 filers of Q2 2026 still report thousands, one reports x1000 too high."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    filers = [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 5)]
    filers.append(_f("0002000005-26-000005", 2000005, "2026-10-27", _book(scale=0.001)))       # thousands
    filers.append(_f("0002000006-26-000006", 2000006, "2026-10-27", _book(scale=0.001, names=3)))  # too few names
    filers.append(_f("0002000007-26-000007", 2000007, "2026-10-27", _book(scale=1000)))        # x1000 too high
    e.add_day("2026-10-27", filers)
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    row = _serve()
    assert _served("SELECT cik, names, value_factor FROM sec13f_filer_period WHERE value_factor <> 1 ORDER BY cik") == [
        ("2000005", 6, 1000.0), ("2000007", 6, 0.001)]
    # The filer with too few names for the median test has its lines read at the consensus price instead (#780).
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 7,)]
    assert "2 filer-quarters' VALUE off by a factor of 1,000 against the 13F's own prices: rescaled" in row["note"]
    # Review S2: the largest money change the store makes is on the issues board, one row per filer and quarter.
    issues = _issues()
    assert issues[("value_rescaled", "2000005|2026-09-30")] == (
        "MANAGER 2000005, 2026-09-30: VALUE read in thousands (median ratio 0.001 to the 13F's own prices over 6 "
        "names): $122 read as $122,300")
    assert issues[("value_rescaled", "2000007|2026-09-30")] == (
        "MANAGER 2000007, 2026-09-30: VALUE read as 1,000 times too high (median ratio 1000 to the 13F's own prices "
        "over 6 names): $122,300,000 read as $122,300")
    assert not any(k == "value_rescaled" and key.startswith("2000006") for k, key in issues)


def test_a_filer_writing_dollars_before_the_rule_change_is_read_in_dollars(monkeypatch, http_mock):
    """#780: before 2023-01-03 the rule said thousands (``value_scale`` 1,000), but some filers wrote dollars. The
    1,000 test ran only on filings made after the change, so their value went in 1,000 times too high and the
    pre-2023 quarters' totals with it (AAPL's implied price 6-41 times its close on the live store)."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    filers = [_f(f"000200000{i}-22-00000{i}", 2000000 + i, "2022-08-10", _book(scale=0.001), period="06-30-2022")
              for i in range(1, 5)]                                                            # thousands, as ruled
    filers.append(_f("0002000005-22-000005", 2000005, "2022-08-10", _book(), period="06-30-2022"))   # dollars
    e.add_day("2022-08-10", filers)
    e.install(http_mock)
    _thirteen_f(as_of="2022-08-11")
    _serve()
    assert _served("SELECT cik, period, value_factor FROM sec13f_filer_period WHERE value_factor <> 1") == [
        ("2000005", date(2022, 6, 30), 0.001)]
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 5,)]


def test_a_filer_off_by_a_million_is_rescaled_too(monkeypatch, http_mock):
    """#780, live 12 Nov 2026: Palisades (2014 Q2) and SPX Equities (2018 Q2) sat at a median ratio of 1,000,000,
    outside the 1,000 band, and alone carried $56T and $147T."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    _book_day(http_mock, {"2026-10-27": [(1.0, "09-30-2026")] * 4 + [(1_000_000.0, "09-30-2026")]})
    row = _serve()
    assert _served("SELECT cik, value_factor FROM sec13f_filer_period WHERE value_factor <> 1") == [
        ("2000005", 0.000001)]
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 5,)]
    assert _issues()[("value_rescaled", "2000005|2026-09-30")].startswith(
        "MANAGER 2000005, 2026-09-30: VALUE read as 1,000,000 times too high")
    assert "1 filer-quarters' VALUE off" in row["note"]


def test_a_quarters_consensus_price_1000_times_off_both_neighbours_is_moved_back(monkeypatch, http_mock):
    """#780, live 2022 Q3: most holders already wrote dollars while their filings were read in thousands, so the
    median price was 1,000 times too high and a filer writing thousands as ruled (Sanders Capital, $36B) was rescaled
    to $36T. The quarters beside it set the price right; then the dollar writers are the ones rescaled."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    thousands, dollars = 0.001, 1.0
    _book_day(http_mock, {
        "2022-08-10": [(thousands, "06-30-2022")] * 5,
        "2022-11-10": [(dollars, "09-30-2022")] * 3 + [(thousands, "09-30-2022")] * 2,
        "2023-02-10": [(dollars, "12-31-2022")] * 5})
    row = _serve()
    q3 = date(2022, 9, 30)
    assert _served("SELECT cik, value_factor FROM sec13f_filer_period WHERE period = ? ORDER BY cik", q3) == [
        ("2000006", 0.001), ("2000007", 0.001), ("2000008", 0.001), ("2000009", 1.0), ("2000010", 1.0)]
    assert _served("SELECT period, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' ORDER BY period") == [
        (date(2022, 6, 30), 200_000.0), (q3, 200_000.0), (date(2022, 12, 31), 200_000.0)]
    assert "6 consensus prices 1,000 times off the quarters beside them: moved back" in row["note"]


def test_one_holding_far_from_its_price_in_a_clean_filer_is_read_at_that_price(monkeypatch, http_mock):
    """#780, live 2018 Q3: SPX Equities' median ratio was 1.02, but a few of its lines put $258T on the quarter."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    filers = [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 5)]
    odd = _book()
    odd[0] = _h("ISSUER 594918104", "594918104", 40_000 * 10_000.0, 100)              # MSFT line x10,000
    filers.append(_f("0002000005-26-000005", 2000005, "2026-10-27", odd))
    e.add_day("2026-10-27", filers)
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    row = _serve()
    assert _served("SELECT value_factor FROM sec13f_filer_period WHERE cik = '2000005'") == [(1.0,)]
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 5,)]
    assert _issues()[("value_row_replaced", "2000005|2026-09-30|594918104")] == (
        "MANAGER 2000005, 2026-09-30, 594918104: $400,000,000 read at the 13F's own price, $40,000")
    assert "1 holdings 300 times or more from the 13F's own price: read at that price" in row["note"]


def test_a_quarter_whose_deadline_passed_before_the_first_13f_day_is_not_served(monkeypatch, http_mock):
    """Real data, 2026-10-28: 852 filings of 135 filers in the sets from 2025 report quarters back to 2001, filed
    late; only those late filers of such a quarter are stored, so its breadth and totals would mislead."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [_f("0002000001-26-000001", 2000001, "2026-10-27", _book()),
                             _f("0002000002-26-000002", 2000002, "2026-10-27", _book(), period="09-30-2001")])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")       # the walk's first day is 2026-10-25, the first holdings report 2026-10-27
    row = _serve()
    assert _served("SELECT DISTINCT period FROM sec13f_ticker_period") == [(Q3,)]
    assert _served("SELECT period, filers FROM sec13f_periods") == [(Q3, 1)]
    assert _served(f"SELECT count(*) FROM {sec13f.TABLE} WHERE period = '2001-09-30'") == [(1,)]     # kept, raw
    assert ("1 filings of 1 quarters whose filing deadline passed before the first 13F day (2026-10-27) left out"
            in row["note"])


def test_a_new_holdings_report_without_the_a_suffix_adds_to_the_quarter(monkeypatch, http_mock):
    """Real data (01jun2025-31aug2025): one 13F-HR of 9,501 carries AMENDMENTTYPE NEW HOLDINGS without the /A. It
    adds to the filer's report for the quarter, as a 13F-HR/A of that type does; read as a new report it replaced
    the quarter with its few names and made every other position an exit."""
    monkeypatch.setattr(sec_edgar, "SEC_WWW_BASE", "https://sec.test")
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    name = "01sep2026-30nov2026_form13f.zip"
    href = f"/files/structureddata/data/form-13f-data-sets/{name}"
    http_mock.add(ox.SETS_PAGE_PATH, ox.sets_page([href]))
    http_mock.add(href, ox.f13_set([
        ox.set_filing("0004000001-26-000001", 4000001, "14-OCT-2026", [
            _h("MICROSOFT CORP", "594918104", 400_000, 1000), _h("APPLE INC", "037833100", 23_000, 100)],
            period="30-SEP-2026"),
        ox.set_filing("0004000001-26-000002", 4000001, "20-OCT-2026", [_h("GAMESTOP CORP", "36467W109", 2_500, 100)],
                      period="30-SEP-2026", form="13F-HR", amendment_type="NEW HOLDINGS", amendment_no="1",
                      is_amendment="Y")]))
    ox.Edgar().install(http_mock)
    _thirteen_f(mode="backfill", **{"from": "2026-09-01", "to": "2026-10-27"})
    _serve()
    assert _served(f"SELECT form, is_amendment, amendment_type FROM {sec13f.TABLE} ORDER BY filed") == [
        ("13F-HR", False, None), ("13F-HR", False, "NEW HOLDINGS")]
    assert _served("SELECT ticker, shares, holders FROM sec13f_ticker_period WHERE period = ? ORDER BY ticker",
                   Q3) == [("AAPL", 100.0, 1), ("GME", 100.0, 1), ("MSFT", 1000.0, 1)]
    assert _served("SELECT filings, cusips FROM sec13f_filer_period") == [(2, 3)]


def test_a_period_that_is_not_a_quarter_end_is_read_as_its_calendar_quarter(monkeypatch, http_mock):
    """13F review B2 (2026-10-30): a filer that writes 09-29 or 10-01 for the September quarter (review S1: the
    nearest quarter end, not the quarter the day falls in) is one of that quarter's filers, not a quarter of its own (where it was the only filer, breadth 100 %, and its other quarters never
    paired with it: a new holder every quarter). The filing keeps the period as written."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-14", [_f("0005000002-26-000001", 5000002, "2026-08-14",
                                [_h("MICROSOFT CORP", "594918104", 40_000, 100)], period="06-30-2026")])
    e.add_day("2026-10-27", [
        _f("0005000001-26-000011", 5000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)]),
        _f("0005000002-26-000012", 5000002, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 48_000, 120)],
           period="09-29-2026"),
        _f("0005000003-26-000013", 5000003, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 4_000, 10)],
           period="10-01-2026")])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    _serve()
    assert _served(f"SELECT period FROM {sec13f.TABLE} WHERE accession = '0005000002-26-000012'") == [
        (date(2026, 9, 29),)]
    assert _served("SELECT period, filers FROM sec13f_periods ORDER BY period") == [(Q2, 1), (Q3, 3)]
    # #732: the two filers with no report in the June quarter started filing; they are not new holders.
    assert _served("SELECT period, shares, holders, new_holders, exited_holders, started_filers, breadth, filers "
                   "FROM sec13f_ticker_period WHERE ticker = 'MSFT' ORDER BY period") == [
        (Q2, 100.0, 1, None, None, None, 100.0, 1), (Q3, 1130.0, 3, 0, 0, 2, 100.0, 3)]
    assert _served("SELECT period, cusips FROM sec13f_filer_period WHERE cik = '5000002' ORDER BY period") == [
        (Q2, 1), (Q3, 1)]


def test_no_spine_names_nothing_and_is_one_issue():
    base.parquet_root().mkdir(parents=True, exist_ok=True)
    row = _serve()
    assert row["result"] == "unchanged" and row["rows"] == 0
    assert ("spine_missing", "spine") in _issues()
    with serving.open_read("ownership") as con:
        assert con.execute("SELECT count(*) FROM sec13f_totals").fetchone() == (0,)


def test_nothing_built_yet_is_no_rows_from_any_ownership_reader():
    assert read.holders_13f() == [] and read.periods_13f() == [] and read.finra_short_interest(["MSFT"]) == []
    assert read.shortable() == [] and read.threshold_list() == [] and read.fails_to_deliver(["MSFT"]) == []
    assert read.insider_transactions(["MSFT"]) == [] and read.beneficial_ownership(["MSFT"]) == []


def test_a_filer_ten_times_too_high_is_rescaled_down_and_one_ten_times_too_low_is_not(monkeypatch, http_mock):
    """#934, live v4: ALPS 2015 Q3 and Thornburg 2025 Q1 sat at a median ratio of exactly 10, outside the 1,000 band.
    Only down: a ratio of 1/10 can be share counts ten times too high, which a larger VALUE would make worse."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    _book_day(http_mock, {"2026-10-27": [(1.0, "09-30-2026")] * 4 + [(10.0, "09-30-2026"), (0.1, "09-30-2026")]})
    _serve()
    assert _served("SELECT cik, value_factor FROM sec13f_filer_period WHERE value_factor <> 1") == [("2000005", 0.1)]
    issues = _issues()
    assert issues[("value_rescaled", "2000005|2026-09-30")].startswith(
        "MANAGER 2000005, 2026-09-30: VALUE read as 10 times too high")
    # Q14 (avo, 16 Nov 2026): the one left as filed is listed, not changed.
    assert issues[("value_suspect", "2000006|2026-09-30")].startswith(
        "MANAGER 2000006, 2026-09-30: VALUE per share at 0.1 times the 13F's own prices over 6 names, left as filed")
    assert not any(k == "value_suspect" and key.startswith("2000005") for k, key in issues)


def test_a_filer_whose_lines_disagree_is_not_ten_times_too_high_2959(monkeypatch, http_mock):
    """#2959, live GFS Advisors 2026 Q2: the filing has its dollars beside the wrong names, so the middle of its prices lay
    about ten times off and all of it was read at a tenth. Filer 5's six lines are 1, 4, 7, 11, 40 and 200 times too
    high, filer 6's ten times but for one: 6 keeps its factor, and 5 is counted as filed. 7 keeps its factor too: its
    every line is 7.8 times too high, so the lines agree with each other, if not with the step."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()

    def off(*times):
        return [_h(h["issuer"], h["cusip"], h["value"] * n, h["shares"]) for h, n in zip(_book(), times)]
    lines = {**dict.fromkeys(range(1, 5), _book()), 5: off(1, 4, 7, 11, 40, 200), 6: off(10, 10, 10, 10, 10, 1),
             7: off(*[7.8] * 6)}
    e.add_day("2026-10-27", [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", x) for i, x in lines.items()])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT cik, value_factor FROM sec13f_filer_period WHERE cik >= '2000005' ORDER BY 1") == [
        ("2000005", 1.0), ("2000006", 0.1), ("2000007", 0.1)]
    (value,), = _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'")
    assert value == pytest.approx(6 * 40_000.0 + 31_200)


def test_one_filers_many_lines_do_not_set_the_price(monkeypatch, http_mock):
    """#3128, live FLQM 2025 Q2: one filer wrote 170 of 350 lines in thousands, the median line fell by 1,000 and the
    right filings were read at that price ($1.3bn became $1.3m). Here filer 4 writes four of the seven MSFT lines: the
    price stays the three others', and its own lines are the ones read again."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    low = [_h("ISSUER 594918104", "594918104", 40, 100)] * 4
    e.add_day("2026-10-27", [
        *(_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 4)),
        _f("0002000004-26-000004", 2000004, "2026-10-27", [*low, *_book()[1:]])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(700.0, 280_000.0)]
    assert _served("SELECT count(*) FROM sec13f_filer_period WHERE value_factor <> 1") == [(0,)]
    assert {key.split("|")[0] for k, key in _issues() if k == "value_row_replaced"} == {"2000004"}


def test_a_price_most_filers_do_not_have_corrects_nothing_unless_a_quarter_beside_it_has_it(monkeypatch, http_mock):
    """#3128, outside read of 28 Dec 2026. A NOTE: two filers write $25 and two 1,000 times that, in both quarters. Half
    is not most, and a quarter whose price is as doubtful confirms nothing: the two right lines were read at the price in
    between. ODD NOW and ODD THEN have five prices in one quarter and in the other the $25 that all write: the line
    1,000 times over it is read at $25 (Freestone's SPY puts, 2018 Q2), by the quarter before and by the one after."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    note = {1: 2_500, 2: 2_500, 3: 2_500_000, 4: 2_500_000}
    odd = {1: 500, 2: 600, 3: 2_500, 4: 10_000, 5: 2_500_000}

    def day(first, when, period, now, then):
        e.add_day(when, [_f(f"000200000{i}-26-{first + i:06d}", 2000000 + i, when, [
            *_book(), _h("ODD NOW", "888888888", now[i], 100), _h("ODD THEN", "777777777", then[i], 100),
            *([_h("A NOTE", "999999999", note[i], 100)] if i in note else [])], period=period) for i in range(1, 6)])
    even = dict.fromkeys(range(1, 6), 2_500)
    day(0, "2026-08-10", "06-30-2026", even, odd)
    day(10, "2026-10-27", "09-30-2026", odd, even)
    e.install(http_mock)
    for when in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": when, "to": when})
    _serve()
    odd_total = 500.0 + 600 + 2_500 + 10_000 + 2_500
    assert _served("SELECT period, cusip, value FROM sec13f_cusip_map WHERE cusip IN ('777777777', '888888888', "
                   "'999999999') ORDER BY ALL") == [
        (Q2, "777777777", odd_total), (Q2, "888888888", 12_500.0), (Q2, "999999999", 5_005_000.0),
        (Q3, "777777777", 12_500.0), (Q3, "888888888", odd_total), (Q3, "999999999", 5_005_000.0)]
    assert {key for k, key in _issues() if k.endswith("_row_replaced")} == {
        "2000005|2026-06-30|777777777", "2000005|2026-09-30|888888888"}


def test_a_holding_whose_share_count_is_wrong_is_not_read_above_its_filings_cover_total(monkeypatch, http_mock):
    """#932, live v4: one MassMutual line of 2017 Q3 carried 836 trillion shares at a filed $15.8B; read at the 13F's
    own price it became $15,848T, the whole quarter's total. The filing's own cover total caps the replacement."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    filers = [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 5)]
    odd = _book()
    odd[0] = _h("ISSUER 594918104", "594918104", 40_000, 100 * 1_000_000_000)          # MSFT shares x1e9
    filers.append(_f("0002000005-26-000005", 2000005, "2026-10-27", odd))
    e.add_day("2026-10-27", filers)
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 5,)]
    assert not any(k == "value_row_replaced" for k, _ in _issues())


def test_a_share_count_is_corrected_only_where_it_is_proven_wrong(monkeypatch, http_mock):
    """#2850, live: BAC-PL 2021 Q4 at 1,000 times its shares made $79M read as $79B. Filer 5 holds more MSFT than all
    the others together at $400 (Russell's BAC-PL); its GME too, but for less than the limit; its BF-B is 1,160 times
    off, no error of units (Squarepoint's BRK-A 2022 Q3), and its small second line goes with the large one. Filer 6
    has three swapped lines and a fourth at another day's price (Wealth Quarterback 2019 Q4). Filer 7's MSFT is 1,000
    times off, as units are, and no more than the others hold; its BF-B is 1,450 times off, but small. Of the note's
    two lines of $10M, held by too few to compare, filer 5's is 1,250 times off and its VALUE stands; so does filer 7's,
    1,000 times off, since at its price the line is worth more than all filer 7 reports (#2959)."""
    monkeypatch.setattr(serve, "AGREE_HOLDERS", 4)
    monkeypatch.setattr(serve, "DOUBT_USD", 5e6)
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    msft, aapl, brk, bfa, bfb, gme = "594918104", "037833100", "084670702", "115637100", "115637209", "36467W109"
    note = "888888888"
    more = {"G29183103": 300.0, "422806109": 200.0, "422806208": 160.0, "999999999": 90.0}    # keep the medians clean

    def filing(i, n, odd):
        lines = [_h(f"ISSUER {c}", c, *odd.get(c, (px * n, n))) for c, px in {**PRICES, **more}.items()]
        lines += [_h("ISSUER 115637209", bfb, 4, 80)] * (i == 5)
        few = {1: (5_000, 100), 2: (5_000, 100), 3: (5_000, 100), 5: (8_000, 200_000), 7: (10_000, 200_000)}
        lines += [_h("A NOTE", note, *few[i])] if i in few else []
        return _f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", lines)

    e.add_day("2026-10-27", [filing(i, 100, {}) for i in range(1, 5)] + [
        filing(5, 100, {msft: (40_000, 100_000), gme: (2_500, 100_000), bfb: (5_800, 116_000)}),
        filing(6, 100, {msft: (100, 40_000), aapl: (100, 23_000), brk: (100, 45_000),
                         gme: (900, 27_000)}),
        filing(7, 100, {msft: (140, 350), bfb: (4, 100)})])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    row = _serve()
    assert _served("SELECT count(*) FROM sec13f_filer_period WHERE value_factor <> 1") == [(0,)]
    got = {c: v for c, v in _served("SELECT cusip, value FROM sec13f_cusip_map")}
    assert got[msft] == 40_000 * 6 + 350 * 400 and got[aapl] == 23_000 * 7 and got[brk] == 45_000 * 7
    assert got[note] == 5_000 * 3 + 8_000 + 10_000
    assert got[gme] == 2_500 * 5 + 27_000 + 100_000 * 25 and got[bfa] == 6_000 * 7 and got[bfb] == 5_800 * 7 + 4
    assert _served("SELECT shares FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(950.0,)]
    issues = _issues()
    named = {(kind, f"{key[6]} {key.split('|')[2]}") for kind, key in issues
             if kind in ("share_row_replaced", "value_row_replaced")}
    assert {k for kind, k in named if kind == "share_row_replaced"} == {
        f"5 {msft}", f"5 {bfb}", f"5 {note}", f"7 {note}", f"6 {msft}", f"6 {aapl}", f"6 {brk}", f"6 {gme}"}
    assert issues[("share_row_replaced", f"2000005|2026-09-30|{msft}")] == (
        f"MANAGER 2000005, 2026-09-30, {msft}: 100,000 shares read as 100 ($40,000)")
    assert {k for kind, k in named if kind == "value_row_replaced"} == {
        f"5 {gme}", f"7 {msft}", f"7 {bfb}"}
    assert "9 holdings whose share count was wrong by 300 times or more" in row["note"]
    # #3167: what a screen marks. Filer 5's two BF-B lines are one row; the note has no ticker.
    fixed = {(r["cik"][-1], r["ticker"]): (r["how"], r["shares"], r["value"], r["filed_shares"], r["filed_value"])
             for r in read.corrected_13f()}
    assert fixed[("6", "MSFT")] == ("swapped", 100.0, 40_000.0, 40_000.0, 100.0)
    assert fixed[("5", "MSFT")] == ("shares", 100.0, 40_000.0, 100_000.0, 40_000.0)
    assert fixed[("7", "MSFT")] == ("value", 350.0, 140_000.0, 350.0, 140.0)
    assert fixed[("5", "BF-B")] == ("shares", pytest.approx(100 + 4 / 58), 5_804.0, 116_080.0, 5_804.0)
    assert len(fixed) == 9


def test_the_quarters_around_it_say_whether_the_count_or_the_value_is_wrong(monkeypatch, http_mock):
    """#2850: filer 5 held 100 MSFT and now writes 100,000 at the old value (Mizuho's ON, 2026 Q3); filer 6 holds
    100,000 in both quarters and writes the second value in thousands (Stonepine's RADX): its shares stay. Filer 4 wrote
    100,000 in the first quarter and 100 in the second. The note's other holders wrote 1,000 times its price in the first
    quarter: filer 5's line agrees with the second one's price and stays (NISA's bond fund, 2022 Q3)."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()

    def day(first, when, period, odd):
        filers = []
        for i in range(1, 7):
            book = _book()
            if i in odd:
                book[0] = _h("ISSUER 594918104", "594918104", *odd[i])
            if i in (1, 2, 3, 5):
                book.append(_h("A NOTE", "999999999", 2_500 * (1 if first or i == 5 else 1_000), 100))
            if i == 5 and not first:
                book.append(_h("A NOTE", "999999999", -5_000, 1))          # a negative VALUE has no logarithm
            filers.append(_f(f"000200000{i}-26-{first + i:06d}", 2000000 + i, when, book, period=period))
        e.add_day(when, filers)
    day(0, "2026-08-10", "06-30-2026", {4: (40_000, 100_000), 6: (40_000_000, 100_000)})
    day(10, "2026-10-27", "09-30-2026", {5: (40_000, 100_000), 6: (40_000, 100_000)})
    e.install(http_mock)
    for when in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": when, "to": when})
    _serve()
    assert _served("SELECT period, shares, value, buy_flow, sell_flow FROM sec13f_ticker_period WHERE ticker = 'MSFT' "
                   "ORDER BY period") == [(Q2, 100_500.0, 40_200_000.0, None, None),
                                          (Q3, 100_500.0, 40_200_000.0, 0.0, 0.0)]
    assert {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")} == {
        ("share_row_replaced", "2000004"), ("share_row_replaced", "2000005"), ("value_row_replaced", "2000006")}


def test_a_repeated_report_counts_once_and_a_confidential_one_is_no_sale(monkeypatch, http_mock):
    """#2957, live JPMorgan 2025 Q3: filer 5's NEW HOLDINGS amendment is its whole report again with one count changed
    and a name added. Filer 6's repeats one line only and adds nothing; filer 7's adds a name and half of its two lines
    are repeats, but not of most of the report, so both count. #2958, live Norges Bank 2026 Q3: filer 4's report is one
    line of the six its cover counts, the rest confidential: it sold nothing. Filer 3 left out one of six: it reported,
    so its missing MSFT is an exit."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    msft, aapl, gme, heico = "594918104", "037833100", "36467W109", "422806109"
    e.add_day("2026-08-10", [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-08-10", _book(), period="06-30-2026")
                             for i in range(1, 8)])

    def more(i, n, holdings):
        return _f(f"000200000{i}-26-00001{n}", 2000000 + i, "2026-10-27", holdings, form="13F-HR/A",
                  amendment_type="NEW HOLDINGS", amendment_no=1)
    again = [_h("ISSUER GME", gme, 5_000, 200) if h["cusip"] == gme else h for h in _book()]
    e.add_day("2026-10-27", [
        *(_f(f"000200000{i}-26-00001{i}", 2000000 + i, "2026-10-27", _book()) for i in (1, 2, 5, 6, 7)),
        _f("0002000003-26-000013", 2000003, "2026-10-27", _book()[1:], confidential=True, entries=6),
        _f("0002000004-26-000014", 2000004, "2026-10-27", [_h("CONFIDENTIAL", "000000000", 0, 0)], confidential=True,
           entries=6),
        more(5, 8, [*again, _h("HEICO CORP", heico, 20_000, 100)]),
        more(6, 9, [_h("ISSUER AAPL", aapl, 23_000, 100)]),
        more(7, 0, [_h("ISSUER AAPL", aapl, 23_000, 100), _h("HEICO CORP", heico, 20_000, 100)])])
    e.install(http_mock)
    for when in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": when, "to": when})
    _serve("2026-11-20", allow_shrink=True)                       # filer 4 has no names left to read a style from
    got = {c: v for c, v in _served("SELECT cusip, value FROM sec13f_cusip_map WHERE period = ?", Q3)}
    assert got[msft] == 40_000 * 5 and got[gme] == 2_500 * 5 + 5_000 and got[heico] == 20_000 * 2
    assert got[aapl] == 23_000 * 7
    assert _served("SELECT exited_holders, exited_no_filing, sell_flow, stopped_shares FROM sec13f_ticker_period "
                   "WHERE ticker = 'MSFT' AND period = ?", Q3) == [(1, 1, 100.0, 100.0)]
    assert _served("SELECT cik, kind, shares FROM sec13f_filer_breaks WHERE ticker = 'MSFT' AND period = ?", Q3) == [
        ("2000004", "stopped", 100.0)]


def test_a_report_given_again_with_other_counts_counts_once(monkeypatch, http_mock):
    """#3327, live Mizuho 2024 Q3: filer 5's NEW HOLDINGS amendment names its whole report again with other counts and
    nearly the same total, so it replaces the report. Filer 6's has the same names at a tenth of the total: more shares
    of the same companies, so both count."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()

    def again(i, tenths):
        return _f(f"000200000{i}-26-000011", 2000000 + i, "2026-10-27",
                  [_h(h["issuer"], h["cusip"], h["value"] * tenths / 10, h["shares"] * tenths / 10) for h in _book()],
                  form="13F-HR/A", amendment_type="NEW HOLDINGS", amendment_no=1)
    e.add_day("2026-10-27", [*(_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book())
                               for i in range(1, 7)), again(5, 11), again(6, 1)])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [
        (4 * 100.0 + 110 + 100 + 10, 400.0 * (4 * 100 + 110 + 100 + 10))]


def test_shares_given_again_count_once_beside_the_options_of_the_first_report_3327(monkeypatch, http_mock):
    """#3327, second box: filer 5's amendment gives its shares again with other counts and not its put, which is a third of
    the report. Both reports counted whole, so its shares stood twice; now the shares are the amendment's, 110 of MSFT,
    and the put stays. Filer 6's amendment has a tenth of each count: shares of another account, so both count."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    put = _h("ISSUER 594918104", "594918104", 60_000, 150, put_call="Put")

    def again(i, tenths):
        return _f(f"000200000{i}-26-000011", 2000000 + i, "2026-10-27",
                  [_h(h["issuer"], h["cusip"], h["value"] * tenths / 10, h["shares"] * tenths / 10) for h in _book()],
                  form="13F-HR/A", amendment_type="NEW HOLDINGS", amendment_no=1)
    e.add_day("2026-10-27", [*(_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27",
                                  [*_book(), *[put] * (i > 4)]) for i in range(1, 7)), again(5, 11), again(6, 1)])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [
        (4 * 100.0 + 110 + 100 + 10, 400.0 * (4 * 100 + 110 + 100 + 10))]
    assert _served("SELECT put_call, filers, shares, value FROM sec13f_option_exposure WHERE ticker = 'MSFT'") == [
        ("PUT", 2, 300.0, 120_000.0)]


def _calls(names: str, count: int = 10_000) -> dict:
    return {f"{name} CALL": count for name in names}


BOOK = {name: 10_000 for name in "ABCDEF"}
MORE = {name: 11_000 for name in "ABCDEF"}              # the same names, other counts, nearly the same total
NEW = {name: 10_000 for name in "MNOPQR"}
WIDER = {**{name: 1_000 for name in BOOK}, **NEW, "S": 1_000}


@pytest.mark.parametrize("reports, kept", [
    pytest.param([BOOK, MORE], [1], id="other counts"),
    pytest.param([BOOK, {n: 3 * v for n, v in BOOK.items()}], [0, 1], id="three times the total"),
    pytest.param([BOOK, {n: v // 10 for n, v in BOOK.items()}], [0, 1], id="a tenth of the total"),
    pytest.param([BOOK, {"A": 9_000, **NEW}], [0, 1], id="other names"),
    pytest.param([BOOK, WIDER], [0, 1], id="more new names than old"),
    pytest.param([BOOK, {"A": 30_000, "B": 30_000}], [0, 1], id="two of the names"),
    pytest.param([BOOK, {n: 15_000 for n in "ABCD"}], [0, 1], id="too few names in the second"),
    pytest.param([{n: 15_000 for n in "ABCD"}, BOOK], [0, 1], id="too few names in the first"),
    pytest.param([{n: (100, 0) for n in BOOK}, {n: (200, 0) for n in BOOK}], [0, 1], id="no values"),
    pytest.param([{**BOOK, "G CALL": 9_000}, MORE], [0, 1], id="the calls are gone"),
    pytest.param([{**BOOK, "G CALL": 10}, MORE], [1], id="a few calls are gone"),
    pytest.param([{**BOOK, "G CALL": 10}, {**MORE, "G CALL": 11}], [1], id="other counts, calls too"),
    pytest.param([{**{n: 1_000 for n in BOOK}, "G CALL": 54_000}, {**BOOK, "G CALL": 1_000}], [0, 1],
                 id="the total is near by its calls only"),
    pytest.param([{**BOOK, "G CALL": 9_000}, {**MORE, "G CALL": 90_000}], [1], id="the calls again, many more"),
    pytest.param([{**BOOK, **_calls("GHIJKLST")}, {**WIDER, **_calls("GHIJKLST", 11_000)}], [0, 1],
                 id="the calls again and many new shares"),
    pytest.param([{**WIDER, **_calls("GHIJKLST")}, {**BOOK, **_calls("GHIJKLST", 11_000)}], [0, 1],
                 id="the calls again and few of the shares"),
    pytest.param([{**BOOK, "G CALL": 10}, {**MORE, **_calls("GHIJKLMNO", 11)}], [1],
                 id="the shares again and many new calls"),
    pytest.param([{**BOOK, **_calls("GHIJKLMNO", 1_100)}, {**MORE, "G CALL": 1_000}], [0, 1],
                 id="the shares again and few of the calls"),
    pytest.param([{**BOOK, **_calls("GHIJKL")}, {**{n: 10_000 for n in "GHIJKL"}, **_calls("ABCDEF")}], [0, 1],
                 id="calls on the shares, shares of the calls"),
    pytest.param([BOOK, NEW, MORE], [1, 2], id="an addition between the two stays"),
    pytest.param([BOOK, MORE, BOOK], [2], id="the first report back"),
    pytest.param([BOOK, {**BOOK, "A": 11_000, **NEW}, BOOK], [1], id="a longer repeat, then the first report back"),
    pytest.param([BOOK, {**BOOK, "A": 11_000}, BOOK], [2], id="never none of the three"),
    pytest.param([BOOK, {**BOOK, "A": 11_000}, BOOK, {"M": 1_000}], [2, 3], id="never none of the three, with an addition"),
    pytest.param([BOOK, {**BOOK, "A": 11_000}, BOOK, {"A": 11_000}], [2], id="never none of the three, and one of their lines"),
    pytest.param([{n: 10_000 for n in "ABCD"}, {**{n: 10_000 for n in "ABC"}, "D": 11_000}, {n: 10_000 for n in "ABCD"}],
                 [2], id="never none of the three, four names each"),
    pytest.param([BOOK, {n: (10_000, 10) for n in BOOK}, BOOK], [2], id="the first report back after one at wrong values"),
    pytest.param([{**BOOK, "M": 10_000}, {**BOOK, "G": 10_000}, {"M": 10_000}], [1, 2],
                 id="the line that the second left out is added"),
    pytest.param([{**BOOK, "M": 10_000}, MORE, {"M": 10_000}], [1, 2], id="the name that other counts left out is added"),
    pytest.param([BOOK, {**{n: 9_000 for n in BOOK}, "G": 3_000, "H": 3_000},
                  {**{n: 9_000 for n in "ABCD"}, "G": 3_000, "H": 3_000, "I": 6_000, "J": 6_000, "K": 6_000}], [2],
                 id="again with other counts, then line by line"),
    pytest.param([{n: (100, 200) for n in "ABCD"}, {n: (100, 400) for n in "ABCD"}], [1], id="the same lines, other values"),
    pytest.param([{"A": 100}, {"A": 100, "A#2": 100, "A#3": 100}], [1], id="one line three times"),
    pytest.param([{**{f"{n}{i}": 10_000 for n in "ABCD" for i in ("", "#2", "#3")}, "N": 10_000},
                  {n: 10_000 for n in "ABCDM"}, {"N": 10_000}], [1, 2], id="each line three times, then once, one of them later"),
    pytest.param([BOOK, {"M": 10_000, "N": 10_000}, {n: 10_000 for n in "GHIJKLSMN"},
                  {**{n: 10_000 for n in "GHIJKL"}, "S": 11_000}], [0, 1, 3],
                 id="the addition comes back when the report that gave it again goes"),
    pytest.param([{**BOOK, "M": 10_000}, {n: 10_000 for n in "CDE"}, {**BOOK, "F": 11_000}, {n: 10_000 for n in "CDE"},
                  {"M": 10_000}], [2, 4], id="a part of the report once more, after the corrected one, replaces nothing"),
    pytest.param([{n: 10_000 for n in "MNP"}, {"M": 11_000, "N": 10_000, "P": 10_000},
                  {"M": 11_000, **{n: 10_000 for n in "NPGHIJKL"}}, {n: 10_000 for n in "GHIJKLS"}], [1, 3],
                 id="the newest of two such additions comes back"),
    pytest.param([BOOK, {n: 13_000 for n in BOOK}], [0, 1], id="a third more"),
    pytest.param([{**BOOK, **{n: 10 for n in "MNOPQRST"}}, MORE], [0, 1], id="the money again, few of the names"),
    pytest.param([BOOK, {**MORE, **{n: 10 for n in "MNOPQRST"}}], [0, 1], id="the money again among many new names"),
    pytest.param([{**{n: 10 for n in "BCDEF"}, "A": 90_000}, {**{n: 11 for n in "BCDEF"}, "Z": 90_000}], [0, 1],
                 id="the money in other names"),
    pytest.param([{**{n: 10 for n in "BCDEF"}, "A": 90_000}, {**{n: 11 for n in "CDEF"}, "B": 90_000, "Z": 11}], [0, 1],
                 id="the money of the first in a name of its own"),
    pytest.param([{**{n: 11 for n in "CDEF"}, "B": 90_000, "Z": 11}, {**{n: 10 for n in "BCDEF"}, "A": 90_000}], [0, 1],
                 id="the money of the second in a name of its own"),
    pytest.param([{**{n: 10 for n in "BCDEF"}, "A": 90_000}, {"B": 12, "C": 8, "D": 11, "E": 9, "F": 10, "Z": 90_000}],
                 [1], id="the money in other names, to the dollar"),
    pytest.param([{**BOOK, **_calls("GHIJK", 2_000)}, {**MORE, "G CALL": 10}], [0, 1], id="one of the calls again"),
    pytest.param([{**BOOK, "G CALL": 9_000}, {**MORE, "G CALL": 10}], [1], id="the calls again, all but gone"),
    pytest.param([{**BOOK, **_calls("GHIJKLM", 2_000)}, {**BOOK, **_calls("GHIJKLM", 2_600)}], [1],
                 id="the calls again, a third more"),
    pytest.param([{**BOOK, "G CALL": 5_000}, MORE], [0, 1], id="calls of 8 % of it are gone"),
    pytest.param([{**BOOK, "G CALL": 10}, {**MORE, **_calls("GH", 45_000)}], [1], id="many calls beside a few of before"),
    pytest.param([BOOK, {**MORE, **_calls("GH", 40_000)}], [1], id="the shares again, calls beside them"),
    pytest.param([{"A": 10_000, "B": 10_000, **_calls("GHIJK")},
                  {"A": 11_000, "B": 11_000, **_calls("GHIJK", 11_000)}],
                 [0, 1], id="too few shares, enough calls")])
def test_which_reports_of_a_filers_quarter_count(tmp_path, reports, kept):
    """#3327: ``_repeated`` over invented reports of one filer and quarter, each ``{name: count}`` at $1 a share, or
    ``{name: (count, value)}``; ``A#2`` is a second line of A. What is not surely the same report again counts beside it, and one report at
    least always counts."""
    out, _con = _again(tmp_path, reports)
    assert [i for i in range(len(reports)) if str(i) not in out] == kept


def _again(tmp_path, reports) -> tuple[set[str], duckdb.DuckDBPyConnection]:
    """``_repeated`` over ``reports``, and the connection it ran on."""
    con = duckdb.connect()
    con.execute("CREATE TABLE h (accession TEXT, cusip TEXT, shares DOUBLE, sh_type TEXT, put_call TEXT, "
                "value_usd DOUBLE)")
    con.executemany("INSERT INTO h VALUES (?, ?, ?, 'SH', ?, ?)", [
        (str(i), name.split()[0].split("#")[0], line[0], name.split()[1].title() if " " in name else None, line[1])
        for i, report in enumerate(reports) for name, count in report.items()
        for line in [count if isinstance(count, tuple) else (count, count)]])
    con.execute(f"COPY h TO '{tmp_path / 'h.parquet'}' (FORMAT parquet)")
    rows = [(str(i), "1", date(2026, 9, 30)) for i in range(len(reports))]
    return serve._repeated(con, [tmp_path / "h.parquet"], rows, [r[0] for r in rows]), con


def test_only_the_kinds_of_line_given_again_go_where_the_rest_of_the_report_stays_3327(tmp_path):
    """#3327: beside calls that stand in no later report both reports stay and the first loses its shares; calls that are
    given again go with them, unless the later report has a tenth of them. Nothing goes where the shares are no repeat, or the report is left out."""
    calls, three = {"G CALL": 9_000}, {n: 30_000 for n in BOOK}
    for reports, kept, given in [
            ([{**BOOK, **calls}, MORE], [0, 1], [("0", "SH/")]),
            ([{**BOOK, **calls, "H PUT": 9_000}, {**MORE, **calls}], [0, 1], [("0", "SH/"), ("0", "SH/CALL")]),
            ([{**BOOK, **calls, "H PUT": 9_000}, {**MORE, "G CALL": 900}], [0, 1], [("0", "SH/")]),
            ([{**BOOK, **calls}, MORE, {n: 10_500 for n in BOOK}], [0, 2], [("0", "SH/")]),
            ([{**BOOK, **calls}, three], [0, 1], []), ([BOOK, MORE], [1], []), ([BOOK], [0], [])]:
        out, con = _again(tmp_path, reports)
        assert [i for i in range(len(reports)) if str(i) not in out] == kept
        assert con.execute("SELECT * FROM _given ORDER BY ALL").fetchall() == given


def test_a_total_equal_to_the_dollar_is_the_same_report_beside_other_cusips_3327(tmp_path):
    """#3327, live GFS Advisors 2026 Q1: 159 and 160 lines at $784.68m each, 62 CUSIPs in common, so $1.55bn stood for
    one book. Five names of fifteen are in common here. A dollar more, four names in common, or none (two books that are
    equal by chance) leave both."""
    first = {**dict.fromkeys("ABCDE", 10_000), **dict.fromkeys("KLMNOPQRST", 1_000)}
    second = {**dict.fromkeys("ABCDE", 9_000), **{f"{n}2": 1_500 for n in "KLMNOPQRST"}}
    other = {f"{n}3": v for n, v in first.items()}
    for reports, kept in [([first, second], [1]), ([first, {**second, "A": 9_001}], [0, 1]), ([first, other], [0, 1]),
                          ([first, {("E2" if n == "E" else n): v for n, v in second.items()}], [0, 1])]:
        out, _con = _again(tmp_path, reports)
        assert [i for i in range(len(reports)) if str(i) not in out] == kept


def test_a_line_in_dollars_of_a_filer_read_in_thousands_is_not_marked(monkeypatch, http_mock):
    """#3167, Gemini's read of PR #3292: filer 5 writes thousands on five names and dollars on MSFT. Its factor of 1,000
    made that line $40M and the line rule put it back, so the $40,000 it filed is counted and nothing was corrected. Its
    AAPL is in dollars too, 1.7 times its price, so another value is counted: that one is marked, with the number
    of the filing (live Quilter's TMO, 2023 Q1). Filer 6 writes thousands, but 5 for $2.3M of AAPL: $5,000 was filed, not
    $5; and its MSFT is in dollars at 1.16 times the price, 16 % off what is counted, so that one is marked too (Gemini's
    second read)."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    msft, aapl = _h("ISSUER 594918104", "594918104", 40_000, 100), _h("ISSUER 037833100", "037833100", 39_100, 100)
    rest = [r for r in _book(scale=0.001) if "594918104" not in str(r) and "037833100" not in str(r)]
    low = [_h("ISSUER 594918104", "594918104", 46_400, 100), _h("ISSUER 037833100", "037833100", 5, 10_000), *rest]
    e.add_day("2026-10-27", [
        *(_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 5)),
        _f("0002000005-26-000005", 2000005, "2026-10-27", [msft, aapl, *rest]),
        _f("0002000006-26-000006", 2000006, "2026-10-27", low)])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT cik, value_factor FROM sec13f_filer_period WHERE value_factor <> 1 ORDER BY 1") == [
        ("2000005", 1_000.0), ("2000006", 1_000.0)]
    assert _served("SELECT value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [(40_000.0 * 6,)]
    assert sorted((r["cik"], r["ticker"], r["how"], r["value"], r["filed_value"]) for r in read.corrected_13f()) == [
        ("2000005", "AAPL", "value", 23_000.0, 39_100.0), ("2000006", "AAPL", "value", 2_300_000.0, 5_000.0),
        ("2000006", "MSFT", "value", 40_000.0, 46_400.0)]


def test_a_filers_corrected_lines_are_summed_as_used_and_as_filed():
    """#3167: ``_corrected`` over invented lines. 1 writes thousands and one of them 5 times too high; 2 was read 1,000
    times too low and its line put back; 3 has two lines, corrected by two rules; 4 holds the old CUSIP of a line that was
    replaced, two old shares for one new; 5 holds a CUSIP with no ticker."""
    fix = [("1", "M", 200_000, 1e3, 100, "near value", 40_000, 100), ("2", "M", 40, 1e-3, 100, "value", 40_000, 100),
           ("3", "M", 40_000, 1, 2_000, "near shares", 40_000, 100), ("3", "M", 900_000, 1, 100, "value", 40_000, 100),
           ("4", "OLD", 4_000, 1, 10_000, "shares", 4_000, 100), ("5", "N", 9_000, 1, 10_000, "shares", 9_000, 100)]
    con = duckdb.connect()
    try:
        con.execute("CREATE TEMP TABLE _rowfix (cik TEXT, cusip TEXT, old_value DOUBLE, factor DOUBLE, old_shares DOUBLE, "
                    "how TEXT, new_value DOUBLE, new_shares DOUBLE, period DATE DEFAULT DATE '2026-09-30', "
                    "filer_name TEXT DEFAULT 'F')")
        con.executemany("INSERT INTO _rowfix BY POSITION (cik, cusip, old_value, factor, old_shares, how, new_value, "
                        "new_shares) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", fix)
        con.execute("CREATE TABLE sec13f_cusip_map AS SELECT *, DATE '2026-09-30' AS period "
                    "FROM (VALUES ('M', 'MSFT'), ('OLD', 'AZN'), ('N', NULL)) t(cusip, ticker)")
        con.execute("CREATE TEMP TABLE _moved AS SELECT 'OLD' AS cusip, DATE '2020-01-01' AS first, DATE '2026-12-31' AS last, "
                    "2.0 AS units")
        assert serve.OwnershipServe._corrected(con) == 3
        assert con.execute("SELECT cik, ticker, how, shares, value, filed_shares, filed_value FROM sec13f_corrected "
                           "ORDER BY cik").fetchall() == [
            ("1", "MSFT", "near value", 100, 40_000, 100, 200_000),
            ("3", "MSFT", "near shares, value", 200, 80_000, 2_100, 940_000),
            ("4", "AZN", "shares", 50, 4_000, 5_000, 4_000)]
    finally:
        con.close()


def test_a_line_worth_more_than_its_whole_report_has_a_wrong_count_2959(monkeypatch, http_mock):
    """#2959, live Regions' BRK-A 2025 Q3: 1,000 times off as a wrong unit is, but at its price the line is worth more
    than the report's own total. Filer 6 writes the same line and has too few priced names to trust its total."""
    monkeypatch.setattr(serve, "DOUBT_USD", 5e6)
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    odd = _h("ISSUER 594918104", "594918104", 40_000, 100_000)
    e.add_day("2026-10-27", [
        *(_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", _book()) for i in range(1, 5)),
        _f("0002000005-26-000005", 2000005, "2026-10-27", [odd, *_book()[1:]]),
        _f("0002000006-26-000006", 2000006, "2026-10-27", [odd, *_book(names=3)[1:]])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT'") == [
        (100_500.0, 40_200_000.0)]
    assert {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")} == {
        ("share_row_replaced", "2000005"), ("value_row_replaced", "2000006")}


def test_a_line_some_times_off_its_price_is_corrected_where_the_filer_shows_the_wrong_column(monkeypatch, http_mock):
    """#2959: 1 to 6 and 13 write MSFT right. 7 held 100 and writes 2,000 at the value of 100: its count is wrong. 8
    held 100 and writes them at 15 times the price: its VALUE is (AllianceBernstein's KLAC, 2026 Q2). 9 has no quarter
    before, and at the price its line is worth more than its whole report: the count (Fosun's KKR-PD). 10 has none
    either and is too high, 11 held 100 and now neither column is near that, 12 has none and is worth less than its
    report at the price: all three stay as filed."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    odd = {7: (40_000, 2_000), 8: (600_000, 100), 9: (40_000, 10_000), 10: (600_000, 100), 11: (120_000, 1_000),
           12: (10_000, 150)}

    def filing(i, n, day, period, line=None):
        first = [_h("ISSUER 594918104", "594918104", *line)] if line else _book()[:1]
        return _f(f"00020000{i:02d}-26-{n + i:06d}", 2000000 + i, day, first + _book()[1:], period=period)
    e.add_day("2026-08-10", [filing(i, 0, "2026-08-10", "06-30-2026") for i in range(1, 14)
                               if i not in (9, 10, 12)])
    e.add_day("2026-10-27", [filing(i, 20, "2026-10-27", "09-30-2026", odd.get(i)) for i in range(1, 14)])
    e.install(http_mock)
    for when in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": when, "to": when})
    row = _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3) == [
        (2_250.0, 40_000.0 * 10 + 600_000 + 120_000 + 10_000)]
    assert {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")} == {
        ("share_row_replaced", "2000007"), ("value_row_replaced", "2000008"), ("share_row_replaced", "2000009")}
    assert "3 holdings 3 to 300 times from the 13F's own price" in row["note"]
    fixed = read.corrected_13f(["MSFT"])
    assert [(r["cik"], r["period"], r["how"], r["shares"], r["value"], r["filed_shares"], r["filed_value"])
            for r in fixed] == [
        ("2000007", Q3, "near shares", 100.0, 40_000.0, 2_000.0, 40_000.0),
        ("2000008", Q3, "near value", 100.0, 40_000.0, 100.0, 600_000.0),
        ("2000009", Q3, "near shares", 100.0, 40_000.0, 10_000.0, 40_000.0)]
    assert read.corrected_13f(cik="0002000008") == [fixed[1]]
    assert read.corrected_13f(["AAPL"]) == [] == read.corrected_13f(["MSFT"], start="2026-12-31")


def test_a_value_of_more_shares_than_all_the_others_hold_is_wrong_2959(monkeypatch, http_mock):
    """#2959, live Power Alpha's CERY 2026 Q3: 1.23m shares at 19 times the price, $941m, and no quarter before it to judge
    by. At the price that were more shares than all the other holders have. 7 writes 100 MSFT at the value of 900, the
    others hold 600 together: read at the price. 8's are the value of 500, which one holder can have, and 9 held 900 in
    June, so its VALUE is right and its count is not. 8's second AAPL line is more than the others have too, but theirs is
    $207,000, under the floor here: one filer can have that much, so it stays."""
    monkeypatch.setattr(serve, "AGREE_HOLDERS", 6)
    monkeypatch.setattr(serve, "OTHERS_USD", 220_000)
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    held = dict.fromkeys(range(1, 7), (40_000, 100))
    assert _msft_lines(http_mock, {**held, 9: (360_000, 900)},
                       {**held, 7: (360_000, 100), 8: (200_000, 100), 9: (360_000, 100)},
                       also={8: _h("ISSUER 037833100", "037833100", 300_000, 100)}) == (
        (700.0 + 100 + 900, 7 * 40_000.0 + 200_000 + 360_000),
        {("value_row_replaced", "2000007"), ("share_row_replaced", "2000009")})


def test_a_line_at_the_price_of_the_issuers_main_line_is_counted_there_2959(monkeypatch, http_mock):
    """#2959, live Franklin's BAC-PL 2025 Q3: 8 million shares of Bank of America's common stock under the CUSIP of its
    $1,200 preferred. HEI is at $200 and HEI-A at $1,000. Filer 5 writes 1,000 HEI under HEI-A's CUSIP beside its own 100
    of each, filer 6 as its only line of the two: both go to HEI. Filer 7's line is 5 % off HEI's price: it stays. So
    does filer 8's in HEI's CUSIP at the price of HEI-A, which fewer hold."""
    monkeypatch.setattr(serve, "AGREE_HOLDERS", 4)
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    hei, heia = "422806109", "422806208"
    monkeypatch.setitem(ox.SPINE_CUSIPS, "HEI", hei)
    monkeypatch.setitem(ox.SPINE_CUSIPS, "HEI-A", heia)
    ox.make_spine((*ox.SPINE_TICKERS, "HEI", "HEI-A"))
    e = ox.Edgar()
    both = [_h("HEICO CORP", hei, 20_000, 100), _h("HEICO CORP CL A", heia, 100_000, 100)]
    odd = {5: [*both, _h("HEICO CORP CL A", heia, 200_000, 1_000)], 6: [_h("HEICO CORP CL A", heia, 200_000, 1_000)],
           7: [both[0], _h("HEICO CORP CL A", heia, 21_000, 100)], 8: [_h("HEICO CORP", hei, 100_000, 100)],
           9: both[:1]}
    e.add_day("2026-10-27", [_f(f"000200000{i}-26-00000{i}", 2000000 + i, "2026-10-27", [*_book(), *odd.get(i, both)])
                             for i in range(1, 10)])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    row = _serve()
    assert _served("SELECT ticker, shares, value, holders FROM sec13f_ticker_period WHERE ticker LIKE 'HEI%' ORDER BY 1") == [
        ("HEI", 700.0 + 2_000 + 100, 7 * 20_000.0 + 400_000 + 100_000, 9),
        ("HEI-A", 500.0 + 100, 500_000.0 + 21_000, 6)]
    assert [(r["ticker"], r["cik"], r["how"], r["shares"], r["value"], r["filed_shares"], r["filed_value"])
            for r in read.corrected_13f()] == [
        ("HEI", "2000005", "class", 1_000.0, 200_000.0, 0.0, 0.0), ("HEI", "2000006", "class", 1_000.0, 200_000.0, 0.0, 0.0),
        ("HEI-A", "2000005", "class", 0.0, 0.0, 1_000.0, 200_000.0),
        ("HEI-A", "2000006", "class", 0.0, 0.0, 1_000.0, 200_000.0)]
    issues = _issues()
    assert {key for k, key in issues if k == "class_row_moved"} == {
        f"2000005|2026-09-30|{heia}", f"2000006|2026-09-30|{heia}"}
    assert issues[("class_row_moved", f"2000005|2026-09-30|{heia}")] == (
        f"MANAGER 2000005, 2026-09-30, {heia}: 1,000 shares ($200,000) at the price of {hei}, the issuer's main line: "
        "counted there")
    assert not any(k.endswith("_row_replaced") for k, _ in issues)
    assert "2 holdings at the price of their issuer's main line" in row["note"]


def test_a_warrant_or_a_preferred_at_the_price_of_the_share_is_not_the_share_2959(monkeypatch, http_mock):
    """#2959: VALUE over shares is the price of the issuer's share ($200) under the CUSIP of its $10 warrant or its $1,000
    preferred. 7's line says warrant: 5,000 of them, read at $10. 8's under the same CUSIP says COM, so it can be either and
    stays. 9's 150 preferreds stay too; 10's 700 are more than the other holders' 600, as Franklin's Bank of America
    shares were, so they are the share, and so are 11's 1,000 under class A, though VALUE over the price is its count of
    June."""
    monkeypatch.setattr(serve, "AGREE_HOLDERS", 4)
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    share, a, warrant, preferred = lines = ("422806109", "422806208", "422806117", "422806307")
    for ticker, cusip in zip(("HEI", "HEI-A", "HEI-WT", "HEI-PA"), lines):
        monkeypatch.setitem(ox.SPINE_CUSIPS, ticker, cusip)
    ox.make_spine((*ox.SPINE_TICKERS, "HEI", "HEI-A", "HEI-WT", "HEI-PA"))

    def line(cusip, px, shares, title):
        return _h("HEICO CORP", cusip, px * shares, shares, title=title)
    all_four = [line(share, 200, 100, "COM"), line(a, 1_000, 100, "CL A"), line(warrant, 10, 100, "*W EXP 08/13/202"),
                line(preferred, 1_000, 100, "DEP SHS PFD")]
    june = {i: all_four for i in range(1, 7)} | {11: [line(a, 1_000, 200, "CL A")]}
    september = {i: all_four for i in range(1, 7)} | {
        7: [line(warrant, 200, 5_000, "WARRANT")], 8: [line(warrant, 200, 5_000, "COM")],
        9: [line(preferred, 200, 150, "PFD SER A")], 10: [line(preferred, 200, 700, "PFD SER A")],
        11: [line(a, 200, 1_000, "CL A")]}
    e = ox.Edgar()
    for n, (day, period, held) in enumerate([("2026-08-10", "06-30-2026", june), ("2026-10-27", "09-30-2026", september)]):
        e.add_day(day, [_f(f"00020000{i:02d}-26-{20 * n + i:06d}", 2000000 + i, day, [*_book(), *held.get(i, [])], period=period)
                        for i in range(1, 12)])
    e.install(http_mock)
    for day in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve()
    assert _served("SELECT ticker, shares, value FROM sec13f_ticker_period WHERE ticker LIKE 'HEI%' AND period = ? "
                   "ORDER BY 1", Q3) == [
        ("HEI", 600.0 + 700 + 1_000, 120_000.0 + 140_000 + 200_000), ("HEI-A", 600.0, 600_000.0),
        ("HEI-PA", 600.0 + 150, 600_000.0 + 30_000), ("HEI-WT", 600.0 + 2 * 5_000, 6_000.0 + 50_000 + 1_000_000)]
    assert [(r["ticker"], r["cik"], r["how"]) for r in read.corrected_13f(["HEI-WT", "HEI-PA", "HEI-A"])] == [
        ("HEI-A", "2000011", "class"), ("HEI-PA", "2000010", "class"), ("HEI-WT", "2000007", "near value")]


def test_what_a_13f_line_says_it_is_2959():
    """#2959: ``TITLE_KIND`` over titles as filers and the SEC's list write them."""
    for kind, titles in [
            (serve.SHARE, ["COM", "com", "CL B NEW", "SPONSORED ADS", "AMERICAN DEPOSITARY SHS", "AMERN DEP SHS", "SH BEN INT", "ORD SHS",
                           "COM UNIT LTD PTN", "UNIT LTD PARTN", "S&P500 EQL WT ETF", "EQUAL WT ETF", "COM W/RTS TO PUR"]),
            (serve.WARRANT, ["*W EXP 08/13/202", "WT EXP 010130", "Warrant", "WTS", "RIGHT 99/99/9999"]),
            (serve.UNIT, ["UNIT 99/99/9999", "UNIT 1 COM & 1/2"]),
            (serve.PREFERRED, ["7.25%CNV PFD L", "DEP SHS PFD", "PFD UNIT LTD PTN", "DEPOSITARY SHS", "SPON ADR PFD"]), (None, ["", " ", None])]:
        for title in titles:
            assert duckdb.execute(f"SELECT {serve.TITLE_KIND.format('t')} FROM (SELECT ?::TEXT AS t)",
                                  [title]).fetchone() == (kind,), title


def _msft_lines(http_mock, june: dict, sept: dict, second: dict | None = None, also: dict | None = None):
    """Serve two quarters in which filer ``i`` writes the MSFT line ``(value, shares)`` of ``june`` and of ``sept``, beside
    five other names, and in September that of ``second`` and the holding of ``also`` too; then September's
    ``(shares, value)`` of MSFT and the lines that were corrected."""
    ox.make_spine()
    e = ox.Edgar()
    for n, (day, period, lines) in enumerate([("2026-08-10", "06-30-2026", june), ("2026-10-27", "09-30-2026", sept)]):
        e.add_day(day, [_f(f"00020000{i:02d}-26-{20 * n + i:06d}", 2000000 + i, day,
                           [*(_h("ISSUER 594918104", "594918104", *x) for x in (line, (n and second or {}).get(i)) if x),
                            *_book()[1:], *(h for h in [(n and also or {}).get(i)] if h)], period=period)
                        for i, line in lines.items()])
    e.install(http_mock)
    for day in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve()
    total, = _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3)
    return total, {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")}


@pytest.mark.parametrize("june, sept", [((80_000, 100), (84_000, 200)), ((42_000, 100), (40_000, 50))],
                         ids=["split", "reverse split"])
def test_a_split_of_just_under_two_to_one_in_price_is_read_on_todays_share_basis(monkeypatch, http_mock, june, sept):
    """#3171: MSFT split 2 for 1 and rose, so its price went from $800 to $420, less than two times; or it split 1 for 2,
    from $420 to $800. Filers 1 to 5 moved their count with it, and 6 traded and holds 100 in both quarters. 7 writes 20
    times its count at the right value, 8 the right count at 15 times the price: against the count of the quarter before
    neither column was near, so both stayed as filed."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    value, shares = sept
    assert _msft_lines(http_mock, dict.fromkeys(range(1, 9), june), {
        **dict.fromkeys(range(1, 6), sept), 6: (value * 100 // shares, 100),
        7: (value, 20 * shares), 8: (15 * value, shares)}) == (
        (7.0 * shares + 100, 7.0 * value + value * 100 // shares), {("share_row_replaced", "2000007"), ("value_row_replaced", "2000008")})


def test_a_count_from_before_the_split_is_read_on_todays_share_basis(monkeypatch, http_mock):
    """#3171, live AVGO 2024 Q3: MSFT split 10 for 1, from $4,000 to $420. 7 still writes its 100 of June at the value of
    1,000; the price moved too far for June to judge it, so the 100 stayed."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, dict.fromkeys(range(1, 9), (400_000, 100)),
                       {**dict.fromkeys(range(1, 9), (420_000, 1_000)), 7: (420_000, 100)}) == (
        (8_000.0, 8 * 420_000.0), {("share_row_replaced", "2000007")})


def test_a_split_seen_at_a_price_near_the_old_one_is_no_steady_quarter(monkeypatch, http_mock):
    """#3171, Gemini's second read of PR #3280: MSFT split 3 for 1 and rose by half, from $300 to $154, less than two times.
    7 writes its 100 of June at the value of 302. The split was found and June still judged as a quarter without one: the
    100 fitted it, so the VALUE went down to 100 shares' worth."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, dict.fromkeys(range(1, 9), (30_000, 100)),
                       {**dict.fromkeys(range(1, 9), (46_200, 300)), 7: (46_500, 100)}) == (
        (pytest.approx(7 * 300 + 46_500 / 154), 7 * 46_200.0 + 46_500), {("share_row_replaced", "2000007")})


def test_a_count_over_a_split_goes_before_the_whole_report(monkeypatch, http_mock):
    """#3171, the fresh read of the fix above: MSFT split 2 for 1, from $800 to $420. 7 holds 2,000 for its 1,000 of June
    and writes a tenth of their value. At the price the line is worth more than its report, which says that the count is
    wrong; its own count says that the VALUE is."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, dict.fromkeys(range(1, 9), (800_000, 1_000)),
                       {**dict.fromkeys(range(1, 9), (840_000, 2_000)), 7: (84_000, 2_000)}) == (
        (16_000.0, 8 * 840_000.0), {("value_row_replaced", "2000007")})


def test_holders_who_bought_at_a_lower_price_leave_the_count_that_stood(monkeypatch, http_mock):
    """#3171, the same read: MSFT fell from $100 to $75 and three holders bought 30 % more, which looks like a split. 7 kept
    its 100 and writes ten times their value: its count fits no split, and as it stands it fits June."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, dict.fromkeys((1, 2, 3, 7), (10_000, 100)),
                       {**dict.fromkeys((1, 2, 3), (9_750, 130)), **dict.fromkeys((4, 5, 6), (7_500, 100)),
                        7: (75_000, 100)}) == ((790.0, 59_250.0), {("value_row_replaced", "2000007")})


@pytest.mark.parametrize("june, sept", [
    ({**dict.fromkeys(range(1, 9), (30_000, 100))}, {**dict.fromkeys(range(1, 9), (46_200, 300)), 7: (92_400, 100)}),
    ({**dict.fromkeys((1, 2, 3), (40_000, 25)), **dict.fromkeys((4, 5, 6, 7), (40_000, 100))},
     {**dict.fromkeys((1, 2, 3), (15_000, 100)), 7: (60_000, 100)}),
    (dict.fromkeys(range(1, 9), (800_000, 1_000)), {**dict.fromkeys(range(1, 9), (840_000, 2_000)), 7: (126_000, 3_000)}),
], ids=["bought over the split too", "the split rests on counts in doubt", "more than its report, after it bought"])
def test_a_split_says_nothing_where_it_does_not_fit(monkeypatch, http_mock, june, sept):
    """#3171, Gemini's third read: MSFT split 3 for 1, from $300 to $154, and 7 writes its 100 of June at the value of 600:
    June's 100 is on the other share basis, so it does not bear the 100 out and the VALUE stays. Or 1 to 3 wrote 25 in
    June at the value of 100: their 100 in September is no split of 4, so 7's 100 are not 400 now. Or it split 2 for 1
    and 7, with 2,000 of today's, writes 3,000 at a tenth of their value: its report's total does not say they are 300."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, june, sept) == (
        (sum(n for _, n in sept.values()), sum(v for v, _ in sept.values())), set())


def test_a_count_over_a_split_that_both_columns_fit_corrects_nothing(monkeypatch, http_mock):
    """#3171, the fresh read of PR #3280: 7 held 100 before the 10 for 1 split, 1,000 of today's. It writes 900 at the right
    value and 250 at the value of 25: 1,150 as filed and 925 at the price both fit, so nothing says the 250 are wrong."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    assert _msft_lines(http_mock, dict.fromkeys(range(1, 9), (400_000, 100)),
                       {**dict.fromkeys(range(1, 9), (420_000, 1_000)), 7: (378_000, 900)}, {7: (10_500, 250)}) == (
        (8_150.0, 7 * 420_000.0 + 388_500), set())


@pytest.mark.parametrize("march, june, sold, column", [
    (True, (400_000, 1_000), 500, "share"), (True, (400_000, 1_000), 10_000, "share"),
    (True, (4_000_000, 100), 10_000, "value"), (False, (4_000_000, 100), 1_000, "value")],
    ids=["March decides", "March decides against September", "March keeps the count against September",
         "September alone decides"])
def test_a_quarter_over_a_split_does_not_overrule_one_at_a_steady_price(monkeypatch, http_mock, march, june, sold, column):
    """#3171, live Moneta's NVDA, 2024 Q1: a holder that trades fits the quarter beside the split and not the one over it.
    MSFT split 10 for 1 between June and September. 7 writes 1,000 in June at the value of 100, held 100 in March and,
    after it sold, 500 in September: March decides, and also when it bought and holds 10,000, June's 1,000, by then. With no March in the store, it writes its 100 of June at ten times
    their value, and the 1,000 it still holds in September say so: they are 100 of June's. When it has 10,000 by then, the
    1,000 of June's that its VALUE makes, March says it all the same."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    old, new = (400_000, 100), (420_000, 1_000)
    ox.make_spine()
    e = ox.Edgar()
    days = [("2026-05-11", "03-31-2026", {}, old), ("2026-08-10", "06-30-2026", {7: june}, old),
            ("2026-10-27", "09-30-2026", {7: (420 * sold, sold)}, new)][not march:]
    for n, (day, period, odd, held) in enumerate(days):
        e.add_day(day, [_f(f"00020000{i:02d}-26-{20 * n + i:06d}", 2000000 + i, day,
                           [_h("ISSUER 594918104", "594918104", *odd.get(i, held)), *_book()[1:]], period=period)
                        for i in range(1, 9)])
    e.install(http_mock)
    for day, *_ in days:
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve()
    # September with it: a refused swap would leave the store of before it, with June right
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period >= ? ORDER BY period",
                   Q2) == [(800.0, 3_200_000.0), (7_000.0 + sold, 2_940_000.0 + 420 * sold)]
    assert {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")} == {
        (f"{column}_row_replaced", "2000007")}


@pytest.mark.parametrize("price, bought, before", [
    (205, 350, {1: 100, 2: 100, 3: 100, 6: 100}),     # 2 and 6 of three holders bought; with 3 itself it were three of four
    (205, 200, {2: 100, 3: 100, 6: 100}),             # 2 and 6 bought as much again, and two holders are too few
    (40, 200, {1: 100, 2: 100, 3: 100, 6: 100, 7: 100}),         # all four doubled what they had, at a tenth of the price
    (400, 500, {1: 500, 2: 100, 3: 100, 6: 100, 7: 100}),        # three of four bought, at a price that did not move
    (400, 150, {1: 100, 2: 100, 3: 100, 6: 100, 7: 100}),        # all four bought half more, at a price that did not move
], ids=["two of three, and the line in doubt has no vote", "two holders", "a fall that no split of two explains", "the price bears no split out", "half more at the same price"])
def test_holders_who_bought_more_are_no_split(monkeypatch, http_mock, price, bought, before):
    """#3171, Gemini's read of PR #3280: 3 held 100 MSFT at $400 and writes what the others bought at the value of 45. Its
    100 is near neither, so the line stays as filed; read as a split, its count was right and its VALUE went up."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    now = {4: 100, 5: 100, **{i: bought for i in before if i != 3}}
    if bought == 350:
        now[1] = 100
    held = sum(now.values())
    assert _msft_lines(http_mock, {i: (400 * n, n) for i, n in before.items()},
                       {**{i: (price * n, n) for i, n in now.items()}, 3: (price * 45, bought)}) == (
        (held + bought, (held + 45) * price), set())


def test_a_price_that_only_rose_is_no_split(monkeypatch, http_mock):
    """#3171: MSFT went from $400 to $760 and nobody's count moved. 7 held 100 and writes 500 at the value of 53: neither
    column is near 100. Read as a split of 1.9, its 100 were 53 and its count was "corrected" to that; it stays."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    for n, (day, period, held, odd) in enumerate([
            ("2026-08-10", "06-30-2026", (40_000, 100), {}),
            ("2026-10-27", "09-30-2026", (76_000, 100), {7: (40_280, 500)})]):
        e.add_day(day, [_f(f"00020000{i:02d}-26-{20 * n + i:06d}", 2000000 + i, day,
                           [_h("ISSUER 594918104", "594918104", *odd.get(i, held)), *_book()[1:]], period=period)
                        for i in range(1, 9)])
    e.install(http_mock)
    for day in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3) == [
        (1_200.0, 7 * 76_000.0 + 40_280)]
    assert not any(k.endswith("_row_replaced") for k, _ in _issues())


def test_one_holder_who_was_there_before_is_no_split(monkeypatch, http_mock):
    """#3171: 7 held 100 MSFT and writes 1,000 at the value of 100; every other filer is new this quarter. Its own step of
    ten is not a split of the share, so its count of the quarter before still says that the 1,000 is wrong."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    for n, (day, period, filers, odd) in enumerate([
            ("2026-08-10", "06-30-2026", (1, 2, 3, 7), {}),
            ("2026-10-27", "09-30-2026", (4, 5, 6, 7, 8), {7: (40_000, 1_000)})]):
        e.add_day(day, [_f(f"00020000{i:02d}-26-{20 * n + i:06d}", 2000000 + i, day,
                           [_h("ISSUER 594918104", "594918104", *odd.get(i, (40_000, 100))), *_book()[1:]], period=period)
                        for i in filers])
    e.install(http_mock)
    for day in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve()
    assert _served("SELECT shares, value FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3) == [
        (500.0, 200_000.0)]
    assert {(k, key.split("|")[0]) for k, key in _issues() if k.endswith("_row_replaced")} == {
        ("share_row_replaced", "2000007")}


def test_a_price_set_by_filers_who_wrote_dollars_too_early_is_taken_again(monkeypatch, http_mock):
    """#2850, live MS-PG 2019 Q4: the few holders of a small preferred all wrote dollars while the rule said thousands,
    so its price stood at $25,000 for $25 and their lines were priced up to it."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    small = _h("SMALL PFD", "999999999", 2_500, 100)
    e.add_day("2022-08-10", [
        _f(f"000200000{i}-22-00000{i}", 2000000 + i, "2022-08-10",
           _book(scale=0.001) if i < 5 else [*_book(), small], period="06-30-2022") for i in range(1, 8)])
    e.install(http_mock)
    _thirteen_f(as_of="2022-08-11")
    _serve()
    assert _served("SELECT value FROM sec13f_cusip_map WHERE cusip = '999999999'") == [(7_500.0,)]
    assert not any(k.endswith("_row_replaced") for k, _ in _issues())


def test_a_quarter_whose_deadline_fell_before_the_first_holdings_report_is_not_served(monkeypatch, http_mock):
    """#935, live v4: the data-set fill moved the walk's first day to 2013-04-01, but the first holdings report is of
    2013-05-20, so 2013 Q1 (deadline 2013-05-15) was served with 232 filers against 3,425 the quarter after."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [_f("0002000001-26-000001", 2000001, "2026-10-27", _book()),
                             _f("0002000002-26-000002", 2000002, "2026-10-27", _book(), period="06-30-2026")])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    monkeypatch.setattr(type(sec13f.DATASET), "first_day", lambda self: date(2026, 8, 1))    # before Q2's deadline
    _serve()
    assert _served("SELECT period, filers FROM sec13f_periods") == [(Q3, 1)]


def test_each_filers_style_over_the_settled_quarters(monkeypatch, http_mock):
    """#779 B2 (avo, 16 Nov 2026, Q12): every filer with 5 or more names in the newest settled quarter, its
    turnover (weights of value, so a split moves nothing), top-ten share and the share it held every quarter."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-10", [_f("0002000001-26-000001", 2000001, "2026-08-10", _book(), period="06-30-2026"),
                             _f("0002000002-26-000002", 2000002, "2026-08-10", _book(names=5), period="06-30-2026")])
    e.add_day("2026-10-27", [_f("0002000001-26-000003", 2000001, "2026-10-27", _book()),
                             _f("0002000002-26-000004", 2000002, "2026-10-27", _book()),
                             _f("0002000003-26-000005", 2000003, "2026-10-27", _book(names=3))])     # too few
    e.install(http_mock)
    for day in ("2026-08-10", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _serve("2026-11-20")                                           # both deadlines passed
    rows = {r[0]: r[1:] for r in _served("SELECT cik, period, quarters, names, turnover, top10_share, held_share "
                                         "FROM sec13f_filer_style ORDER BY cik")}
    assert set(rows) == {"2000001", "2000002"}
    assert rows["2000001"] == (Q3, 2, 6, 0.0, 1.0, 1.0)
    period, quarters, names, turnover, top10, held = rows["2000002"]
    assert (period, quarters, names, top10) == (Q3, 2, 6, 1.0)
    assert 0 < turnover < 1 and 0 < held < 1
    # #928's picker: a piece of the name or the CIK finds the filer, largest book first; nothing asked, nothing read.
    assert [r["cik"] for r in read.filer_style_13f(ciks=["0002000002"])] == ["2000002"]
    assert {r["cik"] for r in read.filer_style_13f("manager 200000")} == {"2000001", "2000002"}
    assert [r["cik"] for r in read.filer_style_13f("2000001")] == ["2000001"]
    assert read.filer_style_13f() == [] and read.filer_style_13f("   ") == [] and read.filer_style_13f(ciks=[]) == []


def test_a_filer_family_is_one_holder_for_the_top_10_and_hhi_but_not_for_the_holder_count(monkeypatch, http_mock):
    """#925 (avo, 16 Nov 2026, Q17 A, Q18 A): two filers of one family hold one name: HHI 10,000 (not 5,000), holders still 2."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    monkeypatch.setattr(serve, "family_roots", lambda edges, books, names=None: {"2000002": "2000001"})
    _book_day(http_mock, {"2026-10-27": [(1.0, "09-30-2026")] * 2})
    _serve()
    assert _served("SELECT holders, round(hhi, 6), round(top10_pct, 6) FROM sec13f_ticker_period "
                   "WHERE ticker = 'MSFT'") == [(2, 10000.0, 100.0)]      # HHI in points: 5,000 per filer


def test_two_sibling_filers_of_one_firm_are_one_holder_in_the_metrics_and_the_type_views(monkeypatch, http_mock):
    """#925 (avo, 21 Nov 2026): the live case. Two Vanguard filers, no included-manager link between them, each
    holding the same book: as one holder the name's HHI is 10,000 (not 5,000) and the type views count one filer.

    The ticker's own ``holders`` stays 2, per Q18 A, and a third filer of another firm is its own holder.
    """
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0002100119-26-000001", 2100119, "2026-10-27", _book(), name="VANGUARD CAPITAL MANAGEMENT LLC"),
        _f("0002100121-26-000002", 2100121, "2026-10-27", _book(), name="VANGUARD PORTFOLIO MANAGEMENT LLC")])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT holders, round(hhi, 6), round(top10_pct, 6) FROM sec13f_ticker_period "
                   "WHERE ticker = 'MSFT'") == [(2, 10000.0, 100.0)]
    assert _served("SELECT holders, type_filers FROM sec13f_type_holdings WHERE ticker = 'MSFT'") == [(1, 1)]
    assert _served("SELECT DISTINCT filers FROM sec13f_type_sector") == [(1,)]


def test_a_family_needs_the_included_manager_link_and_the_same_firm_word():
    """Q17 A: the SEC's List of Other Included Managers, guarded by the firm word (a filer also lists sub-advisers).

    Every member of a family is returned, keyed on the family's largest filer by book (#925, 21 Nov 2026), so the
    holder the metrics count is the firm's own largest filer and not whichever small entity a filing named.
    """
    edges = [("11", "1", "VANGUARD ADVISERS INC", "VANGUARD GROUP INC"),
             ("12", "1", "WELLINGTON MANAGEMENT CO", "VANGUARD GROUP INC"),          # a sub-adviser: not a family
             ("13", "11", "Vanguard Fiduciary Trust", "VANGUARD ADVISERS INC"),     # two hops to the top
             ("1", "13", "VANGUARD GROUP INC", "Vanguard Fiduciary Trust"),         # would close a cycle
             ("21", "2", "The BlackRock Japan Co", "BlackRock, Inc."),              # "The" names no firm
             ("21", "3", "BLACKROCK SMALL LTD", "BLACKROCK ADVISORS")]              # the larger parent wins
    roots = serve.family_roots(edges, {"1": 9.0, "2": 8.0, "3": 1.0})
    assert roots == {"1": "1", "11": "1", "13": "1", "2": "2", "21": "2"}
    # The link points at a small entity (``11``, no book), but ``1`` holds the family's largest book: it is the root.
    assert serve.family_roots([("1", "11", "VANGUARD GROUP INC", "VANGUARD ADVISERS INC")],
                              {"1": 9.0}) == {"1": "1", "11": "1"}


def test_sibling_filers_of_a_curated_firm_are_one_family_with_no_included_manager_link():
    """#925 (avo, 21 Nov 2026): Vanguard's two 2026 CIKs name each other nowhere, so no edge joins them; the firm
    word does, and any family the included managers built around one of them joins the same family.

    A firm that is not curated keeps needing the link, and a curated firm with one filer is no family.
    """
    names = {"2100119": "VANGUARD CAPITAL MANAGEMENT LLC", "2100121": "VANGUARD PORTFOLIO MANAGEMENT LLC",
             "102909": "VANGUARD GROUP INC", "1767306": "Vanguard Personalized Indexing Management",
             "9": "WELLINGTON MANAGEMENT CO", "10": "WELLINGTON TRUST CO"}
    books = {"102909": 9.0, "2100119": 8.0, "1767306": 0.02}
    edges = [("1767306", "102909", "Vanguard Personalized Indexing Management", "VANGUARD GROUP INC")]
    assert serve.family_roots(edges, books, names) == {c: "102909" for c in
                                                      ("102909", "1767306", "2100119", "2100121")}
    assert "9" not in serve.family_roots([], books, names)                  # WELLINGTON is not a curated firm
    assert serve.family_roots([], books, {"2100119": "VANGUARD CAPITAL MANAGEMENT LLC"}) == {}
    assert "VANGUARD" in serve.FAMILY_FIRMS


def test_a_cusips_name_is_its_filers_most_common_spelling_not_the_alphabetically_first(monkeypatch, http_mock):
    """#1832, live 6 Dec 2026: ``min(issuer_name)`` named JPMorgan's ``46625H100`` "IQVIA HLDGS INC COM" and Oracle's
    ``68389X105`` "MICROSOFT CORP", because one filer's mistyped line sorts first."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0002000001-26-000001", 2000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)]),
        _f("0002000002-26-000002", 2000002, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 120_000, 300)]),
        _f("0002000003-26-000003", 2000003, "2026-10-27", [_h("AAA WRONG CO", "594918104", 40_000, 100)])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _serve()
    assert _served("SELECT issuer_name, holders FROM sec13f_cusip_map WHERE cusip = '594918104'") == [
        ("MICROSOFT CORP", 3)]
