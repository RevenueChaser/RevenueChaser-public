# R2 — EPS Beat Track Record vs the Street

**Weight:** 0% of the composite direction score (`core/config.py` `RULE_WEIGHTS`): scored and recorded, no vote until the forward record (#1964) shows an edge (#1980)
**Source:** the served `earnings_reported`, found through the company's CIK so every share class reads the same quarters; no rows means "no data" (no provider call in a run)
**File:** `module_earnings_radar/rules/rule2_guidance.py`

## What It Measures

Despite the legacy name "Guidance", R2 scores **consensus-EPS surprises** — how a
company's reported EPS has done against the street estimate over its recent
reports. A serial beater signals conservative guidance and disciplined
execution; a serial misser is a negative-surprise risk. It does **not** read
management guidance language, and it deliberately does **not** use price
reaction (`post_earnings_move_*`), which belongs to volatility/edge scoring.

## Data Input

Each earnings row (the served `earnings_reported`, once from UW's `/api/earnings/{ticker}`) carries per event:
- `actual_eps` — reported EPS
- `street_mean_est` — consensus estimate before the report
- `report_date` — when earnings were released (used to order the history)
- price/straddle fields (`post_earnings_move_*`, `expected_move_perc`, …) — **not used here**

No revenue estimates exist on this endpoint.

## Scoring Logic

### Preparation (robust + recency-aware)

1. **Usable rows** = events with a valid `actual_eps` and non-zero estimate.
2. When any row has a date, the undated rows are dropped and the rest sorted by date; a
   series with no dates keeps its given oldest-first order (`rule2_guidance.py`).
3. Only the **last 8 completed prints** (`MAX_WINDOW`) steer the score, so a
   great 2019 no longer carries a 2026 setup.
4. Each surprise `(actual − estimate) / max(|estimate|, R2_EST_FLOOR)` is **winsorized to ±50%**
   (`SURPRISE_CLIP`), so one special item or an estimate near zero cannot
   dominate the mean.

### Core Metrics (over the window)

```
avg_bias  = recency-weighted mean(winsorized surprise)   # capped at ±50% per event
beat_rate = fraction of prints whose surprise (actual − estimate) / max(|estimate|, R2_EST_FLOOR) > R2_BEAT_MIN
```

The worked example further down predates the recency weights and the sign gate; `rule2_guidance.py` is the reference.

**Sign gate** (`rule2_guidance.py`): a sign needs the recency-weighted mean, the median surprise and the beat
rate to agree (bull: mean > 0, median > 0, beat rate ≥ `R2_BEAT_RATE_MIN` 5/8; bear: the mirror). When they do
not, R2 scores 0 ("mixed guidance quality") and the components below are not added.

### Score Components

| Condition | Score | Reason |
|-----------|:-----:|--------|
| `avg_bias > 5%` | **+30** | Strong beat history |
| `avg_bias > 2%` | **+15** | — |
| `avg_bias < -5%` | **−30** | Consistent miss |
| `beat_rate ≥ 75%` | **+15** | High beat frequency |
| `beat_rate < 40%` | **−15** | Low beat frequency |
| Recent-4Q avg bias ≥ earlier +2pp (`TREND_DELTA`) | **+10** | Beat trend improving |
| Recent-4Q avg bias ≤ earlier −2pp | **−15** | Beat trend declining |

**Trend term:** needs ≥2 usable quarters in the recent half (last 4) **and** ≥2
in the earlier half of the 8-print window. When either side is missing the term
is skipped — no data never means a penalty.

### Coverage (feeds composite confidence)

| Usable quarters in window | Coverage |
|---------------------------|:--------:|
| 3–4 | 0.40 |
| 5–7 | 0.60 |
| 8+ | 0.80 |

### Availability

Below **3 usable quarters** the rule is `unavailable` (score `None`, coverage 0)
— it never contributes a zero fill, so a young ticker is not pulled toward
neutral by silence.

## Example

Eight completed prints, estimate held at 1.00; oldest four beat by 3%,
newest four beat by 8%:

| Metric | Value |
|--------|-------|
| `avg_bias` | 5.5% → **+30** |
| `beat_rate` | 100% → **+15** |
| Trend (recent 8% vs earlier 3%) | ≥ 2pp → **+10** |
| **Score** | **55** (coverage 0.80) |

Contrast: if that +8% recency flipped to −1% while the earlier half stayed
+10%, the trend term adds −15 — a serial beater whose beats are fading scores
worse than its all-time average would suggest.

## Interpretation

| Score | Signal |
|:-----:|--------|
| > 0 | Recent history tends to beat the street |
| ≈ 0 | Mixed, fading, or offsetting record |
| < 0 | Recent history tends to miss — negative-surprise risk |

Winsorization keeps magnitude sane (a single ±400% event does not rewrite the
mean), and the window + trend term make the rule *current* rather than a
lifetime average.
