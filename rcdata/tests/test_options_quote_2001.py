"""Issue #2001: ``option_quote`` (options schema 6), projection & repair scan, ``read.option_quotes``,
``options.quotes`` need, and the Implied Probability board reading Alpaca chains with UW fallback."""
from __future__ import annotations

import math
from datetime import date

from revenuechaser.module_oipd import engine, opd_math
from revenuechaser.module_watchlists import store as wl_store
from revenuechaser.rcdata import needs, read, serving
from revenuechaser.rcdata.build import base
from revenuechaser.rcdata.build.options import alpaca_chain as ac
from revenuechaser.rcdata.build.options import tables
from revenuechaser.rcdata.needs import boards

# Tuesday 8 Dec 2026: EST (UTC-5), so 16:00 NY = 21:00:00Z and 16:15 NY = 21:15:00Z.
SESSION = date(2026, 12, 8)
PREV_SESSION = date(2026, 12, 7)
UW_SESSION = date(2026, 12, 4)
EXPIRY = date(2027, 1, 15)
OI_DATE = date(2026, 12, 7)


def _occ(root: str, expiry: date, right: str, strike: float) -> str:
    return f"{root}{expiry:%y%m%d}{right}{int(round(strike * 1000)):08d}"


def _chain_rows(session: date, ticker: str, spot: float, *, quote_at: str,
                expiry: date = EXPIRY, missing_oi_strikes: tuple[float, ...] = (),
                fetched_at: float = 1_000.0) -> list[dict]:
    """Alpaca-chain-shaped contract rows suitable for ``ALPACA_OPTION_CHAIN`` Parquet."""
    T = (expiry - session).days / 365.0
    r = 0.04
    F = spot * math.exp(r * T)
    out: list[dict] = []
    for k in range(80, 122, 2):
        strike = float(k)
        for right in ("C", "P"):
            price = opd_math.black76_price(F, strike, T, r, 0.25, right)
            bid = round(price * 0.99, 4)
            ask = round(price * 1.01, 4)
            out.append({
                "session_date": session,
                "ticker": ticker,
                "contract": _occ(ticker, expiry, right, strike),
                "expiry": expiry,
                "right": right,
                "strike": strike,
                "bid": bid,
                "ask": ask,
                "mid": round((bid + ask) / 2.0, 4),
                "quote_at": quote_at,
                "quote_age_s": 60.0,
                "quote_stale": False,
                "last_price": round(price, 4),
                "day_volume": 10,
                "open_interest": None if strike in missing_oi_strikes else 100,
                "oi_date": OI_DATE,
                "spot": spot,
                "iv": 0.25,
                "delta": 0.5 if right == "C" else -0.5,
                "gamma": 0.02,
                "greeks_by": "ours",
                "source": "alpaca",
                "source_as_of": session,
                "fetched_at": fetched_at,
                "run_id": "r1",
                "observed": True,
            })
    return out


def _write_chain(session: date, name: str, rows: list[dict]) -> None:
    base.upsert_partition(rows, ac.ALPACA_OPTION_CHAIN.schema,
                          list(ac.ALPACA_OPTION_CHAIN.key), ac.parquet_path(session, name))


def _write_plan(session: date, names_list: list[str], etfs_list: list[str] | None) -> None:
    doc: dict = {"session_date": session.isoformat(), "names": names_list}
    if etfs_list is not None:
        doc["etfs"] = etfs_list
    base.write_raw_json(ac.plan_path(session), doc)


def _write_uw_eod(session: date, ticker: str, spot: float, *, expiry: date = EXPIRY) -> None:
    T = (expiry - session).days / 365.0
    r = 0.04
    F = spot * math.exp(r * T)
    eod_rows = []
    for k in range(80, 122, 2):
        strike = float(k)
        for right in ("C", "P"):
            price = opd_math.black76_price(F, strike, T, r, 0.25, right)
            eod_rows.append({
                "session_date": session,
                "ticker": ticker,
                "option_symbol": _occ(ticker, expiry, right, strike),
                "expiry": expiry,
                "strike": strike,
                "option_type": "call" if right == "C" else "put",
                "days_to_expiry": (expiry - session).days,
                "nbbo_bid": round(price * 0.99, 4),
                "nbbo_ask": round(price * 1.01, 4),
                "last_price": round(price, 4),
                "implied_volatility": 0.25,
                "open_interest": 100,
                "volume": 10,
                "delta": 0.5 if right == "C" else -0.5,
                "last_tape_time": f"{session.isoformat()}T20:00:00Z",
                "source": "uw",
                "source_as_of": session,
                "fetched_at": 500.0,
                "run_id": "uw1",
                "observed": True,
            })
    tables.upsert(tables.LIST_SOURCE, tables.OPTION_EOD, eod_rows)
    tables.upsert(tables.LIST_SOURCE, tables.OPTION_DAILY, [{
        "session_date": session, "ticker": ticker, "close": spot,
        "source": "uw", "source_as_of": session, "fetched_at": 500.0, "run_id": "uw1", "observed": True,
    }])


