"""An invented Sector Rotation board: no fund, price or holding here is a real one's. ``seed`` puts it behind the readers
the page uses, so v1's page and v2's answer are drawn from the same rows; ``web_sample`` is what v2's web and phone tests
run on (``v2/web/src/rotation/rotation.sample.json``)."""
from __future__ import annotations

import json
import math
from datetime import date, timedelta

#: Fridays; each stands for its own completed week.
LAST = date(2027, 3, 12)
WEEKS = [LAST - timedelta(weeks=k) for k in range(19, -1, -1)]
FETCHED = "2027-03-13T12:34:56"
FUNDS = {
    "SEAA": ("Sample Energy", "sector"), "SEBB": ("Sample Banks", "sector"), "SECC": ("Sample Chips & Software", "sector"),
    "SEDD": ("Sample Drugs", "sector"), "SEEE": ("Sample Homes", "sector"), "SEFF": ("Sample Foods", "sector"),
    "SEGG": ("Sample Grids", "sector"), "SEHH": ("Sample Haulers", "sector"), "SEII": ("Sample Iron", "sector"),
    "THAA": ("Sample Robots", "theme"), "THBB": ("Sample Clouds", "theme"), "THCC": ("Sample Rockets", "theme"),
    "STAA": ("Sample Small Caps", "style"), "RGAA": ("Sample Island", "region"),
}
RATE = "US10Y"                                   # a macro series of the map's pipeline: a row without a dot
THEMES = {"Machines & Robots": ["THAA", "THCC", "SEII"], "Software": ["THBB"]}
INDUSTRY = ("SEAA", "THAA", "STAA")
SPARSE, SHORT = "THCC", "SEII"                   # a share count that seldom moves; a fund with a young history


def _quadrant(ratio: float, momentum: float) -> str:
    return ("LEADING" if momentum >= 0 else "WEAKENING") if ratio >= 0 else ("IMPROVING" if momentum >= 0 else "LAGGING")


def _point(i: int, week: int) -> tuple[float, float]:
    """Fund ``i``'s place, walking clockwise round the middle, each at its own radius and pace."""
    angle, radius = 0.7 * i + (0.21 + 0.01 * i) * week, 0.4 + 0.17 * i
    return round(radius * math.sin(angle), 4), round(radius * math.cos(angle), 4)


def _row(ticker: str, i: int, day: date) -> dict:
    week = WEEKS.index(day)
    ratio, momentum = _point(i, week)
    quadrant = _quadrant(ratio, momentum)
    if ticker == "SEBB" and week == len(WEEKS) - 1:
        ratio, quadrant = 0.08, "IMPROVING"      # over the line by less than the band: the ring
    if ticker == "SEFF" and week == len(WEEKS) - 2:
        quadrant = "LEADING"                     # a week before Weakening: the breakdown
    move = round(math.sin(i + week) * 3, 2)
    return {"as_of_date": day.isoformat(), "ticker": ticker, "group": FUNDS.get(ticker, ("", "yield"))[1], "benchmark": "SPY",
            "close_price": 4.25 if ticker == RATE else round(40 + 7.5 * i + week / 4, 2), "rs_ratio": ratio, "rs_momentum": momentum,
            "rs_1w": move, "rs_1m": None if ticker == SHORT else round(move * 1.7, 2), "rs_3m": None if ticker == SHORT else round(-move * 2.3, 2),
            "rs_ratio_z": ratio, "rs_momentum_z": momentum, "quadrant": quadrant}


def snapshots() -> dict[str, list[dict]]:
    names = [*FUNDS, RATE]
    return {d.isoformat(): [_row(t, i, d) for i, t in enumerate(names) if t != SHORT or k >= len(WEEKS) - 3] for k, d in enumerate(WEEKS)}


