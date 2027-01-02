from datetime import datetime
from typing import Optional

from revenuechaser.core.config import COVERAGE_WEIGHT_TOTAL, RULE_WEIGHTS, DIRECTION_RANGE, VOLATILITY_EDGE_RANGE
from revenuechaser.module_earnings_radar.models import RuleResult

# ── The cuts the board turns a score into a call with (#580) ──
# They were literals inside the three functions below until the forecast-ledger freeze landed: the ledger stamps
# every frozen card with "<SELECTION_VERSION>+<hash of RULE_WEIGHTS, the ranges, the gates and these cuts>", so a cut
# that moves which call a card carries has to be part of that hash. The values are the ones the functions used.
# ``classify_bias``: |direction| at or above this is a lean, below it NEUTRAL.
BIAS_LEAN = 12
# ``classify_conviction``: (|direction|, confidence, aligned rule votes) for HIGH and for MEDIUM.
CONVICTION_HIGH = (25, 65, 3)
CONVICTION_MEDIUM = (12, 45, 2)
# ``select_action``: below WATCH_DIRECTION there is no direction to trade; below WATCH_CONFIDENCE the coverage is too
# thin; at or above OPTIONS_DIRECTION with a volatility edge at or above OPTIONS_VOL_EDGE the vehicle is options; at
# or above SHARES_DIRECTION it is shares; in between it is a directional watch.
WATCH_DIRECTION = 12
WATCH_CONFIDENCE = 50
OPTIONS_DIRECTION, OPTIONS_VOL_EDGE = 25, 50
SHARES_DIRECTION = 18

# ── Forecast ledger (#580) ──
# Bump by hand when the scoring logic changes in a way the hashed config does not show. The ledger stamps every
# frozen card with "<SELECTION_VERSION>+<hash of RULE_WEIGHTS, the two ranges, the gates and SCORING_CUTS>" (the
# other boards' freezes; the Earnings Radar stopped freezing in RC-ER0).
# 1: the first frozen Earnings Radar board (#580).
# 2: R8 no longer scores the transcript text; it votes on retail call share alone and the text is shadow (#1868).
# 3: R2 (EPS surprise history) weight 0: recorded, no vote (#1980).
# 4: no UW input (#1860, PR 2021); liquidity from the nightly chain, Alpaca then ThetaData (#2148); edge and straddle
#    medians are true medians (#2128).
# 5: R6 warns and no longer blocks a card with NO_TRADE (#2291).
# 6: R3 (financials) and R7 (accounting) weight 0, no vote; coverage stays over 0.45 (avo, 23 Dec 2026).
# 8: the expected move is 0.85 of the call plus put, UW's scale, on which the cuts were set (7 was never on main).
# 9: R2 reads earnings_reported only, found through the CIK, so every share class has its company's series (#2276).
# 10: R3 and R7 score the SEC statements again, recorded and shown, still no vote (#2350).
# 11: R1 reads no estimate of another quarter than the card's (#3183); recorded and shown, no vote.
# 12: R1 reads Alpha Vantage's estimates, and Yahoo's only for a company it has none for (#3271); shown, no vote.
# 13: avo's round of 31 Dec 2026. R8 (sentiment) weight 0: no rule votes, so direction and coverage are 0 (#1250). R6 has
#     one cut (26), leaves the reaction days of past reports out of its beta and says its warning in other words. R3's
#     inventory minus compares with the year's revenue. R4 and ``select_action`` are as before; the page no longer shows them.
#     R1 asks the store about a quarter no calendar names, and reads two labels of one quarter as one (#3314); shown, no vote.
# 14: the pre-score, which orders the cards and picks those within the cap, leaves an unknown open interest out instead of
#     counting it as 0, and takes the run's median known move for the unknown move of a report that is out (#3405).
#     R1 says "quarter not confirmed" in its first reason, the one the card prints, and no longer as a third (#3314).
# 15: R4 reads no stored volatility older than five sessions (#3527); recorded, no vote.
SELECTION_VERSION = "15"

