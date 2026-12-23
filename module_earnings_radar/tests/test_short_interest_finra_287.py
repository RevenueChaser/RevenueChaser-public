"""#287 (owner's B, 9 Nov 2026): R5 scores FINRA's twice-monthly settlement short interest from the ownership store.

``store_reads.short_interest`` reads ``finra_short_interest`` (shares short, days to cover), the float from the prices
store and the borrow fee from IBKR's daily snapshot. The age limit is in calendar days of the settlement date, the
series' own terms, not trading sessions; nothing is asked of UW.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from revenuechaser.core import calendar
from revenuechaser.module_earnings_radar import store_reads, stored_inputs
from revenuechaser.rcdata import read
from revenuechaser.rcdata.needs import catalog

TODAY = date(2026, 11, 9)
SETTLED = date(2026, 10, 15)
FEE_SESSION = date(2026, 11, 6)        # the Friday before Monday 9 Nov: the latest complete session at the open


def _finra(ticker, day, short, dtc, symbol=None):
    return {"ticker": ticker, "symbol": symbol or ticker, "settlement_date": day, "current_short": short,
            "days_to_cover": dtc}


@pytest.fixture
def store(monkeypatch):
    """Fakes for the five ``rcdata.read`` calls; each fake honours the bounds it is asked for.

    The clock is pinned to ``TODAY`` through the one clock seam (``core.calendar._now``), because the age limit is
    counted from New York's today: ``SETTLED`` is 25 days before ``TODAY``, but 36 before 20 Nov 2026, so the one
    test that does not pass ``today=`` (the board's warm step) started failing on ``main`` that day by the calendar
    alone.
    """
    s = {"finra": [], "ids": {}, "floats": [], "fees": [], "splits": {}, "asked": {}}

    def finra(tickers, start=None, end=None):
        s["asked"]["finra"] = (sorted(tickers), start, end)
        return [r for r in s["finra"] if r["ticker"] in set(tickers)
                and (start is None or r["settlement_date"] >= start) and (end is None or r["settlement_date"] <= end)]

    monkeypatch.setattr(read, "finra_short_interest", finra)
    monkeypatch.setattr(read, "security_ids", lambda tickers: {t: s["ids"][t] for t in tickers if t in s["ids"]})
    monkeypatch.setattr(read, "shares", lambda ids, measure=None, start=None, end=None:
                        [r for r in s["floats"] if r["security_id"] in set(ids) and measure in (None, r["measure"])])
    monkeypatch.setattr(read, "_split_factors", lambda ids: {i: s["splits"][i] for i in ids if i in s["splits"]})
    monkeypatch.setattr(read, "shortable", lambda tickers=None, session=None:
                        [r for r in s["fees"] if r["ticker"] in set(tickers)])
    monkeypatch.setattr(read, "dataset_status", lambda dataset: "ok")
    monkeypatch.setattr(calendar, "latest_complete_session", lambda *a, **k: FEE_SESSION)
    monkeypatch.setattr(calendar, "_now", lambda: datetime(TODAY.year, TODAY.month, TODAY.day, 17, 0,
                                                           tzinfo=timezone.utc))      # 12:00 New York on TODAY
    return s


def test_the_newest_settlement_gives_si_of_float_days_to_cover_and_the_borrow_fee(store):
    store["finra"] = [_finra("AAPL", SETTLED - timedelta(days=15), 1_000_000, 2.0),
                      _finra("AAPL", SETTLED, 3_000_000, 4.5)]
    store["ids"] = {"AAPL": "sec:1"}
    store["floats"] = [{"security_id": "sec:1", "measure": "float", "as_of": date(2026, 9, 1), "value": 20_000_000.0},
                       {"security_id": "sec:1", "measure": "float", "as_of": date(2026, 10, 1), "value": 10_000_000.0}]
    store["fees"] = [{"ticker": "AAPL", "session_date": FEE_SESSION, "fee_rate": 0.25}]

    rows, note = store_reads.short_interest(["aapl"], today=TODAY)

    assert rows == {"AAPL": {"si_pct": pytest.approx(30.0), "si_basis": "float", "days_to_cover": 4.5, "borrow_fee": 0.25,
                             "settlement_date": "2026-10-15"}}
    assert note["stored"] is True
    assert note["source_as_of"] == "2026-10-15"
    assert note["source"] == store_reads.SHORT_SOURCE
    assert "settlement 2026-10-15" in note["label"]


def test_a_settlement_older_than_the_age_limit_is_not_read(store):
    limit = store_reads.MAX_AGE_DAYS["short_interest"]
    store["finra"] = [_finra("AAPL", TODAY - timedelta(days=limit), 1, 1.0),
                      _finra("MSFT", TODAY - timedelta(days=limit + 1), 1, 1.0)]

    rows, note = store_reads.short_interest(["AAPL", "MSFT"], today=TODAY)

    assert list(rows) == ["AAPL"]
    assert store["asked"]["finra"] == (["AAPL", "MSFT"], TODAY - timedelta(days=limit), TODAY)
    assert "1 of 2" in note["label"]


def test_no_float_leaves_si_out_but_keeps_days_to_cover(store):
    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]

    rows, _ = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows["AAPL"]["si_pct"] is None
    assert rows["AAPL"]["days_to_cover"] == 4.5
    assert rows["AAPL"]["borrow_fee"] is None


def test_a_borrow_fee_from_an_old_snapshot_is_not_read(store):
    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]
    store["fees"] = [{"ticker": "AAPL", "session_date": date(2026, 10, 1), "fee_rate": 9.0}]

    rows, _ = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows["AAPL"]["borrow_fee"] is None


def test_the_row_of_the_ticker_s_own_symbol_wins_a_tie(store):
    store["finra"] = [_finra("BRK-B", SETTLED, 5, 1.0, symbol="BRK.B"), _finra("BRK-B", SETTLED, 7, 2.0)]

    rows, _ = store_reads.short_interest(["BRK-B"], today=TODAY)

    assert rows["BRK-B"]["days_to_cover"] == 2.0


def test_a_store_error_is_not_stored_and_never_a_live_read(store, monkeypatch):
    monkeypatch.setattr(read, "finra_short_interest", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("busy")))

    rows, note = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows == {}
    assert note["stored"] is False
    assert "read failed" in note["label"]


def test_the_need_counts_calendar_days_of_the_settlement_date():
    need = catalog.NEEDS["ownership.short_interest"]
    assert (need.max_lag, need.max_lag_unit) == (35, catalog.DAYS)
    assert store_reads.MAX_AGE_DAYS["short_interest"] == 35




# ── the board's warm step ──

def test_the_run_warms_r5_from_the_ownership_store(store):
    from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline

    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]
    p = EarningsPipeline(["AAPL", "MSFT"], cal_meta={})
    p._spine_gics = {}

    cache = p._warm_short_interest()

    assert cache["AAPL"]["days_to_cover"] == 4.5
    assert p.input_sources["short_interest"] == {"stored": 1, "missing": 1, "source_as_of": "2026-10-15"}
    assert "settlement 2026-10-15" in p.input_sources["short_interest_note"]


# ── the card says how old the figure is, in the series' own terms ──

def test_the_squeeze_reason_names_the_settlement_day():
    from revenuechaser.module_earnings_radar.rules import rule5_positioning

    r = rule5_positioning.score(short_interest_pct_float=25.0, short_as_of="2026-10-15")
    assert r.reasons == ["squeeze fuel: short interest 25.0% · FINRA settled 15 Oct"]
    assert r.raw_metrics["si_as_of"] == "2026-10-15"

    r = rule5_positioning.score(short_interest_pct_float=25.0)
    assert r.reasons == ["squeeze fuel: short interest 25.0%"]
    assert "si_as_of" not in r.raw_metrics


def test_a_failing_float_or_fee_read_keeps_the_finra_figures(store, monkeypatch):
    """The float and the fee are extras: a prices or IBKR read that fails leaves si% and the fee out, not the row."""
    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]
    monkeypatch.setattr(read, "security_ids", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no table")))
    monkeypatch.setattr(read, "shortable", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no table")))

    rows, note = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows["AAPL"] == {"si_pct": None, "si_basis": None, "days_to_cover": 4.5, "borrow_fee": None, "settlement_date": "2026-10-15"}
    assert note["stored"] is True


def test_without_a_float_si_is_of_the_shares_outstanding_and_says_so(store):
    """The live prices store held no float on 9 Nov 2026 (0 rows), only the SEC cover's shares outstanding."""
    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]
    store["ids"] = {"AAPL": "sec:1"}
    store["floats"] = [{"security_id": "sec:1", "measure": "outstanding", "as_of": date(2026, 10, 30),
                        "value": 15_000_000.0}]

    rows, _ = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows["AAPL"]["si_pct"] == pytest.approx(20.0)
    assert rows["AAPL"]["si_basis"] == "outstanding"


