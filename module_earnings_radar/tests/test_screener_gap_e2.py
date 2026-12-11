"""E2 (#372 ER-D / ER-1, DF10, DF12): a missing screener row is liquidity N/A, never AVOID.

A name the stored liquidity rows (the nightly Alpaca chain, #1860) do not cover is unknown liquidity, not thin
liquidity. Offline: the rows are pre-set on the pipeline.
"""
import json
from datetime import date, datetime, timezone

import pytest

from revenuechaser.module_earnings_radar.pipeline import EarningsPipeline

HEALTHY = {"calls": 1, "failed": 0, "failures": [], "auth_error": None, "breaker_open": False,
           "skipped_calls": 0}
COMPLETE = datetime(2026, 10, 6, 22, 0, tzinfo=timezone.utc).timestamp()
_STRONG = {"close": "50", "call_volume": "5000", "put_volume": "5000", "total_open_interest": "50000",
           "call_premium": "400000", "put_premium": "300000"}


def _pipeline(rows, tickers):
    cal = {t: {"earnings_date": "2026-08-14", "full_name": t, "sector": "Technology",
               "expected_move_perc": 0.05} for t in tickers}
    p = EarningsPipeline(tickers, cal_meta=cal)
    p._screener_cache = rows
    p._dgs10_cache = {}
    return p


def test_a_missing_screener_row_reads_n_a_never_thin():
    p = _pipeline({"AAA": dict(_STRONG)}, ["AAA", "BBB"])
    cards = {c.ticker: c for c in p.run(use_preselect=False)}
    assert set(cards) == {"AAA", "BBB"}
    miss = cards["BBB"]
    assert miss.liquidity_label == "N/A"
    assert miss.trade_read != "AVOID"
    badges = json.loads(miss.badges_json)
    assert "NO SCREENER ROW" in badges and "LOW LIQUIDITY" not in badges
    have = cards["AAA"]
    assert have.liquidity_label in ("Excellent", "Tradeable")
    assert "NO SCREENER ROW" not in json.loads(have.badges_json)


def test_a_present_row_with_zero_oi_is_still_thin_and_avoid():
    p = _pipeline({"AAA": {"close": "50", "call_volume": "0", "put_volume": "0",
                           "total_open_interest": "0"}}, ["AAA"])
    (card,) = p.run(use_preselect=False)
    assert card.liquidity_label == "Thin" and card.trade_read == "AVOID"
    assert "NO SCREENER ROW" not in json.loads(card.badges_json)


def test_preselect_keeps_a_name_with_no_screener_row_after_every_name_with_one():
    """avo, 11 Dec 2026: "kartlar kalsin liqidite n.a. olsun" -- no row is no reason to drop the card."""
    ts = [f"T{i:02d}" for i in range(25)]
    missing = {t for i, t in enumerate(ts) if i % 5 == 0}
    rows = {t: dict(_STRONG) for t in ts if t not in missing}
    p = _pipeline(rows, ts)
    scoring = p.preselect(set())
    assert set(scoring) == set(ts)
    assert set(scoring[-len(missing):]) == missing                  # ranked after every name with a row
    assert all(p._filter_outcome[t] == ("passed", ["no screener row"]) for t in missing)
    assert "no screener row" not in p._filter_stats["by_reason"]
    assert p._filter_stats["no_row"] == len(missing)


def test_a_watchlist_name_with_no_screener_row_is_still_bypassed():
    ts = [f"T{i:02d}" for i in range(25)]
    rows = {t: dict(_STRONG) for t in ts if t != "T00"}
    p = _pipeline(rows, ts)
    assert "T00" in p.preselect({"T00"})
    assert p._filter_outcome["T00"][0] == "bypassed"






def test_the_board_marks_n_a_liquidity_zero_and_carries_the_new_drawer_fields():
    from revenuechaser.module_earnings_radar.models import TradeCard
    from revenuechaser.module_earnings_radar.report import export_html
    card = TradeCard(ticker="AAA", name="A Co", cluster="Technology", earnings_date=date(2026, 8, 11),
                     liquidity_label="N/A", trade_read="NEUTRAL", trade_read_reason="Mixed — no clear edge",
                     past_1w="+1.2%", past_1d="+0.3%")
    content = export_html(
        [card], [], {},
        notice="cards without a stored liquidity row read liquidity N/A").read_text(encoding="utf-8")
    assert 'data-liq="0"' in content
    assert "cards without a stored liquidity row" in content
    assert '"trade_read_reason": "Mixed — no clear edge"' in content
    assert '"past_1w": "+1.2%"' in content
