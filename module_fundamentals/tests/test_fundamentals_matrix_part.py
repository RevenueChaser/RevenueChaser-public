"""The ``fund-matrix`` part (live-funnel plan PR 1, claude-coordinator
``repos/revenuechaser/board_fundamentals/plans/2026-12-11_0010_live-funnel-and-saved-thresholds-plan.md``, with its
section 8 corrections): states agree with the screeners, rounding never crosses a line, the exits add up, and the
part stays under the 50 kB gzip line."""
from __future__ import annotations

import gzip
import json
import random

from revenuechaser.core import tristate as tri
from revenuechaser.core.v2_envelope import WARN_PART_GZIP_BYTES
from revenuechaser.module_fundamentals import config, matrix, pipeline, report, screeners
from revenuechaser.module_fundamentals.tests.test_fundamental import _m


def _random_metrics(rnd: random.Random) -> dict:
    def g(f, p=0.08):
        return None if rnd.random() < p else f()
    return _m(ro40=g(lambda: rnd.uniform(-200, 200)), ro40_basis=rnd.choice(["TTM", "FY", "FY (EBITDA)", None]),
              rev_growth_ttm=g(lambda: rnd.uniform(-0.6, 2.5)), roic=g(lambda: rnd.uniform(-0.5, 0.6)),
              gross_margin=g(lambda: rnd.uniform(0, 0.9)), net_debt_ebitda=g(lambda: rnd.uniform(-5, 10), 0.3),
              net_cash=rnd.choice([True, False, None]), dist_52w_pct=g(lambda: rnd.uniform(0.2, 1)),
              rs_6m=g(lambda: rnd.uniform(-0.8, 1.5)), above_200d=rnd.choice([True, False, None]),
              ttm_revenue=rnd.choice([None, 5e6, rnd.uniform(1e7, 1e10)]), old_period=rnd.random() < 0.05)


def _page(st: str, val, ok) -> bool | None:
    """What the page reads off one column at the scan's own threshold."""
    return {"v": lambda: ok(val), "P": lambda: True, "F": lambda: False}.get(st, lambda: None)()


def test_every_state_reads_as_the_screeners_judge_it():
    rnd = random.Random(1187)
    for _ in range(3000):
        m = _random_metrics(rnd)
        s = matrix.states(m)
        ro40 = screeners.evaluate_rule_of_40(m)["rules"][0]["passed"]
        q = {r["id"]: r["passed"] for r in screeners.evaluate_quality(m)["rules"]}
        mo = {r["id"]: r["passed"] for r in screeners.evaluate_momentum(m)["rules"]}
        assert _page(*s["ro40"], lambda v: v >= config.RO40_MIN) is ro40, m
        growth = _page(*s["rev_growth_ttm"], lambda v: v >= config.GROWTH_MIN)
        roic = _page(*s["roic"], lambda v: v >= config.ROIC_MIN)
        assert tri.either(growth, roic) is q["growth_or_roic"], m
        assert _page(*s["gross_margin"], lambda v: v >= config.GM_MIN) is q["gross_margin"], m
        assert _page(*s["net_debt_ebitda"], lambda v: v < config.ND_EBITDA_MAX) is q["net_debt_ebitda"], m
        assert _page(*s["near_52w_high"], lambda v: v >= 1 - config.DIST_52W_MAX) is mo["near_52w_high"], m
        assert _page(*s["rs_6m"], lambda v: v > config.RS_6M_MIN) is mo["rs_6m"], m
        assert _page(*s["above_200d"], None) is mo["above_200d"], m


def test_rounding_never_moves_a_value_across_a_line_on_the_grid():
    ops = {"ge": lambda v, t: v >= t, "lt": lambda v, t: v < t, "gt": lambda v, t: v > t}
    rnd = random.Random(1884)
    for key, (digits, op) in matrix._DIGITS.items():
        step = 10 ** -digits
        for _ in range(2000):
            t = round(rnd.randint(-300, 300) * step * 5, digits)       # a threshold on the slider's grid
            v = t + rnd.choice([-1, 1]) * rnd.random() * step * rnd.choice([0.01, 0.5, 3])
            assert ops[op](matrix.shown(key, v), t) == ops[op](v, t), (key, v, t)
    assert matrix.shown("gross_margin", 0.2999) == 0.299         # never ships as 0.300
    assert matrix.shown("rs_6m", 0.0001) == 0.001 and matrix.shown("rs_6m", -0.0004) == 0.0
    assert matrix.shown("ro40", None) is None


def _row(t: str, **kw) -> dict:
    return {"ticker": t, "name": t, "price": 50.0, "market_cap": 1e9, "sector": "Technology", "industry": "Software",
            "themes": [], "earnings_date": None, "period": "", "metrics": _m(**kw)}


def test_the_exits_match_the_funnel(rawstore_tmp_db):
    good = dict(rev_growth_ttm=0.30, fcf_margin=0.20, gross_margin=0.35, roic=0.20, net_debt_ebitda=2.0,
                ttm_revenue=5e8)
    trend = dict(dist_52w_pct=0.90, rs_6m=0.05, above_200d=True)
    rows = [_row("CARD", ro40=50.0, **good),
            _row("MOMO", ro40=10.0, rev_growth_ttm=0.0, roic=0.0, gross_margin=0.1, net_debt_ebitda=5.0, **trend),
            _row("UNJD"),
            _row("NONE", ro40=10.0, rev_growth_ttm=0.0, roic=0.0, gross_margin=0.1, net_debt_ebitda=5.0)]
    stats: dict = {}
    p = pipeline.build_payload(rows, run_stats=stats)
    fm = p["fund_matrix"]
    assert fm["n"] == 4 and fm["tickers"] == ["CARD", "MOMO", "NONE", "UNJD"]      # by ticker
    assert fm["exit"] == "kmnj"
    drops = {k: names for k, _, names in stats["screen_drops"]}
    assert fm["exit"].count("k") == stats["passed_screens"]
    assert fm["exit"].count("m") == len(drops["momentum_only"]) and fm["exit"].count("j") == len(drops["not_judged"])
    assert all(len(c["s"]) == 4 for c in (*fm["rules"].values(), fm["rev_growth_ttm"], fm["roic"]))
    assert p["thresholds"]["RO40_MIN"] == config.RO40_MIN and len(p["thresholds"]) == 7
    head = report.v2_head_part(p)["fund-head"]
    assert "fund_matrix" not in head and head["thresholds"] == p["thresholds"]
    assert report.v2_matrix_part(p) == {"fund-matrix": fm}
    assert report.v2_matrix_part({}) == {}


def test_the_part_stays_under_the_part_line():
    rnd = random.Random(412)
    rows = [(f"T{i:04d}.XY", _random_metrics(rnd), rnd.choice("kmjn")) for i in range(2248)]   # 11 Dec: 2,248 names
    body = json.dumps(matrix.build(rows), separators=(",", ":")).encode()
    assert len(gzip.compress(body)) < WARN_PART_GZIP_BYTES == 50_000
