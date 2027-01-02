"""The boards' written files for the tests of ``/api/company/v2``: the invented runs the v2 screens' own samples hold, put
where a job writes them, with one company, NWND, on every board. LONE is known and on none; no name is a real company."""
from __future__ import annotations

import copy
import gzip
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from revenuechaser.app import company, runners
from revenuechaser.core import ownership, reporting_common, v2_envelope, v2_parts
from revenuechaser.module_earnings_radar import pipeline
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_leaps import board as leaps_board
from revenuechaser.module_relatedness import report as relatedness_report
from revenuechaser.module_relatedness import themes
from revenuechaser.module_sec_13f import v2_split as sec13f_split
from revenuechaser.module_value_chain import layout as value_chain_layout
from revenuechaser.module_value_chain import report as value_chain_report
from revenuechaser.rcdata import ops, read
from revenuechaser.rcdata.tests import universe_store

WEB = Path(__file__).resolve().parents[2] / "v2" / "web" / "src"
SAMPLE = WEB / "ticker" / "ticker.sample.json"
TICKER = "NWND"
SECURITY = "figi:NWND"
LATEST = {
    "module_comovement": "COMOVEMENT_LATEST", "module_value_chain": "VALUE_CHAIN_LATEST",
    "module_relatedness": "RELATEDNESS_LATEST", "module_asymmetric_growth": "ASYMMETRIC_GROWTH_LATEST",
    "module_swing_potential": "SWING_LATEST", "module_fundamentals": "FUNDAMENTALS_LATEST", "module_sec_13f": "SEC_13F_LATEST",
}
EDGES = [{"src": TICKER, "dst_ticker": t, "dst_name": t, "relation": r, "snippet": ""}
         for t, r in (("FBKM", "supplier"), ("CNTS", "customer"), ("ADVW", "customer"))]
FILINGS = [{"ticker": t, "name": f"{t} Inc", "sector": "Technology", "industry": "Semiconductors", "index": [], "theme_ids": [],
            "form": "10-K", "filed": "2026-02-20", "quality": "ok"} for t in (TICKER, "FBKM", "CNTS", "ADVW")]


def sample(name: str) -> dict:
    return json.loads((WEB / f"{name}.sample.json").read_text(encoding="utf-8"))


def write(board: str, data, parts: dict | None = None, *, asof: str | None = "2026-12-22", layout=None, run_id="run1",
          part_run: str | None = None) -> None:
    """One board's envelope and parts, by the writers' own builders and file names."""
    html = getattr(runners, LATEST[board])
    envelope = v2_envelope.build(board, data, run_id=run_id, layout=layout, asof=asof)
    html.parent.mkdir(parents=True, exist_ok=True)
    for path, blob in v2_parts.build_all(html, {**envelope, "run_id": part_run or run_id}, parts or {}).items():
        path.write_bytes(blob)
    v2_envelope.envelope_path(html).write_bytes(gzip.compress(json.dumps(envelope, **v2_envelope.JSON_ARGS).encode("utf-8")))