SCORE = {"flags": 24, "hits": 10, "predicted": "LEADING", "horizon_weeks": 8, "hit_rate": 0.42, "base_rate": 0.36, "brier": 0.31, "brier_base": 0.23}
FLOW = {"start": "2027-03-05", "end": "2027-03-11"}
FLOWS = {
    "SEAA": {"1w": {**FLOW, "pct": 1.25, "usd": 312e6, "days": 5, "of": 5}, "4w": {**FLOW, "pct": -3.4, "usd": -850e6, "days": 20, "of": 21},
             "source": "ssga"},
    "SEBB": {"1w": {**FLOW, "pct": 0.0, "usd": 0.0, "days": 5, "of": 5}, "4w": None},
    "THAA": {"1w": {**FLOW, "pct": -0.42, "usd": -4.2e6, "days": 5, "of": 5}, "4w": {**FLOW, "pct": 6.1, "usd": 61e6, "days": 21, "of": 21}},
    SPARSE: {"1w": None, "4w": None, "sparse": True},
}
OWNERS = {
    "SEAA": {"holders": 1204, "holders_chg": 31, "value": 24.6e9, "value_chg_pct": 3.1, "period": "2026-12-31"},
    "THAA": {"holders": 88, "holders_chg": None, "value": 412e6, "value_chg_pct": None, "period": "2026-12-31"},
}
TREE = [{"industry": "Drilling", "holdings": [{"ticker": "DRAA", "name": "Drill One", "weight": 61.5}, {"ticker": "DRBB", "name": "Drill Two", "weight": 12.25}]},
        {"industry": "Pipelines", "holdings": [{"ticker": "PIAA", "name": "Pipe One", "weight": 26.25}]}]
TOP = [{"ticker": "ROAA", "name": "Robot One", "weight": 9.8, "close": 120.5, "rs_1w": 1.2, "rs_1m": -3.4, "rs_3m": None},
       {"ticker": "ROBB", "name": "Robot Two & Sons", "weight": 7.1, "close": None, "rs_1w": None, "rs_1m": None, "rs_3m": None}]
SPINE = {
    "THAA": [{"ticker": "ROAA", "name": "Robot One", "weight": 9.9, "provider": "tickerinside", "as_of": "2027-03-10", "truncated": False}],
    "THBB": [{"ticker": "CLAA", "name": "Cloud One", "weight": 11.0, "provider": "nport", "as_of": "2026-12-31", "truncated": True}],
}
MACRO = [
    {"ticker": "US10Y", "block": "Rates", "name": "10-year yield", "last": 4.25, "last_date": "2027-03-11", "unit": "bp", "chg_1w": -6.0, "chg_4w": 12.4,
     "chg_13w": None, "pct_1y": 41, "spark": [round(4 + math.sin(k / 9) / 4, 3) for k in range(65)]},
    {"ticker": "HYOAS", "block": "Credit", "name": "High-yield spread", "last": 3.1, "last_date": "2027-03-10", "unit": "bp", "chg_1w": 0.0, "chg_4w": -20.0,
     "chg_13w": 35.0, "pct_1y": 88, "spark": [3.0, 3.05, 3.1]},
    {"ticker": "GOLD", "block": "Commodities", "name": "Gold", "last": 2650.4, "last_date": "2027-03-11", "unit": "%", "chg_1w": 1.2, "chg_4w": -0.4,
     "chg_13w": 7.5, "pct_1y": None, "spark": [2650.4]},
]
UP_VOLUME = {
    "generated_at": "2027-03-13T12:40:01", "partial": True, "missing": ["THCC"],
    "inflows": [{"ticker": "SEAA", "name": "Sample Energy", "flow_score": 52.6}, {"ticker": "THAA", "name": "Sample Robots", "flow_score": 18.04},
                {"ticker": "SEBB", "name": "Sample Banks", "flow_score": -1.0}],
    "outflows": [{"ticker": "SEDD", "name": "Sample Drugs", "flow_score": -33.3}],
}