def _build_options(table_names=None) -> dict[str, int]:
    with serving.build("options") as b:
        counts = tables.build_tables(b.con, list(tables.TABLES) if table_names is None else list(table_names))
        b.swap(counts)
    return counts


def test_alpaca_parquet_to_options_build_to_read_to_oipd_engine_fits_expiries():
    wl_store.job_set("option", "AAPL", True, by="test")
    wl_store.job_set("option", "SPY", True, by="test")
    _write_plan(SESSION, ["AAPL", "SPY", "OUTSIDE"], ["SPY"])
    _write_chain(SESSION, "AAPL", _chain_rows(SESSION, "AAPL", 100.0,
                                              quote_at="2026-12-08T20:59:00Z",
                                              missing_oi_strikes=(80.0, 82.0)))
    _write_chain(SESSION, "SPY", _chain_rows(SESSION, "SPY", 100.0,
                                             quote_at="2026-12-08T21:10:00Z"))
    _write_chain(SESSION, "OUTSIDE", _chain_rows(SESSION, "OUTSIDE", 100.0,
                                                 quote_at="2026-12-08T20:59:00Z"))

    ctx = base.RunContext(run_id="r1", dataset=ac.NAME, sleep=lambda s: None)
    ac.DATASET.to_parquet_all(ctx, [])
    counts = _build_options()
    assert counts["option_quote"] == 42 * 2

    aapl_rows = read.option_quotes("AAPL")
    assert len(aapl_rows) == 42
    assert {r["quote_cutoff"] for r in aapl_rows} == {"2026-12-08T16:00:00-05:00"}
    assert sum(1 for r in aapl_rows if r["open_interest"] is None) == 4, "NULL OI stays NULL, never 0"
    assert {r["oi_date"] for r in aapl_rows} == {OI_DATE}
    assert {r["spot"] for r in aapl_rows} == {100.0}

    spy_rows = read.option_quotes("SPY")
    assert len(spy_rows) == 42
    assert {r["quote_cutoff"] for r in spy_rows} == {"2026-12-08T16:15:00-05:00"}

    assert read.option_quotes("OUTSIDE") == [], "a name outside the served set is not written"

    aapl = engine.build("AAPL")
    assert aapl["error"] is None and len(aapl["expiries"]) == 1
    assert aapl["asof"] == SESSION.isoformat() and aapl["spot"] == 100.0
    assert "Alpaca indicative quotes; spot is the 16:00 close" in aapl["source"]
    assert "option quotes to 16:15" not in aapl["source"]
    assert OI_DATE.isoformat() in aapl["source"] and "without OI" in aapl["source"]
    assert aapl["names"] == ["AAPL", "SPY"]

    spy = engine.build("SPY")
    assert spy["error"] is None and len(spy["expiries"]) == 1
    assert "Alpaca indicative quotes; spot is the 16:00 close" in spy["source"]
    assert "option quotes to 16:15" in spy["source"]


def test_repair_scan_projects_every_date_folder_and_repairs_missing_names():
    wl_store.job_set("option", "AAPL", True, by="test")
    wl_store.job_set("option", "SPY", True, by="test")
    _write_plan(PREV_SESSION, ["AAPL"], [])
    _write_chain(PREV_SESSION, "AAPL", _chain_rows(PREV_SESSION, "AAPL", 99.0, quote_at="2026-12-07T20:55:00Z"))
    _write_plan(SESSION, ["AAPL", "SPY"], ["SPY"])
    _write_chain(SESSION, "AAPL", _chain_rows(SESSION, "AAPL", 100.0, quote_at="2026-12-08T20:55:00Z"))
    _write_chain(SESSION, "SPY", _chain_rows(SESSION, "SPY", 100.0, quote_at="2026-12-08T21:10:00Z"))

    # Simulate a previous pass that wrote only AAPL into option_quote for SESSION before dying.
    partial = ac.quote_rows_from_parquet(ac.parquet_path(SESSION, "AAPL"), "2026-12-08T16:00:00-05:00")
    tables.upsert(ac.SOURCE, tables.OPTION_QUOTE, partial)

    ctx = base.RunContext(run_id="r2", dataset=ac.NAME, sleep=lambda s: None)
    ac.DATASET.to_parquet_all(ctx, [])
    _build_options()

    assert len(read.option_quotes("AAPL", PREV_SESSION)) == 42
    assert len(read.option_quotes("AAPL", SESSION)) == 42
    assert len(read.option_quotes("SPY", SESSION)) == 42


