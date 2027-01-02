"""R6 — Macro (warning only). Table-driven, no network.

Pin: unavailable is None (never 0); a beta above ``R6_RATE_VETO`` is a warning, never a block, said in words and without its
figure (avo, 31 Dec 2026); below the cut nothing is said and nothing is taken off. yield_beta needs >=20 paired returns and
nonzero yield variance. The cases are written off the constant, so a recalibration (#635) does not silently turn a warning case
into a mild one.
"""
from datetime import date, timedelta

import pytest

from revenuechaser.core.config import R6_RATE_VETO
from revenuechaser.module_earnings_radar.rules.rule6_macro import score, yield_beta

ABOVE = R6_RATE_VETO + 1.0
STRONG = "moved strongly with the 10-year yield in the last 60 sessions; in the past most of this faded in the next 60"
WEAK = "moved with the 10-year yield in the last 60 sessions, but the link is weak"


def _series(n=22, duration=10.0, y0=4.00, dy_pp=0.10, p0=100.0):
    """n dated (stock, yield-percent) points whose OLS beta ≈ -duration.

    Yield *changes* must vary (constant Δy makes var(Δy)=0 and beta undefined).
    """
    stock, yld = {}, {}
    price = p0
    y = y0
    start = date(2026, 1, 5)
    for i in range(n):
        d = (start + timedelta(days=i)).isoformat()
        stock[d] = price
        yld[d] = y
        step = 0.0 if dy_pp == 0 else dy_pp * (0.5 + (i % 3) * 0.5)
        price *= 1.0 + (-duration * (step / 100.0))
        y += step
    return stock, yld


def test_no_signals_unavailable_not_zero():
    r = score()
    assert r.available is False
    assert r.score is None
    assert r.coverage == 0
    assert r.flags == []


@pytest.mark.parametrize("beta", [ABOVE, -ABOVE, 3 * ABOVE])
@pytest.mark.parametrize("t, said", [(3.1, STRONG), (-2.0, STRONG), (1.99, WEAK), (None, WEAK)])
def test_the_warning_is_a_sentence_without_the_figure(beta, t, said):
    """#635 (owner, 10 Nov 2026): a beta with no t statistic has no evidence it is real, so it is noisy by definition."""
    r = score(rate_sensitivity=beta, beta_tstat=t)
    assert r.reasons == [said] and r.flags == [] and r.available is True
    assert r.raw_metrics["rate_badge"] is True and r.raw_metrics["noisy_beta"] is (said == WEAK)
    assert r.raw_metrics["rate_sensitivity"] == pytest.approx(beta)      # the daily record keeps the figure


def test_a_rate_event_beside_the_report_is_named_and_never_blocks():
    """avo, 23 Dec 2026: "Engel kalksın, uyarı kalsın" (#2291). The drawer shows only a rule's first reason, so both stand in it."""
    r = score(rate_sensitivity=ABOVE, rate_event_overlap=True, beta_tstat=3.1)
    assert r.reasons == [f"{STRONG}, FOMC/CPI day beside the report"]
    assert r.flags == [] and r.score == -15.0


@pytest.mark.parametrize("t", [1.2, None])
def test_a_weak_link_is_not_tied_to_the_rate_event(t):
    r = score(rate_sensitivity=ABOVE, rate_event_overlap=True, beta_tstat=t)
    assert r.reasons == [WEAK] and r.score == 0.0


def test_an_unknown_overlap_is_not_an_overlap():
    """E5d (#372): ``None`` means the stored calendar does not span the window: nothing is said about an overlap."""
    r = score(rate_sensitivity=ABOVE, rate_event_overlap=None, beta_tstat=3.1)
    assert r.reasons == [STRONG] and r.score == 0.0


@pytest.mark.parametrize("beta", [R6_RATE_VETO, R6_RATE_VETO - 0.1, 23.0, 5.0])
def test_up_to_the_cut_there_is_no_warning_and_nothing_is_taken_off(beta):
    """23.0 stood above the second cut (22), which was never tested and is gone (avo, 31 Dec 2026)."""
    r = score(rate_sensitivity=beta, beta_tstat=3.1)
    assert (r.reasons, r.flags, r.score, r.available) == (["no macro concerns"], [], 0.0, True)
    assert "rate_badge" not in r.raw_metrics
    beside = score(rate_sensitivity=beta, rate_event_overlap=True, beta_tstat=3.1)
    assert beside.reasons == ["FOMC/CPI day beside the report, no strong move with the 10-year yield"] and beside.score == 0.0


class TestYieldBeta:
    def test_duration_ten_recovers(self):
        stock, yld = _series(n=25, duration=10.0)
        b = yield_beta(stock, yld)
        assert b == pytest.approx(-10.0, abs=0.05)

    def test_too_few_observations_is_none(self):
        stock, yld = _series(n=10, duration=10.0)
        assert yield_beta(stock, yld) is None

    def test_empty_is_none(self):
        assert yield_beta({}, {"2026-01-01": 4.0}) is None
        assert yield_beta({"2026-01-01": 100.0}, {}) is None

    def test_zero_yield_variance_is_none(self):
        stock, yld = _series(n=25, duration=10.0, dy_pp=0.0)
        assert yield_beta(stock, yld) is None

    def test_unpaired_dates_ignored(self):
        stock, yld = _series(n=25, duration=5.0)
        yld["1999-01-01"] = 3.0
        stock["1999-12-31"] = 1.0
        b = yield_beta(stock, yld)
        assert b == pytest.approx(-5.0, abs=0.05)


# The |beta| of every card of the one run that is still on disk (``earnings_radar_latest.html``, 10 Nov 2026:
# 35 cards, the 33 whose R6 reason printed a figure), read read-only on homesrv on 20 Nov 2026 and filed on
# #635. It is the only measured distribution of this rule's input that exists — the per-card history went with
# #860 — so the thresholds are checked against it rather than against a number someone liked.
MEASURED_ABS_BETA = (
    2.5, 2.8, 3.1, 3.3, 3.5, 3.8, 6.2, 6.4, 6.4, 6.6, 7.4, 7.6, 8.3, 10.1, 10.1, 12.6, 14.1, 15.7, 15.7,
    16.0, 16.7, 16.8, 16.8, 17.9, 21.6, 22.4, 22.9, 23.4, 24.4, 25.8, 27.3, 33.6, 47.4,
)


def _share_above(cut: float) -> float:
    return sum(1 for b in MEASURED_ABS_BETA if b > cut) / len(MEASURED_ABS_BETA)


class TestTheThresholdsSitInTheTail:
    """#635 item 1: the badge has to land on a tail of the beta's own scale, not on the body.

    The old pair (2.0 / 4.0) was on another scale: it marked 100% and 82% of a run's names, and that is how
    one Fetch went from 0 to 8 ``NO_TRADE``.
    """

    def test_the_veto_cut_marks_a_tail_not_the_body(self):
        share = _share_above(R6_RATE_VETO)
        assert share <= 0.15, f"R6_RATE_VETO={R6_RATE_VETO} warns on {share:.0%} of the measured run"
        median = sorted(MEASURED_ABS_BETA)[len(MEASURED_ABS_BETA) // 2]
        assert R6_RATE_VETO > median