def heatmap_payload() -> dict:
    sectors = (("Technology", ("Chips", "Software")), ("Financial Services", ("Banks",)), ("Energy", ("Drilling", "Pipelines")))
    stocks = []
    for i in range(36):
        sector, industries = sectors[i % 3]
        moves = [round(math.sin(i * 1.3 + k) * (1.1 + 2.4 * k), 2) for k in range(6)]
        stocks.append([f"HM{chr(65 + i // 26)}{chr(65 + i % 26)}", f"Heat Sample {i}", sector, industries[i % len(industries)], round(900 / (i + 1) ** 1.2, 3),
                       *([None] * 6 if i == 35 else moves)])
    return {"as_of": LAST.isoformat(), "periods": ["1D", "1W", "1M", "3M", "6M", "1Y"], "stops": [3, 6, 12, 25, 35, 50], "stocks": stocks,
            "universes": [{"id": "sp500", "name": "S&P 500", "idx": list(range(36))}, {"id": "wl:sample", "name": "Sample list", "idx": [0, 4, 8]}]}


def seed(monkeypatch) -> None:
    from revenuechaser.core import ownership, rotation_reference
    from revenuechaser.module_sector_rotation import engine, etf_flow, etf_holdings, heatmap, report, store
    from revenuechaser.module_watchlists import board
    from revenuechaser.app import dashboard
    days = snapshots()
    monkeypatch.setattr(dashboard, "_RENDER_MEMO", {})            # no answer of another test's rows
    monkeypatch.setattr(store, "list_snapshot_dates", lambda: sorted(days))
    monkeypatch.setattr(store, "load_snapshot", lambda d: {"generated_at": FETCHED, "etfs": days[d.isoformat()]} if d.isoformat() in days else None)
    monkeypatch.setattr(store, "load_range", lambda a, b: {k: v for k, v in days.items() if a.isoformat() <= k <= b.isoformat()})
    monkeypatch.setattr(store, "load_holdings_cache", lambda t, any_age=False: [dict(r) for r in TOP] if t == "THAA" else None)
    funds = {t: {"name": name, "group": group} for t, (name, group) in FUNDS.items()}
    funds[RATE] = {"name": "10-year yield", "group": "yield"}
    monkeypatch.setattr(rotation_reference, "rotation_etfs", lambda: funds)
    monkeypatch.setattr(rotation_reference, "industry_map_etfs", lambda: INDUSTRY)
    monkeypatch.setattr(report, "coarse_theme_catalog", lambda: THEMES)
    monkeypatch.setattr(report, "_early_turn_score", lambda as_of: SCORE)
    monkeypatch.setattr(board, "class_labels", lambda tickers: {t: "US stocks" for t in tickers if t.startswith("SE")})
    monkeypatch.setattr(ownership, "etf_13f", lambda tickers: {t: OWNERS[t] for t in tickers if t in OWNERS})
    monkeypatch.setattr(etf_flow, "read_fund_flows", lambda tickers, groups, today=None: FLOWS)
    monkeypatch.setattr(engine, "macro_table", lambda as_of: MACRO)
    monkeypatch.setattr(engine, "sector_etf_trees", lambda *a, **k: {"SEAA": TREE, "SEBB": []})
    monkeypatch.setattr(etf_holdings, "stored_holdings", lambda t: [dict(r) for r in SPINE.get(t, [])])
    monkeypatch.setattr(heatmap, "payload", lambda today=None: heatmap_payload())


def web_sample() -> dict:
    """What the five routes answer for :func:`seed`'s board."""
    from revenuechaser.app import dashboard
    from revenuechaser.module_sector_rotation import heatmap, v2_split
    return json.loads(json.dumps({
        "board": {**v2_split.answer(), "up_volume": v2_split.up_volume(UP_VOLUME)},
        "extras": v2_split.extras(),
        "heatmap": {"ok": True, "map": heatmap.payload()},
        "holdings": {t: v2_split.holdings(t, dashboard._load_holdings_bulk_cache) for t in ("SEAA", "SEBB", "THAA", "THBB", "THCC")},
        "trail": v2_split.trail(None, None),
    }))
