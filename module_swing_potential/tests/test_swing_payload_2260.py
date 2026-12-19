"""#2260: the Swing board's entry, quality wording, average quality, scanned-universe tile; #2542 no own calendar fallback."""
from __future__ import annotations

from pathlib import Path

import pytest

from revenuechaser.core import earnings_dates
from revenuechaser.module_swing_potential import config, pipeline, ranking
from revenuechaser.module_swing_potential.pipeline import build_payload
from revenuechaser.module_swing_potential.report import render_swing_dashboard


def test_execution_levels_keeps_the_entry_unrounded():
    assert ranking.execution_levels({"price": 12.3456, "atr14": 0.5})["entry"] == 12.3456


def test_quality_docstring_names_the_seven_rule_denominator():
    doc = ranking.quality_403030.__doc__ or ""
    assert "Q/7" in doc
    assert "Qullamaggie (7)" in doc


def _gate(n: int) -> dict:
    rules = [{"id": f"r{i}", "label": "rule", "unit": "ratio", "passed": True, "actual": 1.0,
              "threshold": "ok"} for i in range(n)]
    return {"name": "gate", "passed": n > 0, "score": f"{n}/{n}" if n else "0/0", "known": n,
            "total": n, "rules": rules}


def _row(ticker: str, m: int, w: int, q: int) -> dict:
    return {"ticker": ticker, "name": ticker, "market_cap": 1e9, "sector": "Technology",
            "industry": "Software", "themes": [], "earnings_date": None,
            "ind": {"price": 20.0, "atr14": 0.5, "m": m, "w": w, "q": q}, "ohlc_stale": False}


def test_avg_quality_is_taken_over_every_passing_candidate_before_top_n(monkeypatch):
    monkeypatch.setattr(pipeline, "evaluate_minervini",
                        lambda ind, rs_rating=None, eff=None: _gate(ind["m"]))
    monkeypatch.setattr(pipeline, "evaluate_weinstein", lambda ind, eff=None: _gate(ind["w"]))
    monkeypatch.setattr(pipeline, "evaluate_qullamaggie", lambda ind, eff=None: _gate(ind["q"]))
    monkeypatch.setattr(pipeline, "evaluate_direction", lambda ind: _gate(1))
    payload = build_payload([_row("AAA", 8, 5, 7), _row("BBB", 4, 5, 7), _row("CCC", 0, 5, 7)], top_n=1)
    assert [c["ticker"] for c in payload["candidates"]] == ["AAA"]
    assert payload["avg_quality"] == pytest.approx(80.0)
    assert payload["summary"]["avg_quality"] == pytest.approx(80.0)


def test_report_universe_tile_shows_filtered_universe_and_the_stored_total():
    payload = build_payload([], run_stats={"raw_universe": 9000, "filtered_universe": 561})
    html = render_swing_dashboard(payload)
    assert '<div class="v">561</div><div class="l">Scanned Universe</div>' in html
    assert "of 9,000 stored · US-listed" in html


def test_swing_has_no_own_calendar_fallback_2542():
    """#2542: run_screen overlays the served calendar for every board, so Swing's own fallback is gone."""
    import inspect
    assert "calendar" not in inspect.signature(pipeline._compute_row).parameters
    assert not hasattr(earnings_dates, "served_next_dates")


def test_config_comment_and_totals_name_seven_qullamaggie_rules():
    """#2339 BC-SWING-D11: the config comment's denominator is the rule total the code divides by."""
    src = Path(config.__file__).read_text(encoding="utf-8")
    assert config.Q_RULE_TOTALS["qullamaggie"] == 7
    assert "Qullamaggie/7" in src and "Qullamaggie/6" not in src
