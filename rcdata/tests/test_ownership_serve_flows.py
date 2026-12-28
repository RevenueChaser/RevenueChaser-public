"""``ownership/serve`` over the filings themselves, second half (split from ``test_ownership_serve_filings.py``,
#1552: one file was 374 s of a worker's 378 s share): an exit that may not be a sale, a filer that starts, stops or
is succeeded, each investor type's largest names, sector split and dollar flow, and the ``short_interest`` bridge.

Each of these builds its own small world instead of the shared one (``ownership_serve_world.store``), as the first
half does.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import duckdb

from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.ownership import finra, ibkr, sec, sec13f, sec13f_list, serve

from . import ownership_fixture as ox
from . import uw_frozen_fixture
from . import prices_store
from .ownership_serve_world import (
    Q2, Q3, _book, _book_day, _f, _h, _issues, _serve, _served, _thirteen_f
)  # noqa: F401 (the shared world: its helpers and the fixtures a test asks for by name)


NOON_NY = datetime(2026, 10, 28, 16, 0, tzinfo=timezone.utc).timestamp()      # 12:00 New York, a session day


def _uw_ready(monkeypatch) -> None:
    from revenuechaser.core.providers import unusual_whales
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    monkeypatch.setenv("UNUSUAL_WHALES_API_KEY", "test-key")
    monkeypatch.setattr(unusual_whales, "BASE", "https://uw.test/api")
    monkeypatch.setattr(unusual_whales, "_sleep", lambda _s: None)


def _uw_institutions(http_mock, rows: list[dict]) -> None:
    """UW's institution map as its last read left it, the snapshot of 12 Nov 2026 (frozen Parquet since F31)."""
    uw_frozen_fixture.write_snapshot(date(2026, 11, 12), rows)


def _institution(cik: str, tags: list[str], predecessors: list[dict] = ()) -> dict:
    return {"cik": cik, "name": f"MANAGER {cik}", "tags": tags, "is_hedge_fund": False, "date": "2026-09-30",
            "filing_date": "2026-10-27", "total_value": "1", "share_value": "1",
            "succession": {"predecessors": list(predecessors), "current_holder": None, "succeeded_by": None}}


def _handover(monkeypatch, http_mock, effective: str, also: list[dict] = ()) -> dict:
    """#776 (AON, 2025 Q3 on the live board): HPS (4000002) is succeeded by BlackRock (4000001), which UW lists only
    in BlackRock's ``predecessors``. BlackRock's Q3 holds its own 100, HPS's 300 and 50 bought; 4000003 starts
    reporting and 4000004 really stops."""
    _uw_ready(monkeypatch)
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-14", [
        _f("0004000001-26-000001", 4000001, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 40_000, 100)],
           period="06-30-2026"),
        _f("0004000002-26-000002", 4000002, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 120_000, 300)],
           period="06-30-2026"),
        _f("0004000004-26-000004", 4000004, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 80_000, 200)],
           period="06-30-2026")])
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 180_000, 450)]),
        _f("0004000003-26-000013", 4000003, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 200_000, 500)])])
    e.install(http_mock)
    blackrock = _institution("0004000001", [], [{"cik": "0004000002", "name": "HPS INVESTMENT PARTNERS, LLC",
                                                 "effective_report_date": effective}])
    _uw_institutions(http_mock, [blackrock, *also])
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    return _serve(day="2026-11-20")                              # after the 30 Sep deadline (16 Nov): settled


def _split_book(monkeypatch, http_mock) -> None:
    """MSFT splits 2-for-1 on 3 Aug 2026. 4000001 (a value investor) held 100 before and 200 after: no trade.
    4000002 (untagged) held 100 before and 300 after, and bought 100 AAPL: a buy of 100 MSFT on the new basis."""
    _uw_ready(monkeypatch)
    ox.make_spine(sectors={"MSFT": "Technology"})
    prices_store.put_bars([{"ticker": "MSFT", "session_date": "2026-06-30", "close": 400.0},
                           {"ticker": "MSFT", "session_date": "2026-09-30", "close": 200.0}])
    prices_store.put_action("MSFT", "2026-08-03", "split", 2.0)
    e = ox.Edgar()
    e.add_day("2026-08-14", [
        _f("0004000001-26-000001", 4000001, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 40_000, 100)],
           period="06-30-2026"),
        _f("0004000002-26-000002", 4000002, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 40_000, 100)],
           period="06-30-2026")])
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 40_000, 200)]),
        _f("0004000002-26-000012", 4000002, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 60_000, 300),
                                                         _h("APPLE INC", "037833100", 50_000, 100)])])
    e.install(http_mock)
    _uw_institutions(http_mock, [_institution("0004000001", ["value_investor"])])
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    _serve(day="2026-11-20")