def boards() -> dict[str, dict]:
    """``{board: write()'s arguments}`` of a whole run of every board."""
    ag, swing, fund, sec, rel = (sample(f"{n}") for n in ("screener/ag", "screener/swing", "screener/fundamentals",
                                                          "sec13f/sec13f", "relatedness/relatedness"))
    fund_data = copy.deepcopy(fund["data"])
    fund_data["rows"][3]["ticker"] = TICKER
    row, series = (copy.deepcopy(sec["parts"]["rows-002"][k]["ALDR"]) for k in ("rows", "series"))
    peers = copy.deepcopy(rel["parts"]["peers-07a"]["tickers"]["ALDR"])
    other_row, other_series = (sec["parts"]["rows-002"][k]["GALE"] for k in ("rows", "series"))       # a shard holds several
    chain = {"as_of": "2026-12-06", "edges": EDGES, "filings": FILINGS}
    return {
        "module_comovement": {"data": sample("comovement/comovement")["runs"]["residual"]},
        "module_value_chain": {"data": value_chain_report.board_payload(chain), "parts": value_chain_layout.graph_parts(chain)},
        "module_relatedness": {"data": rel["data"], "parts": {relatedness_report.peers_part_key(TICKER): {
            "tickers": {**rel["parts"]["peers-1e1"]["tickers"], TICKER: peers}}}},
        "module_asymmetric_growth": {"data": ag["envelope"]["data"], "parts": {"ag-head": ag["head"]}, "layout": ag["envelope"]["layout"]},
        "module_swing_potential": {"data": swing["envelope"]["data"], "parts": {"swing-head": swing["head"]},
                                   "layout": swing["envelope"]["layout"]},
        "module_fundamentals": {"data": fund_data, "layout": fund["layout"]},
        "module_sec_13f": {"data": sec["data"], "asof": None, "parts": {sec13f_split.bucket_key(TICKER): {
            "rows": {"GALE": other_row, TICKER: [TICKER, *row[1:]]}, "series": {"GALE": other_series, TICKER: series}}}},
    }


def leaps(names) -> dict:
    """The sample's session with its NVDA contracts as NWND's, cut to ``names`` as the store read cuts it."""
    data = copy.deepcopy(sample("leaps/leaps")["newest"])
    for r in data["rows"]:
        r["t"] = {"NVDA": TICKER}.get(r["t"], r["t"])
    return {**data, "rows": [r for r in data["rows"] if r["t"] in names]}


def bars(tickers, start=None, end=None, basis="split") -> pd.DataFrame:
    """300 daily sessions of NWND up to 22 Dec 2026, one point up each day."""
    assert basis == "split"
    days = pd.bdate_range(end=date(2026, 12, 22), periods=300) if TICKER in tickers else []
    return pd.DataFrame({"ticker": TICKER, "security_id": SECURITY, "session_date": days, "close": [100.0 + i for i in range(len(days))],
                         "open": [99.5 + i for i in range(len(days))],
                         "high": [101.0 + i for i in range(len(days))], "low": [99.0 + i for i in range(len(days))],
                         "volume": [1000.0] * len(days)})


#: The return of each calendar month, in percent, of the years before ``bars``, the latest first, over and over.
MOVES = (4, -7, 2, 11, -3, 6, 1, -12, 5, 9, -1, 3, -4, 8, 2, -6, 17, 1, -2, 24, -9, 5, 3, -5, 7)


def long_bars(tickers, start=None, end=None, basis="split") -> pd.DataFrame:
    """``bars``, and for a read without a start the years since 15 November 2019 before them: each month ends one of ``MOVES``
    above the last, in one step on its first session."""
    near = bars(tickers, start, end, basis)
    if start is not None or near.empty:
        return near
    days = pd.bdate_range("2019-11-15", near["session_date"].iloc[0] - pd.Timedelta(days=1))
    close, month, out = 100.0, 0, []
    for day, before in zip(days[::-1], days[::-1][1:].append(days[:1])):
        out.append(close)
        if day.month != before.month:
            close, month = close / (1 + MOVES[month % len(MOVES)] / 100), month + 1
    far = pd.DataFrame({"session_date": days, "close": out[::-1]}).assign(
        ticker=TICKER, security_id=SECURITY, open=lambda f: f["close"], high=lambda f: f["close"], low=lambda f: f["close"], volume=1000.0)
    return pd.concat([far, near], ignore_index=True)