def test_served_names_includes_reporting_names_and_excludes_spx(monkeypatch):
    wl_store.job_set("option", "AAPL", True, by="test")
    monkeypatch.setattr(read, "earnings_events", lambda **kw: [{"ticker": "EARN", "confirmed": False},
                                                              {"ticker": "THIN", "confirmed": False}])
    _write_plan(SESSION, ["AAPL", "EARN", "THIN", "SPX", "OUTSIDE"], [])
    for sym in ("AAPL", "EARN", "SPX", "OUTSIDE"):
        _write_chain(SESSION, sym, _chain_rows(SESSION, sym, 100.0, quote_at="2026-12-08T20:55:00Z"))
    # THIN: served, but every quote is stamped after the stock close, so no expiry of it could be fitted.
    _write_chain(SESSION, "THIN", _chain_rows(SESSION, "THIN", 100.0, quote_at="2026-12-08T21:10:00Z"))

    ctx = base.RunContext(run_id="r3", dataset=ac.NAME, sleep=lambda s: None)
    ac.DATASET.to_parquet_all(ctx, [])
    _build_options()

    assert read.option_quote_tickers() == ["AAPL", "EARN", "THIN"]
    assert read.option_quotes("SPX") == [] and read.option_quotes("OUTSIDE") == []
    # The board's list leaves out the name with no fittable expiry (avo, 10 Dec 2026); it is still served.
    assert read.option_quote_tickers(6) == ["AAPL", "EARN"]
    assert engine.list_names() == ["AAPL", "EARN"]
    assert "enough quotes" in engine.build("THIN")["error"]


def test_plan_without_etfs_key_leaves_session_unprojected_and_reports_it():
    wl_store.job_set("option", "AAPL", True, by="test")
    wl_store.job_set("option", "SPY", True, by="test")
    _write_plan(SESSION, ["AAPL", "SPY"], None)
    _write_chain(SESSION, "AAPL", _chain_rows(SESSION, "AAPL", 100.0, quote_at="2026-12-08T20:55:00Z"))
    _write_chain(SESSION, "SPY", _chain_rows(SESSION, "SPY", 100.0, quote_at="2026-12-08T21:10:00Z"))

    ctx = base.RunContext(run_id="r4", dataset=ac.NAME, sleep=lambda s: None)
    out = ac.DATASET.to_parquet_all(ctx, [])
    assert out == []
    assert not tables.partition_path(ac.SOURCE, "option_quote", SESSION).exists()
    assert any("etfs" in n for n in ctx.notes)
    assert "etfs" in ac.report(ctx, SESSION)


def test_option_eod_rows_and_sources_unchanged_and_board_falls_back_per_session():
    wl_store.job_set("option", "AAPL", True, by="test")
    wl_store.job_set("option", "LEGACY", True, by="test")
    _write_uw_eod(UW_SESSION, "AAPL", 98.0)
    _write_uw_eod(UW_SESSION, "LEGACY", 95.0)
    _write_plan(SESSION, ["AAPL"], [])
    _write_chain(SESSION, "AAPL", _chain_rows(SESSION, "AAPL", 100.0, quote_at="2026-12-08T20:55:00Z"))

    ctx = base.RunContext(run_id="r5", dataset=ac.NAME, sleep=lambda s: None)
    ac.DATASET.to_parquet_all(ctx, [])
    _build_options()

    # UW tables, rows, sources and owners stay untouched.
    assert tables.OPTION_EOD.sources == (tables.LIST_SOURCE, tables.SCREENER_SOURCE)
    assert tables.OPTION_EOD.owner is None
    assert tables.OPTION_DAILY.sources == (tables.LIST_SOURCE,)
    assert read.DATASET_OF_TABLE["option_eod"] == "uw/option_list"
    assert read.DATASET_OF_TABLE["option_daily"] == "uw/option_list"
    assert len(read.option_chain("AAPL", UW_SESSION)) == 42
    assert len(read.option_chain("LEGACY", UW_SESSION)) == 42

    # Session omitted: option_quote wins when the name has any row there; else option_eod.
    p_alpaca = engine.build("AAPL")
    assert p_alpaca["asof"] == SESSION.isoformat() and "Alpaca" in p_alpaca["source"]
    assert p_alpaca["spot"] == 100.0 and len(p_alpaca["expiries"]) == 1

    p_legacy = engine.build("LEGACY")
    assert p_legacy["asof"] == UW_SESSION.isoformat() and "Unusual Whales" in p_legacy["source"]
    assert p_legacy["spot"] == 95.0 and len(p_legacy["expiries"]) == 1

    # Session given: falls back to option_eod for that date when option_quote does not hold it.
    p_hist = engine.build("AAPL", session=UW_SESSION.isoformat())
    assert p_hist["asof"] == UW_SESSION.isoformat() and "Unusual Whales" in p_hist["source"]
    assert p_hist["spot"] == 98.0 and len(p_hist["expiries"]) == 1


def test_option_quotes_missing_table_ok_and_needs_registration():
    # A live file built before options 6 lacks option_quote: no catalog error.
    _build_options(["option_eod"])
    assert read.option_quotes("AAPL") == []
    assert read.option_quote_tickers() == []

    assert read.DATASET_OF_TABLE["option_quote"] == "alpaca/option_chain"
    assert read.KIND_OF_TABLE["option_quote"] == "options"
    need = needs.NEEDS["options.quotes"]
    assert need.reader is read.option_quotes
    assert need.table == "option_quote" and need.providers == ("alpaca",)
    assert "options.quotes" in boards.PLANNED_READS["module_oipd"]
    assert "earnings.options" not in boards.PLANNED_READS["module_oipd"]
    assert "earnings_options" not in boards.read_calls("module_oipd")
    assert boards.unplanned_reads("module_oipd") == ()