def test_an_exit_whose_filer_omitted_holdings_in_confidence_or_did_not_file_is_counted_apart(monkeypatch, http_mock):
    """ownership_review.md: a position missing for confidential treatment must not read as sold."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-14", [_f(f"000300000{i}-26-00000{i}", 3000000 + i, "2026-08-14",
                                [_h("MICROSOFT CORP", "594918104", 40_000, 100)], period="06-30-2026")
                             for i in range(1, 4)])
    e.add_day("2026-10-27", [
        _f("0003000001-26-000011", 3000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 40_000, 100)],
           confidential=False),
        # 3000002 asked for confidential treatment and left MSFT out; 3000003 has not filed the quarter.
        _f("0003000002-26-000012", 3000002, "2026-10-27", [_h("APPLE INC", "037833100", 23_000, 100)],
           confidential=True)])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    _serve()
    assert _served(f"SELECT cik, period, confidential_omitted FROM {sec13f.TABLE} ORDER BY period, cik") == [
        ("3000001", Q2, None), ("3000002", Q2, None), ("3000003", Q2, None),
        ("3000001", Q3, False), ("3000002", Q3, True)]
    assert _served("SELECT cik, confidential_omitted FROM sec13f_filer_period WHERE period = ? ORDER BY cik",
                   Q3) == [("3000001", False), ("3000002", True)]
    # 3000003 stopped reporting: counted apart, not an exit and not a sale (#732); 3000002 reported and left MSFT
    # out in confidence: an exit, counted as one that may not be a sale.
    assert _served("SELECT holders, exited_holders, exited_confidential, exited_no_filing, sell_flow, stopped_shares "
                   "FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q3) == [(1, 1, 1, 1, 100.0, 100.0)]
    assert _served("SELECT exited_holders, exited_confidential, exited_no_filing FROM sec13f_ticker_period "
                   "WHERE ticker = 'MSFT' AND period = ?", Q2) == [(None, None, None)]


def test_a_filer_that_starts_or_stops_reporting_is_not_a_trade_and_is_listed(monkeypatch, http_mock):
    """#732 (owner, 12 Nov 2026): the flows and new/exited holders count only filers that reported both quarters. A
    first report is not a buy of the whole position and a missing report is not a sale; both are counted apart and
    listed per ticker and settled quarter in ``sec13f_filer_breaks``."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-14", [
        _f("0004000001-26-000001", 4000001, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 40_000, 100)],
           period="06-30-2026"),
        _f("0004000002-26-000002", 4000002, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 120_000, 300)],
           period="06-30-2026")])
    e.add_day("2026-10-27", [
        # 4000001 bought 50; 4000003 files its first report; 4000002 has no report for the quarter.
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 60_000, 150)]),
        _f("0004000003-26-000013", 4000003, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 200_000, 500)])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    _serve(day="2026-11-20")                                     # after the 30 Sep deadline (16 Nov): settled
    assert _served("SELECT holders, new_holders, exited_holders, buy_flow, sell_flow, started_filers, started_shares, "
                   "exited_no_filing, stopped_shares FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?",
                   Q3) == [(2, 0, 0, 50.0, 0.0, 1, 500.0, 1, 300.0)]
    assert _served("SELECT ticker, period, cik, kind, shares FROM sec13f_filer_breaks ORDER BY kind") == [
        ("MSFT", Q3, "4000003", "started", 500.0), ("MSFT", Q3, "4000002", "stopped", 300.0)]
    assert [(r["cik"], r["kind"]) for r in read.filer_breaks_13f(["msft"])] == [("4000003", "started"),
                                                                               ("4000002", "stopped")]
    assert read.filer_breaks_13f(["msft"], periods=[Q2]) == []      # the quarter before Q2 is not in the store


def test_a_filer_succeeded_in_the_quarter_it_stops_is_its_successor_not_a_stop(monkeypatch, http_mock):
    row = _handover(monkeypatch, http_mock, "2026-09-30")
    # BlackRock 450 against its own 100 plus HPS's 300: 50 bought, not 350; only 4000004 stopped.
    assert _served("SELECT holders, new_holders, exited_holders, buy_flow, sell_flow, started_filers, started_shares, "
                   "exited_no_filing, stopped_shares FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?",
                   Q3) == [(2, 0, 0, 50.0, 0.0, 1, 500.0, 1, 200.0)]
    assert _served("SELECT cik, kind, shares FROM sec13f_filer_breaks ORDER BY kind") == [
        ("4000003", "started", 500.0), ("4000004", "stopped", 200.0)]
    assert "1 filers succeeded by another" in row["note"]
    # The quarter before keeps both filers as they reported.
    assert _served("SELECT holders FROM sec13f_ticker_period WHERE ticker = 'MSFT' AND period = ?", Q2) == [(3,)]


def test_a_succession_dated_another_quarter_leaves_the_stop_a_stop(monkeypatch, http_mock):
    """A hand-over UW dates to a quarter the filings do not show is never merged silently (#776): HPS's is dated
    Q2, when both filers still reported, so HPS stays a stop; 4000004's, dated Q3 to 4000003, is taken."""
    other = _institution("0004000003", [], [{"cik": "0004000004", "name": "OLD ADVISERS LLC",
                                             "effective_report_date": "2026-09-30"}])
    row = _handover(monkeypatch, http_mock, "2026-06-30", also=[other])
    assert _served("SELECT cik, kind FROM sec13f_filer_breaks ORDER BY kind, cik") == [("4000002", "stopped")]
    assert "1 filers succeeded by another" in row["note"]


