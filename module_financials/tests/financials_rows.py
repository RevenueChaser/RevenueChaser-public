"""Five invented companies behind the board's store reads, for the tests of v2's Financials and the samples its screens
are drawn from (``v2/web/src/financials/financials.sample.json``). No name, price or statement is a real company's.

* NORD: every model runs, one peer from a wider level, one without earnings, one not stored
* BNKX: a bank, valued on P/E only
* LOSS: negative earnings, and a WACC below the terminal growth, so the Gordon value is not defined
* THNQ: a thin filer: no price, no peers, labelled defaults, a balance sheet the three statements cannot open with
* NOSC: no annual statement at all
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core.gics_map import GicsPath
from revenuechaser.module_financials import market_inputs, run, store_reads

SESSION = date(2026, 9, 28)
FILED = "2026-07-30"
M = 1e6


def _year(fy: int, **figures) -> dict:
    return {"fiscal_year": fy, "period_end": f"{fy}-12-31", **{k: v * M for k, v in figures.items()}}


def _grown(rates, **first) -> list[dict]:
    """Five years from ``first``, every line growing with that year's rate."""
    out, factor = [], 1.0
    for i, rate in enumerate((0.0, *rates)):
        factor *= 1 + rate
        out.append(_year(2021 + i, **{k: round(v * factor, 1) for k, v in first.items()}))
    return out


STATEMENTS = {
    "NORD": _grown((0.18, 0.12, 0.15, 0.11), revenue=2400, ebit=430, depreciation=95, ebitda=525, capex=120, capital_expenditure=120,
                   net_income=310, total_assets=3900, total_equity=2100, cash=620, receivables=300, inventory=140, payables=180,
                   total_debt=840, tax_provision=78, pretax_income=390, interest_expense=34),
    "BNKX": _grown((0.04, 0.06, 0.03, 0.05), revenue=5200, net_income=1150, total_assets=98000, total_equity=9100, cash=11200,
                   total_debt=7400, tax_provision=270, pretax_income=1420),
    "LOSS": _grown((0.42, 0.31, 0.24, 0.2), revenue=180, ebit=-96, depreciation=14, ebitda=-82, capex=11, capital_expenditure=11,
                   net_income=-104, total_assets=520, total_equity=310, cash=240, receivables=26, inventory=9, payables=17,
                   total_debt=120, interest_expense=7),
    "THNQ": [_year(2024, revenue=36, net_income=2), _year(2025, revenue=41, net_income=3)],
}


def _share(rec: dict, **parts) -> dict:
    """``rec`` with more lines, each a part of its revenue."""
    return {**rec, **{f: round(rec["revenue"] * part) for f, part in parts.items()}}


def _stored(ticker: str) -> tuple[list[dict], list[dict]]:
    """The layer's longer history: the years of ``STATEMENTS`` and the quarters of the last ones, in the layer's shape. NORD has
    no quarter of June 2025 and a newest one from its earnings release; BNKX tags its top line as a bank; LOSS files no gross
    profit and bought nothing back; THNQ has two years and no quarter."""
    years = [{**r, "fiscal_year": str(r["fiscal_year"]), "period_ends": {"revenue": r["period_end"]}} for r in STATEMENTS.get(ticker, [])]
    if ticker == "THNQ":
        return years, []
    if ticker == "BNKX":
        years = [{**{k: v for k, v in r.items() if k != "revenue"}, "revenue_net_of_interest_expense": r["revenue"]} for r in years]
    elif ticker == "NORD":
        years = [_share(r, gross_profit=0.58 + 0.01 * i, operating_cash_flow=0.2, share_repurchases=0.02 * i) for i, r in enumerate(years)]
    elif ticker == "LOSS":
        years = [_share(r, operating_cash_flow=-0.4) for r in years]
    quarters = []
    for i, day in enumerate(f"{y}-{md}" for y in range(2023, 2027) for md in ("03-31", "06-30", "09-30", "12-31")):
        if years and day <= "2026-09-30":
            year = years[min(int(day[:4]) - 2021, 4)]
            quarters.append({"period": day, **{f: round(v * (0.22 + 0.006 * i)) for f, v in year.items() if isinstance(v, float | int) and f != "fiscal_year"}})
    if ticker == "NORD":                # a strong last quarter of each year, and costs that grow slower than sales
        for i, q in enumerate(quarters):
            season = (0.96, 0.99, 1.01, 1.08)[i % 4]
            quarters[i] = {**q, "revenue": round(q["revenue"] * season), "ebit": round(q["ebit"] * (season - 0.1 + 0.02 * i)),
                           "net_income": round(q["net_income"] * (season - 0.12 + 0.02 * i)), "gross_profit": round(q["gross_profit"] * (season + 0.004 * i))}
        quarters = [q for q in quarters if q["period"] != "2025-06-30"]
        quarters[-1] = {"period": "2026-09-30", "revenue": 1_340 * M, "net_income": 189 * M, "preliminary": ["net_income", "revenue"]}
    return years, quarters


