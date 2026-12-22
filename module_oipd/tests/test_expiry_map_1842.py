"""The expiry map (#1842): net gamma, vega and vanna by strike x expiry. Every row here is hand-written."""
from __future__ import annotations

import math

import pytest

from revenuechaser.core import gex
from revenuechaser.module_oipd import config, engine, expiry_map, opd_math, report, uw_chain

ASOF, NEAR, FAR = "2026-12-01", "2026-12-31", "2027-03-01"


def _c(strike, side="C", oi=10, *, expiry=NEAR, gamma=0.02, iv=0.3, root="TST"):
    return {"strike": float(strike), "option_type": side, "open_interest": oi, "expiry": expiry, "gamma": gamma,
            "iv": iv, "root": root}


def _map(contracts, spot=100.0):
    return expiry_map.build(contracts, contracts, spot, ASOF)


def _measure(xm, key="gamma"):
    return next(m for m in xm["measures"] if m["key"] == key)


def _page(xm, **extra):
    p = engine._empty_payload("TST", extra.pop("error", None))
    p.update(asof=ASOF, spot=100.0, expiry_map=xm, **extra)
    return report.render_oipd_dashboard(p)


def test_gamma_is_the_house_convention():
    rows = [_c(100), _c(100, "P", 4), _c(110, "P", 5, gamma=0.01)]
    m = _measure(_map(rows))
    assert [(r["strike"], r["cells"]) for r in m["rows"]] == [(110.0, [-500.0]), (100.0, [1200.0])]
    house = gex.strike_exposure([{**r, "option_type": "call" if r["option_type"] == "C" else "put"} for r in rows], 100.0)
    assert {r["strike"]: r["net"] for r in house} == {r["strike"]: r["cells"][0] for r in m["rows"]}


@pytest.mark.parametrize("side", ["C", "P"])
def test_vega_and_vanna_match_the_price_model(side):
    s, k, t, h = 100.0, 108.0, 30 / 365, 1e-4
    r = config.RISK_FREE_RATE

    def price(spot, iv):
        return opd_math.black76_price(spot * math.exp(r * t), k, t, r, iv, side)

    c = _c(k, side)
    vega = lambda spot: (price(spot, 0.3 + h) - price(spot, 0.3 - h)) / (2 * h)  # noqa: E731
    assert expiry_map.vega(c, s, t) == pytest.approx(vega(s), rel=1e-4)
    assert expiry_map.vanna(c, s, t) == pytest.approx((vega(s + .01) - vega(s - .01)) / .02 * s, rel=1e-3)


def test_leaders_and_totals_use_every_strike(monkeypatch):
    monkeypatch.setattr(config, "MAP_STRIKES", 1)
    m = _measure(_map([_c(90, "P", 30), _c(100, "C", 5), _c(105, "C", 1), _c(110, "C", 9, expiry=FAR)]))
    assert m["leaders"] == [(90.0, -6000.0), (110.0, 1800.0)]
    assert [r["strike"] for r in m["rows"]] == [110.0, 90.0], "the top strike plus every leader"
    assert m["totals"] == [-4800.0, 1800.0] and m["strikes_total"] == 4
    assert m["gross_share"] == pytest.approx(7800 / 9000)


def test_equal_exposure_leads_at_the_strike_nearer_spot():
    assert _measure(_map([_c(80), _c(95), _c(120)]))["leaders"][0][0] == 95.0


def test_missing_inputs_are_skipped_and_counted_never_zero():
    rows = [_c(100, oi=60), _c(105, oi=None), _c(110, oi=40, gamma=None), _c(115, oi=0), _c(120, oi=0, iv=None),
            _c(100, oi=7, root="TST1")]
    xm = _map(rows)
    g, v = _measure(xm), _measure(xm, "vega")
    assert (xm["contracts"], xm["no_oi"], xm["roots_dropped"]) == (5, 1, ["TST1"])
    assert [r["strike"] for r in g["rows"]] == [120.0, 115.0, 100.0]
    assert (g["contracts_used"], g["oi_unused_share"]) == (3, pytest.approx(0.4))
    assert (v["contracts_used"], v["oi_unused_share"]) == (3, 0)
    assert _map(rows, spot=None) is None and expiry_map.build(rows, [], 100.0, ASOF) is None


def test_the_chain_rows_carry_gamma():
    row = {"option_symbol": "TST261231C00100000", "gamma": 0.02}
    assert uw_chain.map_quote_rows([row])[0]["gamma"] == uw_chain.map_rows([row])[0]["gamma"] == 0.02


def test_the_page_draws_one_button_and_table_per_measure_even_without_a_fit():
    html = _page(_map([_c(90, "P", 30), _c(110, expiry=FAR), _c(105, oi=None)]), error="No expiry could be fitted")
    assert html.count("data-measure=") == html.count('<table class="mini xmap">') == len(expiry_map.MEASURES)
    assert "No expiry could be fitted" in html and "Nothing to show yet." not in html
    assert '<td class="xn4 lead">★ -6.00K</td><td>—</td>' in html
    assert "no open interest figure on 1" in html
    assert 'data-view="map"' not in html, "no switch when only the map can show"


def test_the_view_switch_needs_a_map():
    assert 'data-view="map"' in _page(_map([_c(90)])) and 'data-view="map"' not in _page(None)
    assert "Nothing to show yet." in _page(None, error="No stored chain")


def test_a_leader_at_the_share_price_is_on_the_lower_side():
    html = _page(_map([_c(100)]))
    assert '<div class="v">$100</div><div class="l">Nearest leader at or below the share price' in html


def test_the_low_coverage_line_turns_amber():
    assert 'class="xnote low"' in _page(_map([_c(90), _c(95, oi=None)]))
    assert 'class="xnote low"' in _page(_map([_c(90, oi=80), _c(95, oi=20, gamma=None)]))
    assert 'class="xnote low"' not in _page(_map([_c(90, oi=95), _c(95, oi=5, gamma=None)]))


@pytest.mark.parametrize("value, text", [(944272, "+944K"), (-1.2399e6, "-1.24M"), (999960, "+1.00M"), (0.2, "0"), (0.7, "0"),
                                         (12345, "+12.3K"), (-321, "-321")])
def test_money_is_compact(value, text):
    assert report._money(value) == text
