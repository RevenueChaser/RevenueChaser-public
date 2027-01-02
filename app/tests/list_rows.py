"""Invented runs of the five screener boards and an invented evening of option volatility, for the tests of the two lists of
companies (``app/on_boards.py``, ``app/volatility_list.py``) and for the samples their screens are tested with."""
from __future__ import annotations

import gzip
import json
import math
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from revenuechaser.app import runners
from revenuechaser.core import calendar, spine_reads, v2_envelope
from revenuechaser.rcdata import read, serving
from revenuechaser.rcdata.tests import universe_store

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "lists" / "lists.sample.json"
TODAY, EVENING = date(2026, 12, 23), date(2026, 12, 22)
#: ticker: (name, market cap, days to the next report)
NAMES = {
    "NWND": ("Northwind Semiconductor Manufacturing Holdings Ltd", 12.4e9, 22), "FABK": ("Fabrikam Software", 48.7e9, 61),
    "ADVW": ("Adventure Works", 3.1e9, 1), "TLSP": ("Tailspin Aerospace", 7.9e9, 36), "CNTS": ("Contoso Payments", 101e9, 0),
    "LTWR": ("Litware Power", 27.3e9, 54), "PRSW": ("Proseware Medical", 640e6, None), "GRPH": ("Graphic Design Institute", 2.2e9, 40),
    "WNGT": ("Wingtip Toys", 840e6, 75), "ALPN": ("Alpine Ski House", 1.4e9, 12), "TREY": ("Trey Research", None, 30),
    "WDGV": ("Woodgrove Bank", 212e9, 21), "FRTH": ("Fourth Coffee", 5.5e9, 48), "MRGS": ("Margie's Travel", 9.6e9, 9),
}
FUNDS = {"QIDX": "Invented 100 Index Trust"}


def _gates(*passed: str) -> dict:
    return {k: {"passed": k in passed} for k in ("rule_of_40", "quality", "momentum")}


def boards() -> dict[str, tuple[str, dict]]:
    """``{runners' file: (day, data)}``. GRPH, WNGT and FRTH stand on one board, or only where a board keeps what it does not pick."""
    both, growth, quality = ("rule_of_40", "quality"), ("rule_of_40",), ("quality",)
    fundamentals = {"rows": [{"ticker": t, "gates": _gates(*g)} for t, g in (
        ("NWND", both), ("FABK", both), ("CNTS", quality), ("WDGV", quality), ("TREY", growth), ("GRPH", growth))],
        "turnaround": [{"ticker": "TLSP"}, {"ticker": "TREY"}], "turnaround_pool": [{"ticker": "FRTH"}],
        "long_term": [{"ticker": t} for t in NAMES]}
    tiers = {"NWND": 3, "FABK": 2, "ADVW": 3, "ALPN": 2, "GRPH": None, "WNGT": 0, "PRSW": 2}
    growth_view = {"schema": 3, "keys": ["ticker", "tier"], "columns": [[*tiers, None], [*tiers.values(), None]],
                   "odd": {"7": {"ticker": "MRGS", "tier": 2}}}
    swing = {"rows": [{"ticker": t, "methods": list(m)} for t, m in (
        ("NWND", ("minervini", "weinstein", "qullamaggie")), ("FABK", ("weinstein",)), ("CNTS", ("minervini",)),
        ("MRGS", ("qullamaggie",)))], "reclaims": [{"ticker": "LTWR"}, {"ticker": "NWND"}]}
    lifecycle = {"rows": [{"ticker": t, "column": c} for t, c in (
        ("NWND", "aligned"), ("TLSP", "turning"), ("PRSW", "aligned"), ("FRTH", "desert"), ("ADVW", "desert"))]}
    setups = {"episodic_pivot": [{"ticker": "ADVW"}, {"ticker": "TLSP"}], "squeeze": [{"ticker": "FABK"}, {"ticker": "LTWR"}],
              "ema200_touch": [{"ticker": "LTWR"}, {"ticker": "WDGV"}]}
    return {"FUNDAMENTALS_LATEST": ("2026-12-22", fundamentals), "ASYMMETRIC_GROWTH_LATEST": ("2026-12-22", growth_view),
            "SWING_LATEST": ("2026-12-22", swing), "LIFECYCLE_LATEST": ("2026-12-11", lifecycle),
            "CHART_SETUPS_LATEST": ("2026-12-22", setups)}


def write(file: str, day: str, data) -> None:
    path = v2_envelope.envelope_path(getattr(runners, file))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps({"run_id": "run1", "data_asof": day, "data": data}).encode("utf-8")))


#: ticker: (this evening's IV, the year's low, its high, sessions stored, what the stock moves a day, sessions behind)
VOLATILITY = {
    "NWND": (0.62, 0.31, 0.64, 260, 0.060, 0), "FABK": (0.34, 0.28, 0.58, 260, 0.045, 0), "ADVW": (1.12, 0.48, 1.12, 260, 0.090, 0),
    "TLSP": (0.41, 0.36, 0.71, 260, 0.062, 0), "CNTS": (0.55, 0.24, 0.57, 260, 0.050, 0), "LTWR": (0.21, 0.19, 0.44, 260, 0.021, 0),
    "PRSW": (0.83, 0.55, 1.35, 60, 0.080, 0), "GRPH": (0.47, 0.33, 0.52, 260, 0.071, 2), "WDGV": (0.27, 0.20, 0.41, 260, 0.029, 0),
    "FRTH": (0.30, 0.30, 0.30, 260, 0.030, 0), "MRGS": (0.49, 0.38, 0.77, 260, None, 0), "QIDX": (0.19, 0.14, 0.38, 260, 0.020, 0),
    "WNGT": (0.52, 0.30, 0.90, 260, 0.03, 9),
}