def analyst_actions(tickers, start=None, end=None) -> list[dict]:
    """NWND's analyst actions, by moment: a raise, two cuts, a new coverage, a grade without a target, three firms within one
    hour, a target from before the split of 9 March 2026 and a firm that only spoke then."""
    lines = [("Alder Research", "2026-01-15T14:02:00", "Buy", "Buy", "main", 1600.0, 1500.0),
             ("Quill & Partners", "2026-02-03T12:30:00", "Hold", "Buy", "down", 1400.0, 1700.0),
             ("Birch Securities", "2026-04-21T11:45:10", "Overweight", "Overweight", "reit", 290.0, 290.0),
             ("Cedar Bank", "2026-05-27T20:41:00", "Buy", "Neutral", "up", 330.0, 240.0),
             ("Alder Research", "2026-05-27T20:55:00", "Buy", "Buy", "main", 345.0, 300.0),
             ("Dunlin Capital", "2026-05-27T21:10:00", "Hold", "Hold", "main", 260.0, 225.0),
             ("Elm Street Research", "2026-08-12T13:00:00", "Buy", "", "init", 410.0, None),
             ("Birch Securities", "2026-08-26T20:30:00", "Overweight", "Overweight", "main", 400.0, 290.0),
             ("Fenland Advisers", "2026-09-30T10:15:00", "Sell", "Hold", "down", None, None),
             ("Cedar Bank", "2026-11-19T21:20:00", "Buy", "Buy", "main", 460.0, 330.0),
             ("Dunlin Capital", "2026-11-19T21:34:00", "Hold", "Hold", "main", 350.0, 260.0),
             ("Alder Research", "2026-11-20T01:05:00", "Buy", "Buy", "main", 480.0, 345.0),
             ("Dunlin Capital", "2026-12-16T12:10:00", "Hold", "Hold", "main", 340.0, 350.0)]
    return [{"cik": "1", "ticker": TICKER, "graded_at": datetime.fromisoformat(at), "graded_on": date.fromisoformat(at[:10]) - timedelta(days=at[11:13] < "05"),
             "firm": firm, "to_grade": to, "from_grade": before, "action": action, "target_action": None, "target": target, "prior_target": prior,
             "source": "yfinance/upgrades", "source_as_of": date(2026, 12, 20)}
            for firm, at, to, before, action, target, prior in lines] if TICKER in tickers else []


def corporate_actions(security_ids, start=None, end=None) -> list[dict]:
    """NWND's split of 9 March 2026, one that no price was ever adjusted for, and a dividend."""
    return [{"security_id": SECURITY, "ex_date": day, "action": action, "applied": applied} for day, action, applied in (
        (date(2026, 3, 9), "split", True), (date(2026, 6, 1), "split", False), (date(2026, 9, 1), "dividend", True))] if SECURITY in security_ids else []


def caps(security_ids, start=None, end=None) -> list[dict]:
    """NWND's caps: two sessions with one, the last session without, and after it a carried-forward row of no session."""
    assert security_ids == [SECURITY] and start == date(2026, 12, 8)
    return [{"security_id": SECURITY, "session_date": day, "market_cap": cap, "issuer_market_cap": 5e11}
            for day, cap in ((date(2026, 12, 18), 4.0e11), (date(2026, 12, 21), 4.1e11), (date(2026, 12, 22), None),
                             (date(2026, 12, 23), 9.9e11))]


def ratings(ticker: str) -> dict | None:
    """NWND's newest month of analyst counts; nobody else has any."""
    return {"cik": "1", "ticker": TICKER, "period": date(2026, 12, 1), "strong_buy": 11, "buy": 23, "hold": 6, "sell": 1, "strong_sell": 0,
            "source_as_of": date(2026, 12, 9)} if ticker == TICKER else None