def test_each_investor_type_lists_its_largest_names_and_the_rest_per_quarter(monkeypatch, http_mock):
    """#760: a type is a tag UW gives the filer's CIK (padded to ten digits there, not in a 13F filing), plus ``all``.
    4000001 is a value and an energy investor, 4000002 a value investor, 4000003 untagged. With the top cut to one
    name, the rest is one row with no ticker and every type's quarter adds up to 100 %."""
    _uw_ready(monkeypatch)
    monkeypatch.setattr(serve, "TYPE_TOP", 1)
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000),
                                                         _h("APPLE INC", "037833100", 200_000, 1000)]),
        _f("0004000002-26-000012", 4000002, "2026-10-27", [_h("APPLE INC", "037833100", 600_000, 3000)]),
        _f("0004000003-26-000013", 4000003, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 4_000_000, 10_000)])])
    e.install(http_mock)
    _uw_institutions(http_mock, [_institution("0004000001", ["energy", "value_investor"]),
                                 _institution("0004000002", ["value_investor"]),
                                 _institution("0004000003", ["all"]),                # not a second "all"
                                 _institution("0004000009", ["activist"])])          # files no 13F here
    _thirteen_f(as_of="2026-10-28")
    _serve(day="2026-11-20")
    assert _served("SELECT tag, ticker, rank, value, holders, share, type_value, type_filers, snapshot_date "
                   "FROM sec13f_type_holdings WHERE period = ? ORDER BY tag, rank NULLS LAST", Q3) == [
        ("all", "MSFT", 1, 4_400_000.0, 2, 84.6154, 5_200_000.0, 3, date(2026, 11, 12)),
        ("all", None, None, 800_000.0, None, 15.3846, 5_200_000.0, 3, date(2026, 11, 12)),
        ("energy", "MSFT", 1, 400_000.0, 1, 66.6667, 600_000.0, 1, date(2026, 11, 12)),
        ("energy", None, None, 200_000.0, None, 33.3333, 600_000.0, 1, date(2026, 11, 12)),
        ("value_investor", "AAPL", 1, 800_000.0, 2, 66.6667, 1_200_000.0, 2, date(2026, 11, 12)),
        ("value_investor", None, None, 400_000.0, None, 33.3333, 1_200_000.0, 2, date(2026, 11, 12))]
    assert [(r["ticker"], r["share"]) for r in read.type_holdings_13f(["Value_Investor"], periods=[Q3])] == [
        ("AAPL", 66.6667), (None, 33.3333)]
    assert read.type_holdings_13f(["activist"]) == []


def _adv(advisers: list[dict], filers: list[dict]) -> None:
    """``sec/adv``'s two Parquet files as its run writes them (#1653), from the given rows."""
    from revenuechaser.rcdata.build.ownership import adv
    con = base.scratch_con()
    try:
        base.rows_table(con, "a", adv.ADVISER, [{c: None for c, _ in adv.ADVISER} | r for r in advisers])
        base.write_parquet(con, "SELECT * FROM a", adv.adviser_path())
        base.rows_table(con, "f", adv.FILER, [{c: None for c, _ in adv.FILER} | r for r in filers])
        base.write_parquet(con, "SELECT * FROM f", adv.filer_path())
    finally:
        con.close()


def test_our_own_labels_join_uws_tags_with_their_origin(monkeypatch, http_mock):
    """#1653: a filer whose adviser runs a hedge fund in Form ADV (joined by the CRD on its 13F cover) is a
    ``hedge_fund`` beside UW's frozen tags; each row of ``sec13f_filer_type`` says where it came from, and the
    type tables read one row per filer and tag."""
    _uw_ready(monkeypatch)
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)]),
        _f("0004000002-26-000012", 4000002, "2026-10-27", [_h("APPLE INC", "037833100", 600_000, 3000)])])
    e.install(http_mock)
    _uw_institutions(http_mock, [_institution("0004000002", ["value_investor"])])
    _adv([{"crd": "105", "hedge": True, "private_equity": False},
          {"crd": "106", "sec_number": "801-6", "hedge": False, "private_equity": True}],
         [{"cik": "4000002", "crd": "105"}, {"cik": "4000001", "sec_number": "801-6"}])
    _thirteen_f(as_of="2026-10-28")
    _serve(day="2026-11-20")
    assert _served("SELECT cik, tag, origin FROM sec13f_filer_type ORDER BY cik, tag") == [
        ("4000001", "private_equity", "sec/adv"),
        ("4000002", "hedge_fund", "sec/adv"), ("4000002", "value_investor", "uw/frozen")]
    assert _served("SELECT tag, ticker FROM sec13f_type_holdings WHERE period = ? AND ticker IS NOT NULL "
                   "AND tag <> 'all' ORDER BY tag", Q3) == [
        ("hedge_fund", "AAPL"), ("private_equity", "MSFT"), ("value_investor", "AAPL")]
    assert read.institution_tags("4000002") == ["hedge_fund (sec/adv)", "value_investor"]


def test_hedge_fund_needs_private_funds_to_be_the_advisers_business(monkeypatch, http_mock):
    """avo, 6 Dec 2026 ("Tamam daraltalım"): one hedge fund beside a large registered book (UBS AM, First Trust) is no
    hedge fund manager. 4000001's private funds are a tenth of its RAUM: out; 4000002's are most of it and
    4000003 is an exempt reporting adviser: in. The other ADV types are not narrowed."""
    _uw_ready(monkeypatch)
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)]),
        _f("0004000002-26-000012", 4000002, "2026-10-27", [_h("APPLE INC", "037833100", 600_000, 3000)]),
        _f("0004000003-26-000013", 4000003, "2026-10-27", [_h("APPLE INC", "037833100", 300_000, 1500)])])
    e.install(http_mock)
    _adv([{"crd": "201", "hedge": True, "private_equity": True, "exempt": False, "raum": 1000.0, "private_gav": 100.0},
          {"crd": "202", "hedge": True, "exempt": False, "raum": 1000.0, "private_gav": 900.0},
          {"crd": "203", "hedge": True, "exempt": True, "private_gav": 50.0}],
         [{"cik": "4000001", "crd": "201"}, {"cik": "4000002", "crd": "202"}, {"cik": "4000003", "crd": "203"}])
    _thirteen_f(as_of="2026-10-28")
    _serve(day="2026-11-20")
    assert _served("SELECT cik, tag FROM sec13f_filer_type WHERE origin = 'sec/adv' ORDER BY cik, tag") == [
        ("4000001", "private_equity"), ("4000002", "hedge_fund"), ("4000003", "hedge_fund")]