def test_a_float_wins_over_the_shares_outstanding(store):
    store["finra"] = [_finra("AAPL", SETTLED, 3_000_000, 4.5)]
    store["ids"] = {"AAPL": "sec:1"}
    store["floats"] = [{"security_id": "sec:1", "measure": "outstanding", "as_of": date(2026, 10, 30), "value": 15e6},
                       {"security_id": "sec:1", "measure": "float", "as_of": date(2026, 9, 1), "value": 10e6}]

    rows, _ = store_reads.short_interest(["AAPL"], today=TODAY)

    assert rows["AAPL"]["si_pct"] == pytest.approx(30.0)
    assert rows["AAPL"]["si_basis"] == "float"


@pytest.mark.parametrize("yahoo_day", [date(2026, 10, 30), date(2026, 11, 6)])
def test_tradingviews_float_wins_over_yahoos_of_the_same_day_or_newer(store, yahoo_day):
    """#1413: Yahoo is only the check. WATR on 27 Nov 2026: Yahoo 5,776 shares, TradingView 17,865,241. Guard in the
    same red-first test: a name TradingView does not have still reads Yahoo's newest (AAPL here)."""
    store["finra"] = [_finra("WATR", SETTLED, 1_786_524, 4.5), _finra("AAPL", SETTLED, 3_000_000, 4.5)]
    store["ids"] = {"WATR": "sec:1", "AAPL": "sec:2"}
    store["floats"] = [{"security_id": "sec:1", "measure": "float", "as_of": date(2026, 10, 30),
                        "value": 17_865_241.0, "source": "tradingview/float"},
                       {"security_id": "sec:1", "measure": "float", "as_of": yahoo_day, "value": 5_776.0,
                        "source": "yfinance/float"},                    # ``read.shares`` order: the day, then the source
                       {"security_id": "sec:2", "measure": "float", "as_of": date(2026, 10, 1), "value": 20e6,
                        "source": "yfinance/float"},
                       {"security_id": "sec:2", "measure": "float", "as_of": yahoo_day, "value": 10e6,
                        "source": "yfinance/float"}]

    rows, _ = store_reads.short_interest(["WATR", "AAPL"], today=TODAY)

    assert rows["WATR"]["si_pct"] == pytest.approx(10.0, abs=0.01)
    assert (rows["AAPL"]["si_pct"], rows["AAPL"]["si_basis"]) == (pytest.approx(30.0), "float")