def insiders(ticker, start=None, end=None) -> list[dict]:
    """NWND's Form 4 lines, newest first: every kind of trade the list names, a sale filled at two prices, a trade its group
    filed twice, a price box with a typo, an option line and a trade before the window. Nobody else has any."""
    people = {"Stone": ("11", "Stone Avery", {"is_officer": True, "officer_title": "Chief Executive Officer"}),
              "Vale": ("12", "Vale Robin", {"is_officer": True, "officer_title": "Chief Financial Officer"}),
              "Ortiz": ("13", "Ortiz-Lindqvist Lane", {"is_officer": True, "is_director": True,
                                                       "officer_title": "President and Chief Operating Officer"}),
              "Reyes": ("14", "Reyes Dana", {"is_director": True}), "Kim": ("15", "Kim Jules", {"is_director": True}),
              "Harbor": ("16", "Harbor Point Capital Partners LP", {"is_ten_pct": True, "owners": 4})}
    lines = [("Stone", date(2026, 12, 18), "S", 5000, 396.5, 210000, True), ("Stone", date(2026, 12, 18), "S", 3000, 398.0, 207000, True),
             ("Reyes", date(2026, 12, 15), "P", 1500, 393.8, 9500, False),
             ("Stone", date(2026, 12, 10), "M", 12000, 85.0, 220100, False), ("Stone", date(2026, 12, 10), "F", 5100, 391.0, 215000, False),
             ("Vale", date(2026, 12, 2), "A", 20000, 0.0, 61000, False),
             ("Harbor", date(2026, 11, 17), "S", 250000, 372.4, 31000000, False), ("Harbor", date(2026, 11, 17), "S", 250000, 372.4, 31000000, False),
             ("Vale", date(2026, 11, 5), "P", 100, 36590.0, 41000, False),
             ("Kim", date(2026, 8, 20), "S", 4000, 310.25, 12000, False), ("Kim", date(2026, 6, 12), "G", 1000, 0.0, 16000, False),
             ("Reyes", date(2026, 5, 11), "P", 2000, 237.1, 8000, False), ("Harbor", date(2026, 3, 4), "C", 40000, 0.0, 31250000, False),
             ("Stone", date(2026, 2, 10), "S", 6000, 173.9, 213000, True), ("Kim", date(2026, 1, 27), "S", 2500, 163.55, 17000, False),
             ("Ortiz", date(2026, 1, 9), "P", 3000, 151.2, 33000, False), ("Reyes", date(2025, 11, 10), "P", 9000, 108.0, 6000, False)]
    out = [{"ticker": TICKER, "accession": f"a{i}", "tx_table": "non_derivative", "security_title": "Common Stock", "transaction_date": day,
            "code": code, "shares": float(shares), "price": price, "shares_after": float(after), "aff10b5one": plan, "owners": 1,
            "owner_cik": people[who][0], "owner_name": people[who][1], **people[who][2]}
           for i, (who, day, code, shares, price, after, plan) in enumerate(lines)]
    out.append({**out[3], "tx_table": "derivative", "security_title": "Option to buy"})
    return out if ticker == TICKER else []


def short_interest(tickers, start=None, end=None) -> list[dict]:
    """NWND's two newest FINRA settlements; nobody else has any."""
    return [{"ticker": TICKER, "symbol": TICKER, "settlement_date": day, "current_short": short, "change_pct": change, "days_to_cover": cover,
             "split_flag": None} for day, short, change, cover in ((date(2026, 11, 30), 12100000, -3.2, 2.6),
                                                                   (date(2026, 12, 15), 12840000, 6.1, 2.9))] if TICKER in tickers else []


def shares(security_ids) -> list[dict]:
    """NWND's float, as TradingView gives it."""
    return [{"security_id": SECURITY, "measure": "float", "source": "tradingview/float", "as_of": date(2026, 12, 1), "value": 306e6}]


def shortable(tickers, session=None) -> list[dict]:
    """IBKR's snapshot of NWND, its count at the file's cap."""
    return [{"ticker": TICKER, "session_date": date(2026, 12, 22), "fee_rate": 0.25, "rebate_rate": 3.4, "available": 10_000_000,
             "available_capped": True}] if TICKER in tickers else []


def fails(tickers, start=None, end=None) -> list[dict]:
    """NWND's fails to deliver; the newest day stands twice in the SEC's file."""
    return [{"ticker": TICKER, "settlement_date": day, "quantity": n} for day, n in (
        (date(2026, 11, 20), 91200), (date(2026, 11, 27), 48310), (date(2026, 11, 27), 48310))] if TICKER in tickers else []