def test_a_split_between_two_quarters_is_not_a_buy(monkeypatch, http_mock):
    """#253 (owner's decision E, 16 Nov 2026): the quarter before is put on the quarter's share basis with the
    prices store's split factor before the buy or sell is taken. Before, 4000001's 100 -> 200 read as a buy of 100
    and the flow was 300; ``shares`` stays as filed."""
    _split_book(monkeypatch, http_mock)
    assert _served("SELECT period, shares, buy_flow, sell_flow FROM sec13f_ticker_period WHERE ticker = 'MSFT' "
                   "ORDER BY period") == [(Q2, 200.0, None, None), (Q3, 500.0, 100.0, 0.0)]


def test_each_investor_types_sector_split_and_dollar_flow_per_quarter(monkeypatch, http_mock):
    """#788 A2: the type's portfolio by the spine's sector (a ticker with none is Unclassified), and its dollars
    bought and sold: per filer and ticker the split-adjusted change at the quarter's 13F price (MSFT $200, AAPL
    $500), over the filers that reported both quarters. Q2 has no quarter before in the store: no flow row."""
    _split_book(monkeypatch, http_mock)
    assert _served("SELECT tag, sector, value, share, tickers, filers, snapshot_date FROM sec13f_type_sector "
                   "WHERE period = ? ORDER BY tag, value DESC", Q3) == [
        ("all", "Technology", 100_000.0, 66.6667, 1, 2, date(2026, 11, 12)),
        ("all", "Unclassified", 50_000.0, 33.3333, 1, 1, date(2026, 11, 12)),
        ("value_investor", "Technology", 40_000.0, 100.0, 1, 1, date(2026, 11, 12))]
    assert _served("SELECT tag, period, bought, sold, net, filers FROM sec13f_type_flow ORDER BY tag, period") == [
        ("all", Q3, 70_000.0, 0.0, 70_000.0, 2), ("value_investor", Q3, 0.0, 0.0, 0.0, 1)]
    assert [r["sector"] for r in read.type_sector_13f(["Value_Investor"], periods=[Q3])] == ["Technology"]
    assert [(r["tag"], r["net"]) for r in read.type_flow_13f()] == [("all", 70_000.0), ("value_investor", 0.0)]
    assert read.type_flow_13f(["activist"]) == [] and read.type_sector_13f(periods=[]) == []
    # #779: the UW tags shown beside a filer's own style, matched on the CIK without its leading zeros.
    assert read.institution_tags("4000001") == ["value_investor"] and read.institution_tags("4000002") == []