def test_a_split_between_the_settlement_and_the_float_s_day_puts_both_on_one_basis(store):
    """BLNK, 1-for-30 on 11 Dec 2026: FINRA's count was pre-split, TradingView's float post-split, so the board read
    333 %. A 2-for-1 split goes the other way (AAPL), and a float of before the split is on FINRA's basis (WATR)."""
    split = date(2026, 10, 26)

    def factor(f):
        return [{"security_id": "x", "valid_from": None, "valid_to": split, "split_factor": f}]

    store["finra"] = [_finra(t, SETTLED, 3_000_000, 4.5) for t in ("BLNK", "AAPL", "WATR")]
    store["ids"] = {"BLNK": "sec:1", "AAPL": "sec:2", "WATR": "sec:3"}
    store["splits"] = {"sec:1": factor(30.0), "sec:2": factor(0.5), "sec:3": factor(30.0)}
    store["floats"] = [{"security_id": i, "measure": "float", "as_of": day, "value": v, "source": "tradingview/float"}
                       for i, day, v in (("sec:1", date(2026, 11, 6), 1e6), ("sec:2", date(2026, 11, 6), 60e6),
                                         ("sec:3", date(2026, 10, 16), 30e6))]

    rows, _ = store_reads.short_interest(["BLNK", "AAPL", "WATR"], today=TODAY)

    assert {t: r["si_pct"] for t, r in rows.items()} == {
        "BLNK": pytest.approx(10.0), "AAPL": pytest.approx(10.0), "WATR": pytest.approx(10.0)}


