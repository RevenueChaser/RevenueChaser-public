"""Rule 6: Macro warning — 0% composite weight, never a direction vote, never a block.

Says on the card that the share moved with the 10-year yield, and whether a
rate event (FOMC/CPI) falls beside its report. It blocked such a card
(``NO_TRADE``) until 23 Dec 2026; avo: "Engel kalksın, uyarı kalsın" (#2291).
The score is audit-only (like R4's vol-edge).

Live input (wired):
- OLS beta of ticker daily returns vs Δ 10Y yield (FRED DGS10 in decimal,
  so beta ≈ equity duration). ``|beta| > R6_RATE_VETO`` is the warning, the
  only cut the past was read with (config, #635). Fewer than 20 paired
  observations, or zero yield variance, is unavailable — never a 0 fill.
- The card says it in words and without the figure: the claimed size did not
  come true in the past, the direction did. The figure is kept in the metrics.

The FX, regulatory, geopolitical, consensus and real-yield inputs were never
wired (no caller passed them) and are gone (#2248 xs3-26-I2).
"""
from typing import Optional

from revenuechaser.core.config import (
    SCORE_RANGE,
    R6_MIN_OBS as MIN_OBS,
    R6_RATE_VETO as RATE_VETO,
)
from revenuechaser.module_earnings_radar.models import RuleResult

#: The warning's two sentences (avo, 31 Dec 2026). "Most of this faded" was measured on names with a t of 2 or more only.
STRONG = "moved strongly with the 10-year yield in the last 60 sessions; in the past most of this faded in the next 60"
WEAK = "moved with the 10-year yield in the last 60 sessions, but the link is weak"


def pairs(dates: list[str], stock_by_date: dict[str, float], yield_by_date: dict[str, float],
          exclude: frozenset | set = frozenset()) -> tuple[list[float], list[float]]:
    """``(returns, yield changes)`` over consecutive ``dates`` (sorted, common to both): the pairs R6's beta and
    its t-stat (``pipeline.yield_beta_tstat``) are both formed from. A pair whose return holds a date in ``exclude``
    (the date itself has no yield on a bond holiday) or with a missing (or zero start) value is left out; the yield change is in decimal (percent / 100)."""
    r, dy = [], []
    for a, b in zip(dates, dates[1:]):
        if any(a < d <= b for d in exclude):
            continue
        p0, p1 = stock_by_date[a], stock_by_date[b]
        y0, y1 = yield_by_date[a], yield_by_date[b]
        if p0 in (None, 0) or p1 is None or y0 is None or y1 is None:
            continue
        r.append((p1 - p0) / p0)
        dy.append((y1 - y0) / 100.0)
    return r, dy


def yield_beta(
    stock_by_date: dict[str, float],
    yield_by_date: dict[str, float],
    min_obs: int = MIN_OBS,
    *,
    exclude: frozenset | set = frozenset(),
) -> Optional[float]:
    """OLS beta of stock simple returns vs Δ 10Y yield (decimal).

    FRED DGS10 arrives in percent (4.25); divide by 100 so a duration-10
    name prints near −10. Common dates only. ``None`` when the window is
    too short or yield did not move. A return that ends on a date in ``exclude`` (an earnings reaction session,
    pipeline._gap_sessions) is left out: "earnings-gap days are dropped from beta" (redesign.md R6, review N1).
    """
    if not stock_by_date or not yield_by_date:
        return None
    dates = sorted(set(stock_by_date) & set(yield_by_date))
    if len(dates) < min_obs + 1:
        return None
    r, dy = pairs(dates, stock_by_date, yield_by_date, exclude)
    if len(r) < min_obs:
        return None
    n = len(r)
    mean_r = sum(r) / n
    mean_dy = sum(dy) / n
    var_dy = sum((x - mean_dy) ** 2 for x in dy)
    if var_dy == 0:
        return None
    cov = sum((ri - mean_r) * (di - mean_dy) for ri, di in zip(r, dy))
    return cov / var_dy


def score(
    rate_sensitivity: Optional[float] = None,
    rate_event_overlap: Optional[bool] = None,
    beta_tstat: Optional[float] = None,
) -> RuleResult:
    score_val = 0.0
    reasons: list[str] = []
    raw_metrics: dict = {}
    live = False

    if rate_sensitivity is not None:
        live = True
        raw_metrics["rate_sensitivity"] = round(float(rate_sensitivity), 3)
        mag = abs(rate_sensitivity)
        # Warning above RATE_VETO; it names the rate event (FOMC/CPI) when one
        # overlaps the earnings window ±1 trading day.
        if mag > RATE_VETO:
            raw_metrics["rate_badge"] = True
            # No t statistic = no evidence the beta is real, so the rate event is not named (owner, 10 Nov 2026, #635).
            noisy = beta_tstat is None or abs(beta_tstat) < 2.0
            raw_metrics["noisy_beta"] = noisy
            raw_metrics["beta_tstat"] = round(float(beta_tstat), 2) if beta_tstat is not None else None
            warning = WEAK if noisy else STRONG
            if rate_event_overlap and not noisy:
                score_val -= 15
                # One line, because the drawer shows only a rule's first reason.
                warning += ", FOMC/CPI day beside the report"
            reasons.append(warning)
        elif rate_event_overlap:
            reasons.append("FOMC/CPI day beside the report, no strong move with the 10-year yield")

    if not live:
        return RuleResult(
            score=None,
            available=False,
            coverage=0,
            reasons=["no macro signal available"],
            flags=[],
            raw_metrics=raw_metrics,
        )

    score_val = max(SCORE_RANGE[0], min(SCORE_RANGE[1], score_val))
    return RuleResult(
        score=round(score_val, 1),
        available=True,
        coverage=1.0,
        reasons=reasons if reasons else ["no macro concerns"],
        flags=[],
        raw_metrics=raw_metrics,
    )