def test_a_quarter_still_arriving_lists_no_breaks(monkeypatch, http_mock):
    """Before its deadline every filer that has not filed yet would read as stopped: no rows until it settles."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    e = ox.Edgar()
    e.add_day("2026-08-14", [
        _f("0004000002-26-000002", 4000002, "2026-08-14", [_h("MICROSOFT CORP", "594918104", 120_000, 300)],
           period="06-30-2026")])
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 60_000, 150)])])
    e.install(http_mock)
    _thirteen_f(as_of="2026-10-28")
    _thirteen_f(mode="backfill", **{"from": "2026-08-14", "to": "2026-08-14"})
    _serve(day="2026-10-28")
    assert _served("SELECT count(*) FROM sec13f_filer_breaks") == [(0,)]


def test_short_interest_joins_the_newest_settled_short_interest_to_each_session(monkeypatch, http_mock):
    monkeypatch.setenv("RC_FINRA_API_BASE", "https://finra.test")
    day = "2026-10-15"
    ox.Finra({day: [ox.finra_row("MSFT", day, 50_000_000), ox.finra_row("BFA", day, 120_000),
                    ox.finra_row("BRK.B", day, 9_000_000, dtc=2.5)]}).install(http_mock)
    fake = ox.FakeFtp(ox.ibkr_file())
    fake.sessions = []
    monkeypatch.setattr(ibkr, "_ftp_factory", fake)
    monkeypatch.setattr(ibkr, "_now", lambda: NOON_NY)
    monkeypatch.setenv("RC_IBKR_SHORT_FTP_HOST", "ftp.ibkr.test")
    ox.make_spine()
    base.run_request({"dataset": finra.NAME, "params": {"as_of": "2026-10-28"}})
    base.run_request({"dataset": ibkr.NAME, "params": {"as_of": "2026-10-28"}}, sleep=lambda s: None)
    with serving.open_read("ownership") as con:
        cols = [r[0] for r in con.execute("DESCRIBE short_interest").fetchall()]
        rows = con.execute("SELECT ticker, session_date, market_date, short_interest, days_to_cover, fee_rate, "
                           "rebate_rate, short_shares_available FROM short_interest "
                           "ORDER BY ticker, session_date").fetchall()
    assert cols == ["ticker", "session_date", "market_date", "short_interest", "si_float", "total_float",
                    "days_to_cover", "fee_rate", "rebate_rate", "short_shares_available", "payload", "source",
                    "fetched_at", "run_id", "run_at"]
    # #252: 15 Oct's numbers are published on the seventh business day after it (26 Oct), after the close, so the
    # first session that sees them is 27 Oct, not 15 Oct.
    oct15, oct27, oct28 = date(2026, 10, 15), date(2026, 10, 27), date(2026, 10, 28)
    assert rows == [
        ("AAPL", oct28, None, None, None, 0.25, 3.3383, 10_000_000.0),
        ("BF-A", oct27, oct15, 120_000.0, 1.5, None, None, None),
        ("BRK-B", oct27, oct15, 9_000_000.0, 2.5, None, None, None),
        ("BRK-B", oct28, oct15, 9_000_000.0, 2.5, 0.25, 3.1, 3_500_000.0),
        ("GME", oct28, None, None, None, 16.0, -12.5, 150_000.0),
        ("MSFT", oct27, oct15, 50_000_000.0, 1.5, None, None, None)]
    finra_rows = read.finra_short_interest(["brk-b", "MSFT"])
    assert [(r["ticker"], r["settlement_date"], r["current_short"]) for r in finra_rows] == [
        ("BRK-B", oct15, 9_000_000), ("MSFT", oct15, 50_000_000)]
    assert read.finra_short_interest(["MSFT"], end=date(2026, 10, 14)) == []
    assert [(r["ticker"], r["available"]) for r in read.shortable(["GME", "AAPL"])] == [("AAPL", 10_000_000),
                                                                                        ("GME", 150_000)]
    assert {r["session_date"] for r in read.shortable()} == {oct28}
    assert read.shortable(session=date(2026, 10, 27)) == []


def test_a_listed_bank_is_no_public_company_even_through_a_line_with_no_sector(monkeypatch, http_mock):
    """#1653, v8 after-snapshot (5 Dec 2026): ``public_companies`` ("Public Non-Finance") excludes a Financial
    Services issuer. JPM's preferred and ETN lines carry no sector, and the rule read each spine row, so one such
    row let the bank in. The issuer is excluded when any of its rows is Financial Services; a non-financial issuer
    with an unclassified line stays in."""
    _uw_ready(monkeypatch)
    tickers = (*ox.SPINE_TICKERS, "BNK", "BNK-PA", "ACME", "ACME-W")
    ciks = {**ox.SPINE_CIKS, "BNK": "0004000001", "BNK-PA": "0004000001", "ACME": "0004000002",
            "ACME-W": "0004000002"}
    ox.make_spine(tickers=tickers, ciks=ciks, sectors={"BNK": "Financial Services", "ACME": "Technology"})
    with duckdb.connect(str(serving.live_path("spine"))) as con:
        con.execute("ALTER TABLE security ADD COLUMN sic TEXT")
        con.execute("UPDATE security SET sic = '6020' WHERE ticker = 'BNK'")
        con.execute("UPDATE security SET sic = '7372' WHERE ticker = 'ACME'")
    e = ox.Edgar()
    e.add_day("2026-10-27", [
        _f("0004000001-26-000011", 4000001, "2026-10-27", [_h("MICROSOFT CORP", "594918104", 400_000, 1000)]),
        _f("0004000002-26-000012", 4000002, "2026-10-27", [_h("APPLE INC", "037833100", 600_000, 3000)])])
    e.install(http_mock)
    _uw_institutions(http_mock, [_institution("0004000009", ["activist"])])          # files no 13F here
    _thirteen_f(as_of="2026-10-28")
    _serve(day="2026-11-20")
    assert _served("SELECT cik, tag, origin FROM sec13f_filer_type WHERE tag = 'public_companies'") == [
        ("4000002", "public_companies", "derived/13f")]


def _split(tmp_path, monkeypatch, symbols: str, factors: str, pos: str) -> list:
    """``_split`` from a hand-made live prices file holding ``symbols`` and ``factors`` (SQL VALUES rows), for the
    ``_pos`` rows ``pos``."""
    path = tmp_path / "prices.duckdb"
    with duckdb.connect(str(path)) as p:
        p.execute("CREATE TABLE security_symbol (security_id TEXT, symbol TEXT, cik TEXT, valid_from DATE, "
                  "valid_to DATE, source TEXT)")
        p.execute(f"INSERT INTO security_symbol VALUES {symbols}")
        p.execute("CREATE TABLE adj_factor (security_id TEXT, valid_from DATE, valid_to DATE, split_factor DOUBLE, "
                  "tr_factor DOUBLE, events INTEGER)")
        p.execute(f"INSERT INTO adj_factor VALUES {factors}")
        p.execute("CREATE TABLE price_bar_daily (security_id TEXT, session_date DATE)")
        p.execute("INSERT INTO price_bar_daily SELECT DISTINCT security_id, DATE '2026-12-01' FROM security_symbol")
    monkeypatch.setattr(serving, "live_path", lambda kind: path)
    con = duckdb.connect()
    try:
        con.execute(f"CREATE TEMP TABLE _pos AS SELECT * FROM (VALUES {pos}) t(ticker, period)")
        serve._splits(con)
        return con.execute("SELECT period, factor FROM _split ORDER BY period").fetchall()
    finally:
        con.close()


def test_a_renamed_tickers_split_factor_is_that_of_the_security_it_named_then(tmp_path, monkeypatch):
    """#2273 item 18 (MR01 K2-F1): AMZE was 040428:01's symbol until 2 Jan 2025 (AMZED since). The split factor was
    looked up through current symbols only, so AMZE's quarters got factor 1 and a 1-for-8 reverse split read as a sale
    (AMZE sell 427,870 on the 13 Dec copy)."""
    assert _split(tmp_path, monkeypatch,
                  "('040428:01', 'AMZE', NULL, '2021-12-14', '2025-01-02', 'x'), "
                  "('040428:01', 'AMZED', NULL, '2025-01-02', NULL, 'x')",
                  "('040428:01', NULL, '2024-11-15', 8.0, 8.0, 1), ('040428:01', '2024-11-15', NULL, 1.0, 1.0, 0)",
                  "('AMZE', DATE '2024-09-30'), ('AMZE', DATE '2024-12-31')") == [
        (date(2024, 9, 30), 8.0), (date(2024, 12, 31), 1.0)]


def test_a_reused_symbols_split_factor_is_that_of_todays_security(tmp_path, monkeypatch):
    """Fable review r1 F6: a 13F ticker is today's name, so the current row (step 0) beats an older security that
    held the symbol at the quarter end (step 1); swapping the two steps gives 2.0 here."""
    assert _split(tmp_path, monkeypatch,
                  "('000001:01', 'GOLD', NULL, '2000-01-01', '2025-01-01', 'x'), "
                  "('000002:01', 'GOLD', NULL, '2025-01-01', NULL, 'x')",
                  "('000001:01', NULL, '2025-06-01', 2.0, 2.0, 1), ('000002:01', NULL, NULL, 1.0, 1.0, 0)",
                  "('GOLD', DATE '2024-09-30')") == [(date(2024, 9, 30), 1.0)]


def test_a_symbol_that_ended_between_two_quarter_ends_keeps_its_one_securitys_factor(tmp_path, monkeypatch):
    """Fable review r1 F6: OLDZ ended on 15 Nov 2024 and named one security only; its 31 Dec holdings were filed under
    it still, so step 2 gives that security's factor, not 1."""
    assert _split(tmp_path, monkeypatch,
                  "('000003:01', 'OLDZ', NULL, '2020-01-01', '2024-11-15', 'x'), "
                  "('000003:01', 'NEWZ', NULL, '2024-11-15', NULL, 'x')",
                  "('000003:01', NULL, '2025-06-01', 3.0, 3.0, 1), ('000003:01', '2025-06-01', NULL, 1.0, 1.0, 0)",
                  "('OLDZ', DATE '2024-12-31')") == [(date(2024, 12, 31), 3.0)]


