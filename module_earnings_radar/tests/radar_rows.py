"""Invented reporters for v2's Earnings Radar: v1 draws its page of them, and v2's sample file is that page read back.

No company, price or figure here is real. ``python -m revenuechaser.module_earnings_radar.tests.radar_rows`` writes
``v2/web/src/earnings/earnings.sample.json``; a test fails while the checked-in file differs.
"""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from revenuechaser.app import runners
from revenuechaser.core import rotation_reference
from revenuechaser.module_earnings_radar import report, v2_split
from revenuechaser.module_earnings_radar.financials import FILED_SINCE
from revenuechaser.module_earnings_radar.models import TradeCard
from revenuechaser.module_earnings_radar.pipeline import nrc_from_card
from revenuechaser.module_earnings_radar.results import BASIS_NOTE

SAMPLE = Path(__file__).resolve().parents[2] / "v2/web/src/earnings/earnings.sample.json"
#: What v1's own page script reads on the sample's page; ``v2/web/src/earnings/v1.test.ts`` runs that script on it.
V1 = SAMPLE.with_name("earnings.v1.json")
DAY = date(2026, 12, 24)
RUN_AT = datetime(2026, 12, 24, 11, 35, tzinfo=timezone.utc).timestamp()
WATCHED = {"ZQAA", "ZQEE"}
THEMES = {"C0001": {"label": "Machines", "level": "coarse", "parent": None}, "M0011": {"label": "Robot arms", "level": "medium", "parent": "C0001"}}


def rule(score, *reasons, available=True, coverage=1.0) -> dict:
    return {"score": score, "available": available, "coverage": coverage, "reasons": list(reasons)}


