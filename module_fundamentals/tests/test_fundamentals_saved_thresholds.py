"""Live-funnel PR 4: the scan scores with the saved thresholds and sector cut (``settings.effective``)."""
from __future__ import annotations

from revenuechaser.module_fundamentals import freeze, matrix, screeners
from revenuechaser.module_fundamentals import settings as fund_settings


def _saved(monkeypatch, values: dict):
    monkeypatch.setattr(fund_settings, "_stored", lambda: {"values": values, "overridden": sorted(values)})


def _defaults_keep_the_labels_the_board_always_had():
    q = screeners.evaluate_quality({"rev_growth_ttm": 0.25, "gross_margin": 0.4, "net_debt_ebitda": 1.0})
    assert [r["label"] for r in q["rules"]] == ["Growth ≥20% or ROIC ≥15%", "Gross margin ≥30%",
                                                "Net Debt / EBITDA < 3×"]
    assert [r["threshold"] for r in q["rules"]] == ["≥20% / ≥15%", "≥ 30%", "< 3.0×"]
    mo = screeners.evaluate_momentum({"dist_52w_pct": 0.9, "rs_6m": 0.1, "above_200d": True})
    assert [r["label"] for r in mo["rules"]][:2] == ["Within 25% of 52-week high", "6-month RS vs SPY positive"]
    assert [r["threshold"] for r in mo["rules"]][:2] == ["≥ 75% of high", "> 0 pp"]
    assert screeners.evaluate_rule_of_40({"ro40": 45.0})["rules"][0]["threshold"] == "≥ 40"


def test_a_saved_threshold_decides_the_rule_and_names_its_line(monkeypatch):
    _defaults_keep_the_labels_the_board_always_had()      # with nothing saved, the labels are the board's own
    _saved(monkeypatch, {"RO40_MIN": 50.0, "GM_MIN": 0.45, "RS_6M_MIN": 0.05})
    t = fund_settings.effective().thresholds
    assert t["RO40_MIN"] == 50.0 and t["GROWTH_MIN"] == screeners.defaults()["GROWTH_MIN"]
    ro = screeners.evaluate_rule_of_40({"ro40": 45.0}, t)
    assert ro["passed"] is False and ro["rules"][0]["threshold"] == "≥ 50"
    assert screeners.evaluate_rule_of_40({"ro40": 49.96}, t)["score"] == "49.9"     # never the line itself
    gm = screeners.evaluate_quality({"gross_margin": 0.4}, t)["rules"][1]
    assert gm["passed"] is False and gm["label"] == "Gross margin ≥45%"
    rs = screeners.evaluate_momentum({"rs_6m": 0.03}, t)["rules"][1]
    assert rs["passed"] is False and rs["threshold"] == "> 5 pp"
    assert matrix.thresholds(t) == t


def test_the_sector_cut_and_the_model_versions(monkeypatch):
    _saved(monkeypatch, {})
    assert fund_settings.effective().excluded_sectors == ("Financial Services", "Real Estate")
    board, turn = freeze.model_version(), freeze.turnaround_model_version()

    _saved(monkeypatch, {"CUT_REAL_ESTATE": 0})
    assert fund_settings.effective().excluded_sectors == ("Financial Services",)
    assert freeze.model_version() != board and freeze.turnaround_model_version() != turn

    # A rule threshold scores the board, not the turnaround mode.
    _saved(monkeypatch, {"RO40_MIN": 50.0})
    assert freeze.model_version() != board and freeze.turnaround_model_version() == turn


def test_the_freeze_hashes_the_runs_own_saved_values(monkeypatch):
    _saved(monkeypatch, {})
    board = freeze.model_version()
    _saved(monkeypatch, {"RO40_MIN": 50.0})              # saved after the run scored at the defaults
    assert freeze.model_version({}) == board != freeze.model_version()
    assert freeze.model_version({"RO40_MIN": 50.0}) == freeze.model_version()