def iv(tickers, start=None, end=None, days=30, source=None) -> list[dict]:
    """A year and a bit of NWND's 30-day volatility, 30 % to 50 % and 42 % on the last session; a younger source beside it."""
    sessions = [d.date() for d in pd.bdate_range(end=date(2026, 12, 22), periods=260)]
    return [{"ticker": TICKER, "session_date": day, "days": 30, "source": name, "volatility": v} for name, rows in (
        ("thetadata", [(d, 0.42 if d == sessions[-1] else 0.30 + 0.20 * (i % 41) / 40) for i, d in enumerate(sessions)]),
        ("ibkr", [(d, 0.9) for d in sessions[-20:-5]])) for day, v in rows] if TICKER in tickers else []


def liquidity(tickers=None) -> list[dict]:
    """NWND's newest evening by expiry. The first expiry is the session's own day, so it prices no move to come."""
    return [{"ticker": TICKER, "session_date": date(2026, 12, 22), "expiry": expiry, "spot": 399.0, "atm_strike": 400.0, "atm_call_mid": call,
             "atm_put_mid": put, "call_volume": calls, "put_volume": puts, "source": "thetadata_option_chain"}
            for expiry, call, put, calls, puts in ((date(2026, 12, 22), 0.5, 0.6, 9000, 4000), (date(2026, 12, 24), 7.4, 8.1, 21000, 15300),
                                                   (date(2027, 1, 15), 14.9, 15.2, 30000, 32700))] if TICKER in (tickers or []) else []


def option_daily(tickers, start=None, end=None) -> list[dict]:
    """The levels of NWND, a name of the option watch list: an older row of UW's, and the chain's own."""
    return [{"ticker": TICKER, "session_date": day, "source": source, "status": "changed", "close": 399.0, "call_wall": call, "put_wall": 380.0,
             "gamma_flip": 388.4, "call_open_interest": 410000, "put_open_interest": 350000, "expiries": 14, "contracts": 2100}
            for day, source, call in ((date(2026, 12, 21), "uw", 390.0), (date(2026, 12, 22), "thetadata", 420.0))] if TICKER in tickers else []


def contracts(whole: float):
    """A chain with a gamma behind ``whole`` of its open interest."""
    return lambda ticker, session_date=None: [{"open_interest": 100 * whole, "gamma": 0.01, "status": "changed"},
                                              {"open_interest": 100 * (1 - whole), "gamma": None, "status": "changed"}]


