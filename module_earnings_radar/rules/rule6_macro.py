"""Rule 6: Macro veto — 0% composite weight, never a direction vote.

Answers one question for ``select_action``: should this event be blocked
(``NO_TRADE``) because the name is extremely rate-sensitive? A high
``|beta|`` vs the 10Y yield means duration risk; only the extreme bucket
sets a veto flag. The score is audit-only (like R4's vol-edge).

Live input (wired):
- OLS beta of ticker daily returns vs Δ 10Y yield (FRED DGS10 in decimal,
  so beta ≈ equity duration). ``|beta| > R6_RATE_HIGH`` is a reason;
  ``|beta| > R6_RATE_VETO`` is a veto. Both are calibrated to the measured
  scale of this beta (config, #635): the upper quartile and the top decile
  of a run's names, not 100% and 82% of them. Fewer than 20 paired
  observations, or zero yield variance, is unavailable — never a 0 fill.

The FX, regulatory, geopolitical, consensus and real-yield inputs were never
wired (no caller passed them) and are gone (#2248 xs3-26-I2).
"""
from typing import Optional

from revenuechaser.core.config import (
    SCORE_RANGE,
    R6_MIN_OBS as MIN_OBS,
    R6_RATE_HIGH as RATE_HIGH,
    R6_RATE_VETO as RATE_VETO,
)
from revenuechaser.module_earnings_radar.models import RuleResult


def pairs(dates: list[str], stock_by_date: dict[str, float], yield_by_date: dict[str, float],
          exclude: frozenset | set = frozenset()) -> tuple[list[float], list[float]]:
    """``(returns, yield changes)`` over consecutive ``dates`` (sorted, common to both): the pairs R6's beta and
    its t-stat (``pipeline.yield_beta_tstat``) are both formed from. A pair ending on a date in ``exclude`` or with
    a missing (or zero start) value is left out; the yield change is in decimal (percent / 100)."""
    r, dy = [], []
    for a, b in zip(dates, dates[1:]):
        if b in exclude:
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
    flags: list[str] = []
    raw_metrics: dict = {}
    live = False

    if rate_sensitivity is not None:
        live = True
        raw_metrics["rate_sensitivity"] = round(float(rate_sensitivity), 3)
        mag = abs(rate_sensitivity)
        # Badge (reason) above RATE_VETO; NO_TRADE only when a rate event
        # (FOMC/CPI) overlaps the earnings window ±1 trading day. A bare high
        # duration is a sector trait, not an earnings veto (design doc). The
        # two cuts are the measured p75 / p90 of the beta (#635, config).
        if mag > RATE_VETO:
            reasons.append(f"extreme rate sensitivity ({rate_sensitivity:.1f}x)")
            raw_metrics["rate_badge"] = True
            # No t statistic = no evidence the beta is real: badge only, never a veto (owner, 10 Nov 2026, #635).
            noisy = beta_tstat is None or abs(beta_tstat) < 2.0
            raw_metrics["noisy_beta"] = noisy
            raw_metrics["beta_tstat"] = round(float(beta_tstat), 2) if beta_tstat is not None else None
            if rate_event_overlap and not noisy:
                score_val -= 15
                flags.append("extreme rate sensitivity")
                reasons.append("rate event (FOMC/CPI) overlaps earnings — macro veto")
        elif mag > RATE_HIGH:
            score_val -= 15
            reasons.append(f"high rate sensitivity ({rate_sensitivity:.1f}x)")
        if rate_event_overlap and mag <= RATE_HIGH:
            reasons.append("rate event overlap but duration not extreme — no veto")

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
        flags=flags,
        raw_metrics=raw_metrics,
    )