def quarters(n: int, *, implied=True, revenue=True, awaited=False, two_day=False, not_this="") -> str:
    rows = []
    for i in range(n):
        est, eps = 1.0 + i * 0.05, 1.0 + i * 0.05 + (0.08 if i % 3 else -0.06)
        rows.append({"q": f"Q{i % 4 + 1} {25 + i // 4}", "date": f"{2025 + i // 4}-{i % 4 * 3 + 2:02d}-12", "implied": 6.5 + i * 0.25 if implied else None,
                     "actual": [4.2, -7.9, 9.4, 0.0, -2.35, 11.05, 6.0, -12.5][i % 8], "two_day": two_day, "eps_actual": round(eps, 2), "eps_est": round(est, 2),
                     "eps_basis": "after" if (2025 + i // 4, i % 4) >= (2026, 2) else "before",
                     "surprise_dollar": round(eps - est, 4), "surprise_pct": round(100 * (eps - est) / est, 2),
                     "revenue_actual": 1.2e9 + i * 7.5e7 if revenue else None, "revenue_est": None})
    if awaited:
        rows[-1].update(revenue_actual=None, revenue_est=1.9e9)
    if not_this:
        rows[-1]["not_this"] = not_this
    return json.dumps(rows)


def since(pct: float) -> str:
    start = 40.0
    points = [[f"2026-12-{d:02d}", round(start * (1 + pct / 100 * i / 9), 2)] for i, d in enumerate(range(1, 11))]
    return json.dumps({"points": points, "pct": pct, "anchor": "11/05", "anchor_price": start, "now_label": "12/23"})


def beats(*surprises, unfiled=None) -> list[dict]:
    """The quarters, the newest first; ``unfiled`` is the one without a filing near it, and one without a surprise is in doubt."""
    ends = [date.fromisoformat(f"{2026 - (i + 1) // 4}-{('09-30', '06-30', '03-31', '12-31')[i % 4]}") for i in range(len(surprises))]
    return [{"period_end": f"{ends[i]}", "report_date": f"{ends[i] + timedelta(days=35)}", "eps_reported": 1.1, "eps_estimate": 1.0, "surprise_pct": s, "source": "finnhub",
             **({"unfiled": True} if i == unfiled else {}), **({"doubt": BASIS_NOTE} if s is None else {})} for i, s in enumerate(surprises)]


def cards() -> list[TradeCard]:
    def card(ticker, name, session, **more) -> TradeCard:
        base = {"ticker": ticker, "name": name, "earnings_date": DAY, "report_time_label": session, "sector": "Industrials", "bias_label": "NEUTRAL",
                "final_action": "WATCH", "liquidity_label": "Tradeable", "current_price": "$41.20", "market_cap": "$3.4B", "stock_volume": "1.2M",
                "option_volume": "8.4K", "total_open_interest": "61.0K", "expected_move_pct": 6.4, "insider_buys": {}, "detail_json": quarters(8)}
        return TradeCard(**{**base, **more})
    full = {"rule2_guidance": rule(38, "EPS beat in 6 of 8 quarters"), "rule3_financial": rule(12, "GAAP operating margin 14.2%, up 1.1 pts"),
            "rule4_volatility": rule(55, "Implied move 6.4% vs median realized 8.1%"), "rule5_positioning": rule(-20, "Lean: thin short interest"),
            "rule6_macro": rule(-10, "CPI is out the same day"), "rule7_accounting": rule(-30, "Accruals 6.1% of assets"), "rule8_sentiment": rule(20, "Retail call share 71%")}
    bare = {"rule3_financial": rule(None, FILED_SINCE, available=False),
            "rule7_accounting": rule(None, "No SEC statement filed before the report day", available=False), "rule8_sentiment": rule(None, "No option tape", available=False)}
    gex = {"gex_put_wall": "$38.00", "gex_gamma_magnet": "$41.00", "gex_gamma_flip": "$40.10", "gex_call_wall": "$45.00"}
    return [
        card("ZQAA", "Aster Forge", "AM", bias_label="BULLISH_LEAN", direction_score=34.0, volatility_edge_score=55.0, confidence_score=62.0,
             final_action="OPTIONS_BULL", trade_read_reason="Direction +34 with an options edge", rule_audit=full, agh_points=8, agh_accel=True,
             agh_owners="Accumulating", liquidity_label="Excellent", rotation_quadrant="LEADING", rotation_basis="funds", edge_ratio=1.27,
             edge_median_realized=8.1, earn_m4_pct="+18%", earn_m3_pct="-6%", earn_m2_pct="+31%", earn_m1_pct="+4%",
             beat_history=beats(480.0, 5.2, 3.1, -125.0, 0.4, 6.0, None, 2.0, unfiled=2), since_er_chart=since(12.4),
             insider_buys={"usd": 2_450_000.0, "buys": 4, "buyers": 3, "cluster": True, "newest": "2026-12-02", "dropped": 1},
             gex_structure="Positive gamma regime", inst_flow_label="Call lean", inst_flow_net=1_260_000.0, inst_flow_prints=14, inst_flow_span_hours=5.5,
             past_1d="+1.2%", past_1w="-3.4%", past_2w="+5.0%", return_4w="+9.8%", last_er_label="11/05 PM", badges_json='["BINARY RISK"]', **gex),
        card("ZQBB", "Bramble & Co", "AM", bias_label="BEARISH_LEAN", direction_score=-21.0, volatility_edge_score=31.0, confidence_score=33.0,
             final_action="SHARES_BEAR", trade_read="Defined risk only", rule_audit={"rule8_sentiment": rule(-21, "Put demand")}, agh_points=3, agh_accel=False,
             agh_owners="Distributing", agh_dilution=True, liquidity_label="Thin", rotation_quadrant="LAGGING", rotation_basis="sector XLI", edge_ratio=0.74,
             edge_median_realized=4.7, earn_m4_pct="-9%", earn_m3_pct="-14%", earn_m1_pct="-2%", earn_days=["2026-12-16", "2025-08-12", "2025-05-12", "2025-02-12"], beat_history=beats(-6.0, -2.2, 4.0), since_er_chart=since(-8.6),
             insider_buys={"usd": 84_300.0, "buys": 1, "buyers": 1, "cluster": False, "newest": "2026-11-19", "dropped": 0},
             gex_structure="Negative gamma regime", inst_flow_label="Flow unavailable (provider failure)", flow_source="failed", past_1d="-0.4%",
             gex_put_wall="$38.00", gex_gamma_flip="$44.00", gex_call_wall="$45.00", gex_spot="$42.60", gex_as_of="2026-12-21",
             price_as_of="2026-12-04", detail_json=quarters(3, implied=False, revenue=False, two_day=True, not_this="2026-12-04")),
        card("ZQCC", "Copperleaf Logistics International", "AM", rule_audit=bare, detail_json="[]", agh_owners="Mixed", rotation_quadrant="WEAKENING",
             rotation_basis="funds", filter_status="passed", filter_reasons="no screener row", liquidity_label="N/A", expected_move_pct=0.0, market_cap="", stock_volume="",
             option_volume="", total_open_interest="", current_price="", insider_buys=None, confidence_score=0.0,
             earn_note="No price is stored for this company."),
        card("ZQDD", "Dunmore Foods", "PM", bias_label="BULLISH_LEAN", direction_score=14.0, confidence_score=28.0, final_action="DIRECTIONAL_WATCH",
             sector="Consumer Staples", rule_audit={"rule8_sentiment": rule(14, "Retail call share 66%")}, agh_points=6, agh_accel=True, rotation_quadrant="IMPROVING",
             rotation_basis="funds", beat_history=beats(0.2, 0.9), since_er_chart=since(0.4), edge_ratio=1.0, edge_median_realized=6.4,
             detail_json=quarters(6, awaited=True), **gex),
        card("ZQEE", "Eastmere Bank", "PM", bias_label="NEUTRAL", direction_score=2.0, confidence_score=22.2, final_action="WATCH_LOW_COVERAGE",
             sector="Financials", rule_audit={**bare, "rule8_sentiment": rule(2, "Retail call share 52%")}, agh_points=5, agh_accel=None, agh_owners="",
             inst_flow_label="No flow data, waiting for ThetaData (#2018 flow)", detail_json=quarters(5, revenue=False)),
        card("ZQFF", "Fennel <Labs>", "", earnings_date=date(2026, 12, 28), sector="Health Care", rule_audit={}, agh_points=2, market_cap="$212.5M",
             detail_json=quarters(1)),
    ]


def fields(tickers) -> dict[str, dict]:
    sectors = {"ZQAA": "Industrials", "ZQBB": "Industrials", "ZQCC": "Industrials", "ZQDD": "Consumer Staples", "ZQEE": "Financials"}
    caps = {"ZQAA": 3.4e9, "ZQBB": 3.4e9, "ZQDD": 6.1e8, "ZQEE": 2.6e11}
    return {t: {"ticker": t, "name": next(c.name for c in cards() if c.ticker == t), "sector": s, "industry": "", "market_cap": caps.get(t), "gics": [s],
                "index": ["SP500"] if t in ("ZQAA", "ZQEE") else [], "theme_ids": ["C0001", "M0011"] if t == "ZQAA" else [], "earnings_date": None}
            for t, s in sectors.items() if t in tickers}


STATS = {"total": 41, "passed": 5, "bypassed": 1, "filtered": 35, "by_reason": {"OptVol": 22, "OI": 13},
         "excluded": [{"ticker": "ZQXX", "reasons": ["OptVol", "OI"]}, {"ticker": "ZQYY", "reasons": ["OI"]}]}


def write_page(path: Path, rows: list[TradeCard], stats: dict | None = None, **notes) -> str:
    """v1's page of these cards, written as a Fetch writes it."""
    meta = {"facets": ["index", "mc", "gics", "theme"], "themes": THEMES, "board": "earnings", "indexes": ["SP500"], "index_labels": {"SP500": "S&P 500"}}
    with (mock.patch.object(report, "OUTPUT_DIR", path.parent), mock.patch.object(report.read, "picked", lambda: WATCHED),
          mock.patch.object(report.universe, "filter_fields", fields), mock.patch.object(report, "filters_meta", lambda *a, **k: meta),
          mock.patch.object(rotation_reference, "rotation_etfs", lambda: {"XLI": {"group": "sector"}, "TNX": {"group": "yield"}})):
        report.export_html(rows, [], {c.ticker: nrc_from_card(c, WATCHED) for c in rows}, filename=path.name, filter_stats=stats, run_at=RUN_AT, **notes)
    return path.read_text(encoding="utf-8")


def answers(folder: Path) -> dict[str, dict]:
    """Every answer the screen has a look for: the page, no events, no card, no page and another version's page."""
    page, empty, bare, old = (folder / f"{name}.html" for name in ("page", "empty", "bare", "old"))
    write_page(page, cards(), STATS, data_day="2026-12-23")
    write_page(bare, [], {**STATS, "passed": 0, "bypassed": 0, "filtered": 41, "excluded": []})
    message, hint = runners._no_events_text(DAY, DAY)
    runners._write_empty_board(empty, "Earnings Radar", message, hint)
    old.write_text("<html><body><div id='board'></div></body></html>", encoding="utf-8")
    out = {name: v2_split.answer(path) for name, path in (("page", page), ("empty", empty), ("bare", bare), ("none", folder / "absent.html"), ("old", old))}
    out["empty"].update(last_sync="Generated 2026-12-24T11:35:00+00:00", asof="2026-12-24T11:35:00+00:00")
    return out


def text(folder: Path) -> str:
    return json.dumps(answers(folder), ensure_ascii=False, indent=1) + "\n"


def v1_text(folder: Path) -> str:
    html = write_page(folder / "page.html", cards(), STATS)
    sections = [n for n in v2_split.tree(html).walk() if "section" in v2_split.names_of(n) and n.all("tr", has="data-ticker")]
    return json.dumps({"detail": v2_split._block(html, "const DETAIL_DATA = "), "decision": v2_split._block(html, "const DECISION_DATA = "),
                       "sections": [[tr.attrs for tr in s.all("tr", has="data-ticker")] for s in sections]}, ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        SAMPLE.parent.mkdir(parents=True, exist_ok=True)
        V1.write_text(v1_text(Path(tmp)), encoding="utf-8")
        sys.stdout.write(f"{SAMPLE.write_text(text(Path(tmp)), encoding='utf-8')} characters\n")
