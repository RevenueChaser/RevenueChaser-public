"""Rule 8: Sentiment -- retail call share; the transcript tone is measured in shadow only (#1868).

**Scores (weight 0, no vote):** share of call premium from size&lt;10 prints (``retail_call / (retail_call + inst_call)``), the same size
split as R5's ``aggregate_flow``. ``> 65%`` is retail call **momentum** (+20; the polarity is the tunable
``R8_SIGN``, default +1). The score is **not** scaled by coverage. No call premium -> unavailable (``score=None``,
never 0). Since UW ended on 6 Dec 2026 this input is mostly absent, so R8 is mostly unavailable and drops out of the
direction mean (``composite.compute_direction_score``).

**Shadow:** the last reported earnings call's tone (``text_metrics``), on management turns only
(``transcript_split.management_halves``), with the real Loughran-McDonald lists (``lm_dictionary``). The pipeline
stores these figures with the card (``raw_metrics["text_shadow"]``) and does **not** pass the text into ``score``:
avo chose on 7 Dec 2026 to build the original R8 and test it before it votes again (#1868, #1873, #1874).

``score`` still accepts the two halves, for the backtest replay; its text thresholds are the unmeasured ones of #1323
and stay out of the live call until that test passes.
"""
import re
from typing import Optional

from revenuechaser.core.config import SCORE_RANGE, R8_RETAIL_FADE, R8_SIGN
from revenuechaser.module_earnings_radar.models import RuleResult
from . import lm_dictionary

RETAIL_FADE = R8_RETAIL_FADE


def score(
    prepared_remarks: Optional[str] = None,
    qa_section: Optional[str] = None,
    prev_uncertainty_prepared: Optional[float] = None,
    prev_uncertainty_qa: Optional[float] = None,
    retail_call_share: Optional[float] = None,
    small_lot_call_share: Optional[float] = None,
) -> RuleResult:
    score_val = 0.0
    reasons: list[str] = []
    raw_metrics: dict = {}
    live = False

    lists = lm_dictionary.lists() if prepared_remarks is not None else None
    if lists is None:                       # no Master Dictionary on this box: the text half is not measured
        prepared_remarks = qa_section = None
    if prepared_remarks is not None and qa_section is not None:
        live = True
        score_val, reasons, raw_metrics = _score_transcripts(
            prepared_remarks, qa_section,
            prev_uncertainty_prepared, prev_uncertainty_qa,
        )
    elif prepared_remarks is not None:
        live = True
        prep_words = _tokenize(prepared_remarks)
        prep_len = max(len(prep_words), 1)
        prepared_uncertainty = sum(1 for w in prep_words if w in lists["uncertainty"]) / prep_len
        raw_metrics["prepared_uncertainty"] = round(prepared_uncertainty, 4)
        if prepared_uncertainty > 0.03:
            score_val -= 15
            reasons.append(f"high uncertainty in prepared remarks ({prepared_uncertainty:.4f})")

    if retail_call_share is not None:
        live = True
        raw_metrics["retail_call_share"] = retail_call_share
        if retail_call_share > RETAIL_FADE:
            score_val += R8_SIGN * 20
            reasons.append(f"extreme retail call buying ({retail_call_share:.0%})")

    if small_lot_call_share is not None:
        live = True
        raw_metrics["small_lot_call_share"] = small_lot_call_share
        if small_lot_call_share > RETAIL_FADE:
            score_val -= 15
            reasons.append("small-lot call euphoria")

    if not live:
        return RuleResult(
            score=None, available=False, coverage=0,
            reasons=["no sentiment data available"],
        )

    score_val = max(SCORE_RANGE[0], min(SCORE_RANGE[1], score_val))
    return RuleResult(
        score=round(score_val, 1),
        available=True,
        coverage=1.0,
        reasons=reasons or ["retail share not extreme" if retail_call_share is not None
                            else "no extreme reading in " + ", ".join(sorted(raw_metrics))],   # ER-R8-F7
        raw_metrics=raw_metrics,
    )


def text_metrics(prepared_remarks: Optional[str], qa_section: Optional[str]) -> Optional[dict]:
    """The Loughran-McDonald rates of each half, or None when there is no text or no Master Dictionary on the box.

    A half that is None has no keys of its own; ``tone_delta`` needs both halves.
    """
    lists = lm_dictionary.lists()
    if lists is None or (prepared_remarks is None and qa_section is None):
        return None
    out: dict = {}
    for half, text in (("prepared", prepared_remarks), ("qa", qa_section)):
        if text is None:
            continue
        words = _tokenize(text)
        n = max(len(words), 1)
        out[f"{half}_words"] = len(words)
        for cat, vocab in lists.items():
            out[f"{half}_{cat}"] = round(sum(1 for w in words if w in vocab) / n, 4)
    if prepared_remarks is not None and qa_section is not None:
        out["tone_delta"] = round(out["qa_uncertainty"] - out["prepared_uncertainty"], 4)
    return out


def _score_transcripts(prepared_remarks, qa_section,
                       prev_uncertainty_prepared, prev_uncertainty_qa):
    score_val = 0.0
    reasons: list[str] = []
    m = text_metrics(prepared_remarks, qa_section)
    prepared_uncertainty, qa_uncertainty = m["prepared_uncertainty"], m["qa_uncertainty"]
    prepared_negativity, qa_negativity = m["prepared_negative"], m["qa_negative"]
    prepared_positivity = m["prepared_positive"]
    prepared_litigious, qa_litigious = m["prepared_litigious"], m["qa_litigious"]
    prepared_constraining = m["prepared_constraining"]

    raw_metrics = {
        "prepared_uncertainty": prepared_uncertainty,
        "qa_uncertainty": qa_uncertainty,
        "prepared_negativity": prepared_negativity,
        "qa_negativity": qa_negativity,
        "prepared_positivity": prepared_positivity,
        "prepared_litigious": prepared_litigious,
        "qa_litigious": qa_litigious,
        "prepared_constraining": prepared_constraining,
    }
    tone_delta = qa_uncertainty - prepared_uncertainty
    raw_metrics["tone_delta"] = round(tone_delta, 4)

    if tone_delta > 0.01:
        score_val -= 15
        reasons.append(f"management more uncertain in Q&A (delta={tone_delta:.4f})")
    elif tone_delta < -0.005:
        score_val += 10
        reasons.append("management more confident in Q&A")
    if qa_negativity > prepared_negativity * 1.5:
        score_val -= 10
        reasons.append("negative language increased in Q&A")
    if prepared_positivity > 0.02:
        score_val += 10
        reasons.append("positive language in prepared remarks")
    if prepared_litigious > 0.01 or qa_litigious > 0.01:
        score_val -= 10
        reasons.append("elevated legal/regulatory language")
    if prepared_constraining > 0.02:
        score_val -= 5
        reasons.append("highly constraining/restrictive language")
    if prev_uncertainty_prepared is not None and prev_uncertainty_qa is not None:
        prev_tone_delta = prev_uncertainty_qa - prev_uncertainty_prepared
        delta_change = tone_delta - prev_tone_delta
        raw_metrics["tone_delta_qoq"] = round(delta_change, 4)
        if delta_change > 0.01:
            score_val -= 10
            reasons.append("tone worsening QoQ")
        elif delta_change < -0.01:
            score_val += 10
            reasons.append("tone improving QoQ")
    return score_val, reasons, raw_metrics


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())