# The cuts a board's freeze hashes for the ledger's model version: every cut above, by name.
SCORING_CUTS = {
    "BIAS_LEAN": BIAS_LEAN, "CONVICTION_HIGH": list(CONVICTION_HIGH), "CONVICTION_MEDIUM": list(CONVICTION_MEDIUM),
    "WATCH_DIRECTION": WATCH_DIRECTION, "WATCH_CONFIDENCE": WATCH_CONFIDENCE,
    "OPTIONS_DIRECTION": OPTIONS_DIRECTION, "OPTIONS_VOL_EDGE": OPTIONS_VOL_EDGE,
    "SHARES_DIRECTION": SHARES_DIRECTION, "COVERAGE_WEIGHT_TOTAL": COVERAGE_WEIGHT_TOTAL,
}


def compute_direction_score(rule_results: dict[str, RuleResult]) -> float:
    raw = 0.0
    total_weight = 0.0
    for rule_name, result in rule_results.items():
        weight = RULE_WEIGHTS.get(rule_name, 0)
        if weight > 0 and result.available and result.score is not None:
            raw += weight * result.score
            total_weight += weight
    if total_weight == 0:
        return 0.0
    raw = raw / max(total_weight, 0.01)
    return max(DIRECTION_RANGE[0], min(DIRECTION_RANGE[1], round(raw, 1)))


def compute_confidence_score(rule_results: dict[str, RuleResult]) -> float:
    weighted_available = sum(
        RULE_WEIGHTS.get(r, 0) * v.coverage
        for r, v in rule_results.items()
        if v.available and RULE_WEIGHTS.get(r, 0) > 0
    )
    # Disagreement penalty is R3 (financial) × R7 (accounting) ONLY, and only while both vote: a rule at weight 0
    # does not touch a card's numbers. R2 vs R3 sign tension is a headline, not a confidence multiplier (design doc).
    r3 = rule_results.get("rule3_financial")
    r7 = rule_results.get("rule7_accounting")
    disagreement = 0.0
    both_vote = RULE_WEIGHTS.get("rule3_financial", 0) > 0 and RULE_WEIGHTS.get("rule7_accounting", 0) > 0
    if both_vote and r3 is not None and r7 is not None and r3.available and r7.available \
            and r3.score is not None and r7.score is not None \
            and r3.score != 0 and r7.score != 0 \
            and (r3.score > 0) != (r7.score > 0):
        disagreement = 0.2
    raw = 100 * (weighted_available / COVERAGE_WEIGHT_TOTAL) * (1 - disagreement)
    return max(0.0, min(100.0, round(raw, 1)))


def compute_composite_scores(
    r1: RuleResult = None,
    r2: RuleResult = None,
    r3: RuleResult = None,
    r4: RuleResult = None,
    r5: RuleResult = None,
    r6: RuleResult = None,
    r7: RuleResult = None,
    r8: RuleResult = None,
) -> dict:
    rule_results = {
        "rule1_drivers": r1 or RuleResult(score=None, available=False, coverage=0),
        "rule2_guidance": r2 or RuleResult(score=None, available=False, coverage=0),
        "rule3_financial": r3 or RuleResult(score=None, available=False, coverage=0),
        "rule5_positioning": r5 or RuleResult(score=None, available=False, coverage=0),
        "rule7_accounting": r7 or RuleResult(score=None, available=False, coverage=0),
        "rule8_sentiment": r8 or RuleResult(score=None, available=False, coverage=0),
    }

    direction_score = compute_direction_score(rule_results)
    volatility_edge_score = max(
        VOLATILITY_EDGE_RANGE[0],
        min(VOLATILITY_EDGE_RANGE[1], round(r4.display_score() if r4 else 0, 1)),
    )
    confidence_score = compute_confidence_score(rule_results)

    return {
        "direction_score": direction_score,
        "volatility_edge_score": volatility_edge_score,
        "confidence_score": confidence_score,
        "rule_results": rule_results,
    }


def classify_bias(direction_score: float) -> str:
    if direction_score >= BIAS_LEAN:
        return "BULLISH_LEAN"
    if direction_score <= -BIAS_LEAN:
        return "BEARISH_LEAN"
    return "NEUTRAL"