def _tags_world(was_biotech: list[str]) -> duckdb.DuckDBPyConnection:
    """A connection as ``_tags`` finds it on a per-quarter derive: ``sec13f_filer_period`` whole, ``_held`` only the
    read quarter 2026-06-30, and the live file's labels as ``_was_sec13f_filer_type``. Filer 1 last filed 2020-09-30
    (not read); filer 2's newest quarter is 2026-09-30 (not read) and its read 2026-06-30 book is all biotech."""
    con = duckdb.connect()
    con.execute("CREATE TABLE sec13f_filer_period AS SELECT * FROM (VALUES ('1', DATE '2020-09-30'), "
                "('2', DATE '2026-06-30'), ('2', DATE '2026-09-30')) t(cik, period)")
    tickers = [f"BIO{i}" for i in range(serve.BIOTECH_NAMES)]
    con.execute("CREATE TEMP TABLE _held (cik TEXT, period DATE, cusip TEXT, value DOUBLE)")
    con.executemany("INSERT INTO _held VALUES ('2', DATE '2026-06-30', ?, 100.0)", [[t] for t in tickers])
    con.execute("CREATE TABLE sec13f_cusip_map (cusip TEXT, period DATE, ticker TEXT, map_source TEXT)")
    con.executemany("INSERT INTO sec13f_cusip_map VALUES (?, DATE '2026-06-30', ?, 'wrds/sec_idhist')",
                    [[t, t] for t in tickers])
    con.execute("CREATE TEMP TABLE _sp_issuer (cik TEXT, ticker TEXT, sic TEXT, sector TEXT)")
    con.executemany("INSERT INTO _sp_issuer VALUES (?, ?, ?, 'Health Care')",
                    [[str(9000 + i), t, serve.BIOTECH_SIC[0]] for i, t in enumerate(tickers)])
    con.execute(f"CREATE TABLE _was_{serve.FILER_TYPE_TABLE} (cik TEXT, tag TEXT, origin TEXT, as_of DATE)")
    if was_biotech:  # DuckDB's executemany refuses an empty list
        con.executemany(f"INSERT INTO _was_{serve.FILER_TYPE_TABLE} VALUES (?, 'biotech', ?, DATE '2026-12-01')",
                        [[c, serve.ORIGIN_13F] for c in was_biotech])
    return con


def test_a_per_quarter_derive_keeps_the_biotech_label_of_a_filer_whose_newest_quarter_it_did_not_read(tmp_path,
                                                                                                      monkeypatch):
    """#2273 item 23 (MR01 P5-F2): ``_tags`` took each filer's newest quarter from ``_held``, which a per-quarter
    derive fills with the quarters it reads only, while ``sec13f_filer_type`` is rebuilt whole: filer 1 (newest quarter
    not read) lost its label, and filer 2 was labelled from an older quarter's book."""
    from revenuechaser.rcdata.build.ownership import adv
    monkeypatch.setattr(adv, "adviser_path", lambda: tmp_path / "no-adv.parquet")
    con = _tags_world(["1"])
    try:
        serve.OwnershipServe._tags(con, date(2026, 12, 17))
        assert con.execute(f"SELECT cik FROM {serve.FILER_TYPE_TABLE} WHERE tag = 'biotech' ORDER BY cik"
                           ).fetchall() == [("1",)]
    finally:
        con.close()


def test_a_delisted_dated_ticker_stays_out_of_the_biotech_share(tmp_path, monkeypatch):
    """#2452: serving 13 names a CUSIP no spine row holds by Compustat's dated owner (``compustat/owner_dated``,
    CELG, ALXN ...). Such a symbol has no spine row, so no SIC: it entered the share's denominator only and six
    filers fell under ``BIOTECH_SHARE``. Filer 3 holds ten biotech names ($1,000) and a dated symbol ($1,500): it
    stays labelled (red on base: 0.40). Filer 4 holds the same ten and a ticker named from the spine with no
    ``_sp_issuer`` row (an ETF, $1,500): that one still counts, so filer 4 is not labelled."""
    from revenuechaser.rcdata.build.ownership import adv
    monkeypatch.setattr(adv, "adviser_path", lambda: tmp_path / "no-adv.parquet")
    con = _tags_world([])
    try:
        con.execute("INSERT INTO sec13f_filer_period VALUES ('3', DATE '2026-06-30'), ('4', DATE '2026-06-30')")
        tickers = [f"BIO{i}" for i in range(serve.BIOTECH_NAMES)]
        for cik in ("3", "4"):
            con.executemany(f"INSERT INTO _held VALUES ('{cik}', DATE '2026-06-30', ?, 100.0)", [[t] for t in tickers])
        con.execute("INSERT INTO _held VALUES ('3', DATE '2026-06-30', 'DEAD', 1500.0), "
                    "('4', DATE '2026-06-30', 'FUND', 1500.0)")
        con.execute(f"INSERT INTO sec13f_cusip_map VALUES ('DEAD', DATE '2026-06-30', 'CELG', '{serve.DATED}'), "
                    "('FUND', DATE '2026-06-30', 'XBI', 'spine/security')")
        serve.OwnershipServe._tags(con, date(2026, 12, 19))
        assert con.execute(f"SELECT cik FROM {serve.FILER_TYPE_TABLE} WHERE tag = 'biotech' AND cik IN ('3', '4') "
                           "ORDER BY cik").fetchall() == [("3",)]
    finally:
        con.close()