def install(folder: Path, monkeypatch) -> None:
    """Every board's run in ``folder``, the two companies on the spine, and NWND's bars."""
    for name in (*LATEST.values(), "EARNINGS_LATEST"):
        monkeypatch.setattr(runners, name, folder / getattr(runners, name).name)
    for board, run in boards().items():
        write(board, run.pop("data"), run.pop("parts", None), **run)
    cards = radar_rows.cards()
    cards[0].ticker = TICKER
    with_fields = {**radar_rows.fields([c.ticker for c in radar_rows.cards()])}
    with_fields[TICKER] = {**next(iter(with_fields.values())), "ticker": TICKER}
    monkeypatch.setattr(radar_rows, "fields", lambda tickers: {t: f for t, f in with_fields.items() if t in tickers})
    radar_rows.write_page(runners.EARNINGS_LATEST, cards, radar_rows.STATS)
    universe_store.put([
        {"ticker": TICKER, "name": "Northwind Semiconductor", "exchange": "Nasdaq", "sector": "Technology", "industry": "Semiconductors"},
        {"ticker": "LONE", "name": "Lone Star Works", "exchange": "NYSE", "sector": "Industrials", "industry": "Tools"}])
    universe_store.membership("sp500", [TICKER])
    monkeypatch.setattr(leaps_board, "payload", lambda session_date=None, tickers=None: leaps(tickers))
    monkeypatch.setattr(read, "ticker_bars", long_bars)
    monkeypatch.setattr(read, "analyst_actions", analyst_actions)
    monkeypatch.setattr(read, "actions", corporate_actions)
    monkeypatch.setattr(read, "market_cap", caps)
    monkeypatch.setattr(read, "recommendation", ratings)
    monkeypatch.setattr(read, "company_insider_transactions", insiders)
    monkeypatch.setattr(read, "finra_short_interest", short_interest)
    monkeypatch.setattr(read, "security_ids", lambda tickers: {TICKER: SECURITY} if TICKER in tickers else {})
    monkeypatch.setattr(read, "shares", shares)
    monkeypatch.setattr(read, "shortable", shortable)
    monkeypatch.setattr(read, "fails_to_deliver", fails)
    monkeypatch.setattr(read, "iv_history", iv)
    monkeypatch.setattr(read, "expiry_liquidity", liquidity)
    monkeypatch.setattr(read, "option_daily", option_daily)
    monkeypatch.setattr(read, "option_chain", contracts(0.97))
    monkeypatch.setattr(read, "option_strikes", lambda ticker, session_date, set_name="list": [])
    monkeypatch.setattr(read, "earnings_options", lambda start=None, end=None, tickers=None: [])
    monkeypatch.setattr(ownership, "_day_closes", lambda tickers, start, end: {
        TICKER: [(d.date(), c) for d, c in zip(*(bars(tickers)[k] for k in ("session_date", "close")))]})
    monkeypatch.setattr(ops, "latest_good_check", lambda dataset: {"checked_on": "2026-12-23"})


def web_sample(folder: Path, monkeypatch) -> dict[str, dict]:
    """``v2/web/src/ticker/ticker.sample.json``: what the route answers for a company on every board, one on none, one on
    Fundamentals' turnaround list only, a ticker nobody knows, and the first one again with boards that cannot say
    anything: one has no file, one is of another version, one is being written, and the bars cannot be read."""
    from revenuechaser.app import dashboard
    install(folder, monkeypatch)
    universe_store.put([{"ticker": "INTC", "name": "Turnaround Chips", "exchange": "Nasdaq", "sector": "Technology", "industry": "Semiconductors"}])
    monkeypatch.setattr(themes, "themes_for_ticker", lambda t: ["AI chips"] if t == TICKER else [])
    for clock in (company.calendar, pipeline):
        monkeypatch.setattr(clock, "today_ny", lambda: date(2026, 12, 23))

    def get(ticker: str) -> dict:
        return dashboard.app.test_client().get(f"/api/company/v2?ticker={ticker}&refresh=1").get_json()

    out = {name: get(ticker) for name, ticker in (("full", TICKER), ("alone", "LONE"), ("turnaround", "INTC"), ("unknown", "ZZZZ"))}
    runs = boards()
    sec, ag = runs["module_sec_13f"], runs["module_asymmetric_growth"]
    write("module_sec_13f", sec["data"], sec["parts"], part_run="run2")
    write("module_asymmetric_growth", {**ag["data"], "schema": 2}, ag["parts"])
    reporting_common.drop_board_data(runners.VALUE_CHAIN_LATEST)

    def broken(*a, **k):
        raise RuntimeError("the prices file is being replaced")
    monkeypatch.setattr(read, "ticker_bars", broken)
    monkeypatch.setattr(read, "recommendation", broken)
    monkeypatch.setattr(read, "analyst_actions", broken)
    monkeypatch.setattr(read, "company_insider_transactions", broken)
    monkeypatch.setattr(read, "finra_short_interest", broken)
    monkeypatch.setattr(read, "iv_history", broken)
    return {**out, "broken": get(TICKER)}


def sample_text(answers: dict[str, dict]) -> str:
    """One line per answer: the closes alone would be 600 lines otherwise."""
    lines = (f" {json.dumps(name)}: {json.dumps(body, ensure_ascii=False)}" for name, body in answers.items())
    return "{\n" + ",\n".join(lines) + "\n}\n"