def classify_conviction(direction_score: float, confidence_score: float, rule_results: dict) -> str:
    # Direction votes come only from rules with a positive weight (R5 is a tag).
    scores = [v.score for r, v in rule_results.items()
              if RULE_WEIGHTS.get(r, 0) > 0 and v.available and v.score is not None]
    nonzero = [s for s in scores if s != 0]
    aligned = sum((s > 0) == (direction_score > 0) for s in nonzero)

    hi_dir, hi_conf, hi_aligned = CONVICTION_HIGH
    if abs(direction_score) >= hi_dir and confidence_score >= hi_conf and aligned >= hi_aligned:
        return "HIGH"
    md_dir, md_conf, md_aligned = CONVICTION_MEDIUM
    if abs(direction_score) >= md_dir and confidence_score >= md_conf and aligned >= md_aligned:
        return "MEDIUM"
    return "LOW"


def select_action(
    direction_score: float,
    volatility_edge_score: float,
    confidence_score: float = 0,
) -> str:
    """Vehicle + R4 gate, signed by direction. For the daily record; the page shows a trade without the vehicle
    (``report.shown_action``).

    - |dir| < 12                   -> WATCH
    - conf < 50                    -> WATCH_LOW_COVERAGE
    - |dir| >= 25 and vol-edge>=50 -> OPTIONS_BULL / OPTIONS_BEAR  (use options)
    - |dir| >= 18                  -> SHARES_BULL / SHARES_BEAR     (R4 said no)
    - else                         -> DIRECTIONAL_WATCH
    """
    if abs(direction_score) < WATCH_DIRECTION:
        return "WATCH"
    if confidence_score < WATCH_CONFIDENCE:
        return "WATCH_LOW_COVERAGE"
    bullish = direction_score > 0
    if abs(direction_score) >= OPTIONS_DIRECTION and volatility_edge_score >= OPTIONS_VOL_EDGE:
        return "OPTIONS_BULL" if bullish else "OPTIONS_BEAR"
    if abs(direction_score) >= SHARES_DIRECTION:
        return "SHARES_BULL" if bullish else "SHARES_BEAR"
    return "DIRECTIONAL_WATCH"


def recommend_options_structure(direction_score: float, spot, gex: dict,
                                gex_profile: dict = None) -> str:
    """Recommend a specific options structure from GEX regime + direction.

    Short gamma (spot < gamma_flip) => dealers amplify moves => buy options.
    Long gamma (spot > gamma_flip) => dealers dampen moves => sell/defined-risk.

    When a strike-level ``gex_profile`` is supplied, the recommendation is
    priced as a debit (defined risk) with the gamma magnet / put wall as the
    stated target band — never fabricated strikes.
    """
    try:
        flip = float(gex.get("gamma_flip") or 0)
    except (ValueError, TypeError):
        flip = 0.0
    try:
        spot_f = float(spot)
    except (ValueError, TypeError):
        spot_f = 0.0

    if not spot_f:
        return ""

    profile = gex_profile or {}
    short_gamma = None
    if profile.get("regime") in ("short", "long"):
        short_gamma = profile["regime"] == "short"
    else:
        if not flip and profile.get("flip") is not None:
            flip = float(profile["flip"])
        if flip:
            short_gamma = spot_f < flip

    if short_gamma is None:
        return ""

    bullish = direction_score >= BIAS_LEAN
    bearish = direction_score <= -BIAS_LEAN

    if short_gamma:
        if bullish:
            structure = "LONG CALL / CALL DEBIT SPREAD"
        elif bearish:
            structure = "LONG PUT / PUT DEBIT SPREAD"
        else:
            structure = "LONG STRADDLE / STRANGLE"
    elif bullish:
        structure = "BULL PUT SPREAD"
    elif bearish:
        structure = "BEAR CALL SPREAD"
    else:
        structure = "IRON CONDOR / SELL STRADDLE"

    # Target band from the live profile (magnets / walls are real levels).
    targets = []
    magnet = (profile.get("magnet") or {})
    if magnet.get("strike") is not None:
        targets.append(f"magnet ${magnet['strike']:.2f}")
    vanna = profile.get("vanna") or {}
    if bearish and vanna.get("put_peak"):
        targets.append(f"put wall/lobe ${vanna['put_peak']['strike']:.2f}")
    if not targets:
        return structure
    return f"{structure} · target {', '.join(targets)}"