SECTORS = {"NORD": "Technology", "BNKX": "Financial Services", "LOSS": "Healthcare", "THNQ": "Industrials"}
COMPANIES = {"NORD": "Nordlicht Systems Inc", "BNKX": "Banxham Trust Corp", "LOSS": "Lossing Biologics Inc", "THNQ": "Thinquist Works Ltd"}
MARKET = {
    "NORD": {"current_price": 84.2, "market_cap": 11_788 * M, "shares_outstanding": 140 * M, "beta": 1.12},
    "BNKX": {"current_price": 51.36, "market_cap": 15_408 * M, "shares_outstanding": 300 * M, "beta": 0.94},
    "LOSS": {"current_price": 7.05, "market_cap": 846 * M, "shares_outstanding": 120 * M, "beta": -0.55},
}
PEERS = {
    "NORD": [("ALDR", "gsubind"), ("BRIK", "gsubind"), ("CEDR", "gsubind"), ("DUNE", "gind"), ("ELMS", "gsector")],
    "BNKX": [("FERN", "gsubind"), ("GLEN", "gsubind"), ("HAZL", "ggroup")],
    "LOSS": [("IVYS", "gsubind")],
}

COUNTRY = {"country": "SE", "value": 0.0, "as_of": "2026-09-01", "reason": "country"}


def _peer(cap, revenue, ebit, dna, net_income, debt, cash) -> tuple[dict, dict]:
    return ({"fiscal_year": 2025, "revenue": revenue * M, "ebit": ebit and ebit * M, "depreciation": dna and dna * M, "net_income": net_income * M,
             "total_debt": debt * M, "cash": cash * M}, {"issuer_market_cap": cap * M, "cap_session": SESSION})


PEER_ROWS = {
    "ALDR": _peer(9_200, 3_100, 480, 90, 350, 500, 420), "BRIK": _peer(4_150, 1_260, 210, 45, 150, 310, 95),
    "CEDR": _peer(22_700, 5_900, 1_340, 260, 1_010, 2_100, 1_800), "DUNE": _peer(1_980, 940, 60, 25, -18, 420, 60),
    "FERN": _peer(12_900, 4_700, None, None, 1_040, 6_100, 9_800), "GLEN": _peer(8_300, 3_300, None, None, 730, 3_900, 5_200),
    "HAZL": _peer(21_400, 7_900, None, None, 1_720, 8_800, 14_100), "IVYS": _peer(1_300, 260, -40, 9, -52, 80, 210),
}


def _signal(key, name, *subs) -> dict:
    marks = [s["passed"] for s in subs]
    return {"key": key, "name": name, "passed": sum(m is True for m in marks), "known": sum(m is not None for m in marks), "total": 3,
            "subs": list(subs)}


def _sub(label, value, threshold, unit, passed) -> dict:
    return {"label": label, "value": value, "threshold": threshold, "unit": unit, "passed": passed}