def sessions(count: int, back: int = 0) -> list[date]:
    """The last ``count`` sessions up to ``back`` sessions before the evening, oldest first."""
    out, day = [], EVENING
    while len(out) < count + back:
        out.append(day)
        day = calendar.previous_trading_day(day - timedelta(days=1))
    return out[back:][::-1]


def iv_rows() -> list[tuple]:
    """``iv_daily``'s rows: a year that swings between its low and high and ends on this evening's figure. NWND has an older
    source beside it, FABK a fault of the quotes on its last evening but one, and another tenor that is none of ours."""
    rows = []
    for ticker, (now, low, high, count, _move, back) in VOLATILITY.items():
        days = sessions(count, back)
        for i, day in enumerate(days):
            swing = (1 + math.sin(i / 11)) / 2
            value = now if i == count - 1 else low if i == count - 30 else high if i == count - 45 else low + (high - low) * swing
            rows.append((ticker, day, "thetadata", 30, value))
    rows += [("NWND", day, "ibkr", 30, 0.95) for day in sessions(200, 9)]
    rows = [(t, d, s, n, 2147.0 if t == "FABK" and d == sessions(2)[0] else v) for t, d, s, n, v in rows]
    return rows + [("FABK", EVENING, "thetadata", 60, 0.9)]


def store_iv(rows: list[tuple]) -> None:
    """``rows`` in a served options file."""
    path = serving.live_path("options")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with duckdb.connect(str(path)) as con:
        con.execute(f"CREATE TABLE {serving.VERSION_TABLE} (kind TEXT, version INTEGER, built_at DOUBLE, build_id TEXT)")
        con.execute(f"INSERT INTO {serving.VERSION_TABLE} VALUES ('options', ?, 1, 'test')", [serving.SERVING_SCHEMA_VERSION["options"]])
        con.execute("CREATE TABLE iv_daily (ticker TEXT, session_date DATE, source TEXT, days INTEGER, volatility DOUBLE)")
        if rows:
            con.executemany("INSERT INTO iv_daily VALUES (?, ?, ?, ?, ?)", rows)


def bars(tickers, start=None, end=None, basis="split") -> pd.DataFrame:
    """Daily bars that step up and down by the name's own move, to the evening; MRGS' end a session earlier."""
    assert basis == "split"
    out = []
    for ticker in tickers:
        move = VOLATILITY.get(ticker, (0,) * 6)[4]
        close = 100.0
        for i, day in enumerate(sessions(60, 1 if move is None else 0)):
            before, close = close, close * math.exp((move or 0.02) * (1 if i % 2 else -0.96))
            out.append({"ticker": ticker, "session_date": pd.Timestamp(day), "open": before, "close": close,
                        "high": max(before, close) * 1.002, "low": min(before, close) * 0.998})
    frame = pd.DataFrame(out, columns=["ticker", "session_date", "open", "high", "low", "close"])
    return frame[(frame["session_date"] >= pd.Timestamp(start)) & (frame["session_date"] <= pd.Timestamp(end))]


def install(folder: Path, monkeypatch) -> None:
    """Every board's run in ``folder``, the companies on the spine with their cap and report day, and the evening."""
    for file, (day, data) in boards().items():
        monkeypatch.setattr(runners, file, folder / getattr(runners, file).name)
        write(file, day, data)
    universe_store.put([{"ticker": t, "name": name} for t, (name, _, _) in NAMES.items()])
    monkeypatch.setattr(calendar, "today_ny", lambda: TODAY)
    monkeypatch.setattr(read, "etf_names", lambda tickers=None: [{"ticker": t, "name": n} for t, n in FUNDS.items() if t in tickers])
    # FABK has a second class: the company's cap is the one shown
    monkeypatch.setattr(spine_reads, "latest_market", lambda tickers: {
        t: {"market_cap": NAMES[t][1] and NAMES[t][1] / (2 if t == "FABK" else 1), "issuer_market_cap": NAMES[t][1]} for t in tickers if t in NAMES})
    monkeypatch.setattr(spine_reads, "next_earnings", lambda: {t: TODAY + timedelta(days=left) for t, (_, _, left) in NAMES.items() if left is not None})
    monkeypatch.setattr(read, "ticker_bars", bars)
    store_iv(iv_rows())


def web_sample(folder: Path, monkeypatch) -> dict[str, dict]:
    """``v2/web/src/lists/lists.sample.json``: both lists, the first again with a board that has not run and one that cannot be
    read, and the second from a store without a row."""
    from revenuechaser.app import dashboard
    install(folder, monkeypatch)

    def get(route: str) -> dict:
        dashboard._LISTS_MEMO.clear()
        return dashboard.app.test_client().get(f"/api/{route}/v2").get_json()

    out = {"boards": get("on-boards"), "volatility": get("volatility")}
    v2_envelope.envelope_path(runners.LIFECYCLE_LATEST).unlink()
    write("ASYMMETRIC_GROWTH_LATEST", "2026-12-22", {"schema": 2})
    store_iv([])
    out |= {"broken": get("on-boards"), "empty": get("volatility")}
    dashboard._LISTS_MEMO.clear()
    return out
