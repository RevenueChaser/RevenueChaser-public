"""What a card says must fit what the code did (audit of 26 Dec 2026, findings 2, 3, 5, 8 and 10). Offline; every row is made up."""
from __future__ import annotations

import pytest

from revenuechaser.module_earnings_radar import v2_split
from revenuechaser.module_earnings_radar.rules.rule3_financial import Minus, score
from revenuechaser.module_earnings_radar.tests import radar_rows
from revenuechaser.module_earnings_radar.tests.test_shown_fields_2819 import (  # noqa: F401 - the clock and the store
    _bars, _pipeline, _store_and_clock)

ENDS = [f"{y}-{md}" for y in (2026, 2025) for md in ("09-30", "06-30", "03-31", "12-31")]
ENDS = sorted((e if not e.endswith("12-31") else f"{int(e[:4]) - 1}-12-31" for e in ENDS), reverse=True)


def _quarters(margins, **newest) -> list[dict]:
    rows = [{"fiscal_date": end, "revenue": 1e9, "operating_margin": m, "gross_margin": 0.3} for end, m in zip(ENDS, margins)]
    rows[0].update(newest)
    return rows


# ── the reason shown fits the sign of the score ──────────────────────────────

@pytest.mark.parametrize("cluster, rows, first", [
    # growth of 225 % beside a margin that fell 11.6 points: the margin set the score
    ("C1_saas", _quarters([-0.237] * 4 + [-0.121] * 4, revenue=3.25e9), "GAAP op. margin -23.7% vs YoY -12.1%"),
    ("C2_hardware", _quarters([0.12] * 8, inventory=1.6e9), "inventory is 160% of the quarter's revenue"),
    ("other", _quarters([0.05] * 8, revenue=0.7e9), "revenue down 30%"),
])
def test_a_negative_r3_score_shows_what_took_the_points(cluster, rows, first):
    got = score("ZQAA", cluster, rows)
    assert got.score < 0 and got.reasons[0].startswith(first), (got.score, got.reasons)


def test_a_positive_r3_score_shows_what_gave_the_points():
    got = score("ZQAA", "C6_energy_utilities", _quarters([0.25] * 8, revenue=0.8e9, gross_margin=0.40, cash_from_operations=0.3e9))
    assert got.score > 0 and any(isinstance(why, Minus) for why in got.reasons)
    assert got.reasons[0].startswith("strong energy margins 40%"), got.reasons


# ── the drawer's revenue ─────────────────────────────────────────────────────

def _drawn(tmp_path, cards) -> dict:
    page = v2_split.read_page(radar_rows.write_page(tmp_path / "page.html", cards))
    return {r["ticker"]: r for s in page["sections"] for r in s["rows"]}


def test_held_back_revenue_says_why_and_a_passed_name_was_not_filtered_out(tmp_path):
    rows = _drawn(tmp_path, radar_rows.cards())
    assert rows["ZQCC"]["card"]["noRevenue"] == "Not shown: no quarter is read once the report is filed." and "noRevenue" not in rows["ZQAA"]["card"]
    assert "Filtered out" not in str(rows["ZQCC"]["cells"]["ticker"])


def test_an_older_quarters_revenue_names_its_report():
    quarters = [{"q": q, "date": d, "eps_actual": 1.0, "eps_est": 1.0, "surprise_pct": 0.0, "surprise_dollar": 0.0, "implied": None, "actual": None,
                 "revenue_actual": rev, "revenue_est": None} for q, d, rev in (("Q3 26", "2026-09-30", 10.62e9), ("Q4 26", "2026-12-16", None))]
    assert dict(v2_split._figures(quarters)["revenue"])["Latest revenue"] == "$10.62B (report of 2026-09-30)"
    quarters[1]["revenue_actual"] = 11e9
    assert dict(v2_split._figures(quarters)["revenue"])["Latest revenue"] == "$11.00B"


# ── R4 once the report is out ────────────────────────────────────────────────

def test_iv_over_rv_is_read_before_the_report_only():
    def reasons(report: str) -> str:
        bars = _bars()
        bars[-5]["high"] *= 1.05   # a range on one day: the realized volatility is not nothing
        p = _pipeline(report=report, bars=bars)
        p._iv_store = {"ZQAA": {"iv30": 0.01, "iv_rank": 90.0}}
        return " ".join(p._score("ZQAA").rule_audit["rule4_volatility"]["reasons"])

    to_come, out = reasons("2026-12-28"), reasons("2026-12-17")
    assert "vol cheap" in to_come and "iv_rank high" in to_come and "report already out" not in to_come
    assert "vol cheap" not in out and "iv_rank high" not in out and "report already out" in out


def test_a_page_written_before_this_text_is_still_read(tmp_path):
    html = radar_rows.write_page(tmp_path / "page.html", radar_rows.cards())
    old = html.replace('"no_revenue"', '"another_key"')
    assert old != html and v2_split.read_page(old)["sections"]