def test_a_float_not_restated_for_the_split_stays_on_finras_basis(store):
    """FULC, 22 Dec 2026: TradingView still served 73.8 million shares after the split day, so dividing FINRA's count
    by the split read 0.41 % for 12.2 %. BLNK's float did change, so it is on the new basis."""
    split = date(2026, 10, 26)
    factor = [{"security_id": "x", "valid_from": None, "valid_to": split, "split_factor": 30.0}]
    store["finra"] = [_finra("FULC", SETTLED, 9_000_000, 4.5), _finra("BLNK", SETTLED, 9_000_000, 4.5)]
    store["ids"] = {"FULC": "sec:1", "BLNK": "sec:2"}
    store["splits"] = {"sec:1": factor, "sec:2": factor}
    store["floats"] = [{"security_id": i, "measure": "float", "as_of": day, "value": v, "source": "tradingview/float"}
                       for i, day, v in (("sec:1", date(2026, 10, 23), 74e6), ("sec:1", date(2026, 10, 27), 75e6),
                                         ("sec:1", date(2026, 11, 6), 75e6), ("sec:2", date(2026, 10, 23), 75e6),
                                         ("sec:2", date(2026, 11, 6), 2.5e6))]

    rows, _ = store_reads.short_interest(["FULC", "BLNK"], today=TODAY)

    assert {t: r["si_pct"] for t, r in rows.items()} == {"FULC": pytest.approx(12.0), "BLNK": pytest.approx(12.0)}


def test_a_float_is_converted_only_by_the_splits_its_own_history_shows(store):
    """The shapes of 22 Dec 2026, a 1-for-20 split. MOVED: the float changed, but not by the split's ratio, so it is
    still pre-split (KAPA); FINRA's count belongs to the float before it (4 million). SETTLED: FINRA's count is already
    post-split, the float is not (CHAI).
    BOTH: the float was restated days after the split, and an older 1-for-3 split has its period last, as
    ``read._split_factors`` gives the one with no start (BLNK read as empty)."""
    split = date(2026, 10, 26)

    def factor(day):
        return [{"security_id": "x", "valid_from": None, "valid_to": day, "split_factor": 20.0}]

    store["finra"] = [_finra("MOVED", SETTLED, 1_000_000, 4.5), _finra("SETTLED", SETTLED, 50_000, 4.5),
                      _finra("BOTH", SETTLED, 1_000_000, 4.5)]
    store["ids"] = {"MOVED": "sec:1", "SETTLED": "sec:2", "BOTH": "sec:3"}
    store["splits"] = {"sec:1": factor(split), "sec:2": factor(SETTLED), "sec:3": [
        {"security_id": "x", "valid_from": date(2020, 1, 2), "valid_to": split, "split_factor": 20.0},
        {"security_id": "x", "valid_from": None, "valid_to": date(2020, 1, 2), "split_factor": 60.0}]}
    store["floats"] = [{"security_id": i, "measure": "float", "as_of": day, "value": v, "source": "tradingview/float"}
                       for i, day, v in (("sec:1", date(2026, 10, 12), 4e6), ("sec:1", date(2026, 11, 6), 10e6),
                                         ("sec:2", date(2026, 10, 12), 10e6), ("sec:2", date(2026, 11, 6), 10e6),
                                         ("sec:3", date(2026, 10, 12), 10e6), ("sec:3", date(2026, 10, 28), 9e6),
                                         ("sec:3", date(2026, 11, 6), 0.5e6))]

    rows, _ = store_reads.short_interest(["MOVED", "SETTLED", "BOTH"], today=TODAY)

    assert {t: r["si_pct"] for t, r in rows.items()} == {
        "MOVED": pytest.approx(25.0), "SETTLED": pytest.approx(10.0), "BOTH": pytest.approx(10.0)}