def _list_13f(quarters: dict[str, list[str]]) -> None:
    """The SEC's 13(f) list of each quarter, holding these CUSIPs."""
    sec13f_list.raw_dir().mkdir(parents=True, exist_ok=True)
    for quarter, cusips in quarters.items():
        (sec13f_list.raw_dir() / f"{quarter}.txt").write_bytes(
            b"".join(f"{c} {'ISSUER':<30}{'COM':<39}E\n".encode() for c in cusips))
    sec13f_list.DATASET.to_parquet_all(base.RunContext(run_id="l1", dataset=sec13f_list.NAME), [])


def test_a_share_that_becomes_reportable_is_not_a_buy(monkeypatch, http_mock):
    """#2664: AZN's ordinary share entered the 13(f) list in 2026 Q1 and 455m shares read as bought. Here AAPL enters it
    in Q3, held by two filers before; four more write their 250 for the first time. MSFT, listed all along, trades."""
    monkeypatch.setattr(sec, "_shared_pace", lambda: True)
    monkeypatch.setenv("RC_HTTP_CONTACT", "ops@example.org")
    ox.make_spine()
    msft, aapl = "594918104", "037833100"
    e = ox.Edgar()
    for n, (day, period, late) in enumerate([("2026-05-14", "03-31-2026", 0), ("2026-08-14", "06-30-2026", 0),
                                              ("2026-10-27", "09-30-2026", 250)]):
        e.add_day(day, [_f(f"000500000{i}-26-0000{n}{i}", 5000000 + i, day, [
            _h("MICROSOFT CORP", msft, 40_000 * (n + 1), 100 * (n + 1)),
            *([_h("APPLE INC", aapl, 200.0 * shares, shares)] if (shares := late if i > 2 else 10) else [])],
            period=period) for i in range(1, 7)])
    e.install(http_mock)
    for day in ("2026-05-14", "2026-08-14", "2026-10-27"):
        _thirteen_f(mode="backfill", **{"from": day, "to": day})
    _list_13f({"2026q1": [msft], "2026q2": [msft], "2026q3": [msft, aapl]})
    _serve(day="2026-11-20")
    flow = ("SELECT shares, holders, new_holders, exited_holders, buy_flow, sell_flow, breadth_chg "
            "FROM sec13f_ticker_period WHERE ticker = ? AND period = ?")
    assert _served(flow, "AAPL", Q3) == [(1020.0, 6, None, None, None, None, None)]
    assert _served(flow, "AAPL", Q2) == [(20.0, 2, 0, 0, 0.0, 0.0, 0.0)]
    assert _served(flow, "MSFT", Q3) == [(1800.0, 6, 0, 0, 600.0, 0.0, 0.0)]
    assert _served("SELECT bought, sold, filers FROM sec13f_type_flow WHERE tag = 'all' AND period = ?",
                   Q3) == [(240_000.0, 0.0, 6)]
    assert _served("SELECT * FROM sec13f_filer_breaks") == [("AAPL", Q3, "", None, "reportable", 1020.0)]
    assert [(r["ticker"], r["kind"]) for r in read.filer_breaks_13f(["AAPL", "MSFT"])] == [("AAPL", "reportable")]
    assert len(read.filer_breaks_13f(["AAPL"], [Q3], "reportable")) == 1
    assert read.filer_breaks_13f(["AAPL"], [Q3], "started") == []