CARD = {
    "ticker": "NORD", "name": "Nordlicht Systems Inc", "price": 82.9, "sector": "Technology", "total_points": 6, "dilution_warning": True,
    "dilution_yoy": 0.07, "tech_breakthrough": True, "rd_intensity": 0.183,
    "signals": [
        _signal("growth", "Accelerated Growth", _sub("Revenue growth ≥ 20%", 0.11, "≥ 20%", "pct", False),
                _sub("Growth accelerating YoY", [0.11, 0.15], "this > last", "pair_pct", False),
                _sub("Gross margin ≥ 40%", 0.612, "≥ 40%", "pct", True)),
        _signal("survival", "Survival / Runway", _sub("Free cash flow positive", 318 * M, "> 0", "usd", True),
                _sub("Net debt / assets ≤ 10%", None, "≤ 10%", "pct", None), _sub("Cash runway ≥ 2 years", 999.0, "≥ 2y", "runway", True)),
        _signal("momentum", "Momentum / Volume", _sub("Within 10% of 52-week high", 0.043, "≤ 10%", "pct", True),
                _sub("10d volume ≥ 1.4× 90d", 1.52, "≥ 1.4×", "ratio", True), _sub("Price above 50-day SMA", True, "> SMA50", "bool", True)),
    ],
}



def _name(ticker, index, cap, industry, themes=(), earnings=None) -> dict:
    return {"ticker": ticker, "name": COMPANIES[ticker], "sector": SECTORS[ticker], "industry": industry, "market_cap": cap * M,
            "earnings_date": earnings, "index": [index], "gics": [SECTORS[ticker], industry], "theme_ids": list(themes)}


#: ``run.picker_payload``'s answer; NOSC is outside the board's cut.
PICKER = {
    "rows": [_name("BNKX", "S&P 500", 15_408, "Banks"), _name("LOSS", "Russell 2000", 846, "Biotechnology"),
             _name("NORD", "S&P 500", 11_788, "Software", ("t1",), "2026-10-01"), _name("THNQ", "Russell 2000", 310, "Machinery")],
    "meta": {"board": "financials", "earnings_mode": "filter", "themes": {"t1": {"label": "Chips", "level": "coarse", "parent": None}},
             "indexes": ["S&P 500", "Russell 2000"], "index_labels": {}},
}


def _statements(ticker):
    annual = STATEMENTS.get(ticker)
    meta = {"entity_name": COMPANIES.get(ticker), "newest_filed": FILED if annual else None,
            "non_usd_units": ["EUR"] if ticker == "THNQ" else []}
    return ([dict(r) for r in annual] if annual else None), meta


def install(monkeypatch) -> None:
    """Every store read of ``run.run`` answered from the rows above."""
    from revenuechaser.core import fundamentals_layer, ticker_store, universe
    monkeypatch.setattr(universe, "spine_gics", lambda ts, *a, **k: {t: GicsPath(SECTORS[t], "") for t in ts if t in SECTORS})
    monkeypatch.setattr(run, "_sec_statements", _statements)
    monkeypatch.setattr(fundamentals_layer, "records", lambda t: (*_stored(t), {}))
    monkeypatch.setattr(run, "_company_name", lambda t, meta: COMPANIES.get(t, t))
    monkeypatch.setattr(run, "_stored_risk_free", lambda: {"value": 0.0412, "as_of": "2026-09-25"})
    monkeypatch.setattr(run, "_stored_country_risk", lambda t: COUNTRY if t == "NORD" else {"country": None, "value": 0.0, "as_of": None, "reason": "no country"})
    monkeypatch.setattr(run, "peer_set", lambda t: [{"ticker": p, "rung": rung} for p, rung in PEERS.get(t, [])])
    monkeypatch.setattr(market_inputs, "from_store", lambda t: {**MARKET[t], "price_session": SESSION} if t in MARKET else {})
    monkeypatch.setattr(store_reads, "_records", lambda ts: {t: [PEER_ROWS[t][0]] for t in ts if t in PEER_ROWS})
    monkeypatch.setattr(store_reads, "_market", lambda ts: {t: PEER_ROWS[t][1] for t in ts if t in PEER_ROWS})
    monkeypatch.setattr(ticker_store, "get", lambda t: CARD if t == "NORD" else None)
    monkeypatch.setattr(run, "picker_payload", lambda t: PICKER)