def test_shares_sold_after_the_split_are_not_in_the_settlement_s_float(store):
    """ABTS, 22 Dec 2026: a 1-for-22 after the settlement, and the float fell only 3.4 times because shares were sold in
    between. The last float from before the split is the one FINRA's count belongs to. A name with no split keeps its
    newest float."""
    split = date(2026, 10, 26)
    store["finra"] = [_finra("ABTS", SETTLED, 1_000_000, 4.5), _finra("PLAIN", SETTLED, 1_000_000, 4.5)]
    store["ids"] = {"ABTS": "sec:1", "PLAIN": "sec:2"}
    store["splits"] = {"sec:1": [{"security_id": "x", "valid_from": None, "valid_to": split, "split_factor": 22.0}]}
    store["floats"] = [{"security_id": i, "measure": "float", "as_of": day, "value": v, "source": "tradingview/float"}
                       for i in ("sec:1", "sec:2")
                       for day, v in ((date(2026, 10, 12), 8e6), (date(2026, 10, 23), 10e6), (date(2026, 11, 6), 3e6))]

    rows, _ = store_reads.short_interest(["ABTS", "PLAIN"], today=TODAY)

    assert rows["ABTS"]["si_pct"] == pytest.approx(10.0)
    assert rows["PLAIN"]["si_pct"] == pytest.approx(100 / 3)


def test_a_float_with_more_than_all_of_it_short_is_not_used(store):
    """GEF-B, 22 Dec 2026: TradingView's 214,024 shares read 230 %, Yahoo's 26.7 million 1.84 %. With no float left,
    the percentage is empty and FINRA's days to cover stay (IMCC, only Yahoo's float, 140 %)."""
    store["finra"] = [_finra("GEF-B", SETTLED, 492_000, 7.3), _finra("IMCC", SETTLED, 140_000, 1.0)]
    store["ids"] = {"GEF-B": "sec:1", "IMCC": "sec:2"}
    store["floats"] = [{"security_id": "sec:1", "measure": "float", "as_of": date(2026, 11, 6), "value": 214_024.0,
                        "source": "tradingview/float"},
                       {"security_id": "sec:1", "measure": "float", "as_of": date(2026, 11, 6), "value": 26.7e6,
                        "source": "yfinance/float"},
                       {"security_id": "sec:2", "measure": "float", "as_of": date(2026, 11, 6), "value": 100_000.0,
                        "source": "yfinance/float"}]

    rows, _ = store_reads.short_interest(["GEF-B", "IMCC"], today=TODAY)

    assert (rows["GEF-B"]["si_pct"], rows["GEF-B"]["si_basis"]) == (pytest.approx(1.84, abs=0.01), "float")
    assert (rows["IMCC"]["si_pct"], rows["IMCC"]["si_basis"], rows["IMCC"]["days_to_cover"]) == (None, None, 1.0)


def test_the_reason_names_shares_outstanding_when_that_was_the_base():
    from revenuechaser.module_earnings_radar.rules import rule5_positioning

    r = rule5_positioning.score(short_interest_pct_float=25.0, short_as_of="2026-10-15", si_basis="outstanding")
    assert r.reasons == ["squeeze fuel: short interest 25.0% of shares outstanding · FINRA settled 15 Oct"]