def test_only_a_share_held_while_off_the_list_became_reportable():
    """#2664: which listings count. BACK left the list and came back (#2849, PNI); OLDLINE held its ADS under
    ``LINE_MOVES`` (AZN); RENUMBERED held another listed CUSIP the quarter before (a CUSIP change, its flow is right);
    IPO was held by nobody two quarters before; ONE had one filer; CARRIED bought little (XOM's new CUSIP); LATE kept
    its holders (SEAT, listed late); LONG has been on the list since the first one, which itself marks nothing."""
    _list_13f({"2025q4": ["111111111", "222222222", "555555555", "GGGGGGGGG"],
               "2026q1": ["111111111", "222222222", "555555555"], "2026q2": ["111111111", "222222222", "555555555"],
               "2026q3": ["AAAAAAAAA", "BBBBBBBBB", "CCCCCCCCC", "DDDDDDDDD", "EEEEEEEEE", "FFFFFFFFF", "GGGGGGGGG",
                          "555555555"]})
    q1 = date(2026, 3, 31)
    rows = [(c, p, t, "spine/security", h) for c, t, held in [
        ("AAAAAAAAA", "OLDLINE", (2, 2, 9)), ("BBBBBBBBB", "RENUMBERED", (2, 2, 9)), ("CCCCCCCCC", "IPO", (0, 3, 9)),
        ("DDDDDDDDD", "ONE", (1, 1, 9)), ("EEEEEEEEE", "CARRIED", (2, 2, 9)), ("FFFFFFFFF", "LATE", (2, 8, 9)),
        ("GGGGGGGGG", "BACK", (2, 2, 9)), ("555555555", "LONG", (5, 5, 5)), ("222222222", "RENUMBERED", (9, 9, 0))]
        for p, h in zip((q1, Q2, Q3), held) if h]
    rows.append(("111111111", Q2, "OLDLINE", serve.MOVED, 50))
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE sec13f_cusip_map (cusip TEXT, period DATE, ticker TEXT, map_source TEXT, "
                    "holders INT)")
        con.executemany("INSERT INTO sec13f_cusip_map VALUES (?, ?, ?, ?, ?)", rows)
        con.execute("CREATE TABLE _tot AS SELECT DISTINCT ticker, period, 100.0 AS shares FROM sec13f_cusip_map")
        con.execute("CREATE TABLE _flow AS SELECT ticker, period, if(ticker = 'CARRIED', 5.0, 60.0) AS buy, "
                    "0.0 AS sell FROM _tot")
        con.execute("CREATE TABLE _sp_security (ticker TEXT, cusip TEXT)")
        con.execute("CREATE TABLE _split (ticker TEXT, period DATE, last DATE)")
        serve._newly_reportable(con)
        assert con.execute("SELECT * FROM _reportable ORDER BY ticker").fetchall() == [("BACK", Q3), ("OLDLINE", Q3)]
        path = base.sql_path(sec13f_list.parquet_path())        # without the list of the quarter before: no verdict
        con.execute(f"CREATE TABLE lists AS SELECT * FROM read_parquet({path}) WHERE quarter <> '2026q2'")
        con.execute(f"COPY lists TO {path} (FORMAT parquet)")
        serve._newly_reportable(con)
        assert con.execute("SELECT * FROM _reportable").fetchall() == []
    finally:
        con.close()


def test_a_share_that_leaves_the_list_and_still_trades_is_not_sold():
    """#2849: MOVED left the list in Q3 and trades over the counter (Telefonica's ADS, 2026 Q1); EMPTY too, and nobody
    reports it any more. GONE was taken over: no spine row has its CUSIP, its exits stay. KEPT lost few of its filers,
    RECUT holds a new listed CUSIP. AWAY left in Q2 and is back in Q3: both quarters are marked, the return on the
    holders of Q1, as one filer alone reported it in Q2. TAKEN was taken over too and the spine still has its CUSIP: its
    last price is before the quarter's end (#3171), MOVED's is after it, and no price at all proves nothing (EMPTY)."""
    _list_13f({"2026q1": ["AAAAAAAAA", "BBBBBBBBB", "CCCCCCCCC", "DDDDDDDDD", "EEEEEEEEE", "FFFFFFFFF", "HHHHHHHHH"],
               "2026q2": ["AAAAAAAAA", "BBBBBBBBB", "CCCCCCCCC", "DDDDDDDDD", "EEEEEEEEE", "HHHHHHHHH"],
               "2026q3": ["FFFFFFFFF", "GGGGGGGGG"]})
    q1 = date(2026, 3, 31)
    held = [("AAAAAAAAA", "MOVED", (9, 9, 2)), ("BBBBBBBBB", "EMPTY", (9, 9, 0)), ("CCCCCCCCC", "GONE", (9, 9, 1)),
            ("DDDDDDDDD", "KEPT", (9, 9, 4)), ("EEEEEEEEE", "RECUT", (9, 9, 0)), ("GGGGGGGGG", "RECUT", (0, 0, 9)),
            ("FFFFFFFFF", "AWAY", (9, 1, 9)), ("HHHHHHHHH", "TAKEN", (9, 9, 1))]
    con = duckdb.connect()
    try:
        con.execute("CREATE TABLE sec13f_cusip_map (cusip TEXT, period DATE, ticker TEXT, map_source TEXT, "
                    "holders INT)")
        con.executemany("INSERT INTO sec13f_cusip_map VALUES (?, ?, ?, 'spine/security', ?)",
                        [(c, p, t, n) for c, t, ns in held for p, n in zip((q1, Q2, Q3), ns) if n])
        con.execute("CREATE TABLE _tot AS SELECT DISTINCT ticker, period, 20.0 AS shares FROM sec13f_cusip_map")
        con.execute("CREATE TABLE _flow AS SELECT ticker, unnest([DATE '2026-06-30', DATE '2026-09-30']) AS period, "
                    "20.0 AS buy, 80.0 AS sell FROM (SELECT DISTINCT ticker FROM sec13f_cusip_map)")
        con.execute("CREATE TABLE _sp_security AS SELECT DISTINCT ticker, cusip FROM sec13f_cusip_map "
                    "WHERE ticker <> 'GONE'")
        con.execute("CREATE TABLE _split AS SELECT * FROM (VALUES ('TAKEN', DATE '2026-06-30', DATE '2026-08-14'), "
                    "('MOVED', DATE '2026-06-30', DATE '2026-10-20'), ('EMPTY', DATE '2026-06-30', NULL)) "
                    "t(ticker, period, last)")
        serve._newly_reportable(con)
        assert con.execute("SELECT * FROM _reportable ORDER BY ALL").fetchall() == [
            ("AWAY", Q2), ("AWAY", Q3), ("EMPTY", Q3), ("MOVED", Q3)]
        con.execute("UPDATE _flow SET sell = 5.0 WHERE ticker = 'MOVED'")               # hardly anything reads as sold
        serve._newly_reportable(con)
        assert ("MOVED", Q3) not in con.execute("SELECT * FROM _reportable").fetchall()
        con.execute("DELETE FROM _split WHERE ticker = 'MOVED'")  # no price after the quarter yet
        serve._newly_reportable(con)
        assert ("TAKEN", Q3) in con.execute("SELECT * FROM _reportable").fetchall()
    finally:
        con.close()
