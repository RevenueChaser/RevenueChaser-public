# R8 — Sentiment

**Weight:** 10%, the only rule that votes since 23 Dec 2026 (R3 and R7 went to 0), so it is the whole direction score when it has data
**Source:** the retail call share from the option tape (size &lt; 10 = retail), which has no store since UW ended (6 Dec 2026, #1860), so R8 is mostly unavailable live and leaves the direction mean. The transcript tone is shadow only.
**File:** `module_earnings_radar/rules/rule8_sentiment.py`

## What It Measures (live)

Retail call share as a **momentum** signal. Same size split as R5:

```
retail_share = retail_call_premium / (retail_call_premium + inst_call_premium)
```

| Share | Score |
|-------|:-----:|
| no call premium | unavailable (`None`) |
| ≤ 65% | **0** (available) |
| &gt; 65% | **+20** (not scaled) |

Coverage is 1.0 when a share is present, else 0.

The polarity is the tunable `R8_SIGN` (`+1` momentum, default; `-1` fade/PEAD).
The calibration report (removed with Earnings Radar v2) used to run a
fade-vs-momentum sign sweep; a polarity change is a recorded, human-in-the-loop
tuning step.

## The text half: shadow only (#1214, #1868)

The pipeline reads the **last reported earnings call** and stores its Loughran-McDonald rates with the card
(`raw_metrics["text_shadow"]`), but the text does **not** vote. Measured 7 Dec 2026 over 56 stored calls (#1868): the
word lists the rule counted until then were not the Master Dictionary (truncated a-c / a-d / a-l, "continue" and
"customer" as positive, "just" and "demand" as litigious), so litigious fired on 54 of 54 calls and positivity on
52 of 54. avo chose on 7 Dec 2026 to build the original rule and test it before it votes again (#1873 H0, #1874 panel).

- **Word lists:** the authors' Master Dictionary CSV on the box (`RC_LM_DICTIONARY`, default
  `<RC_MARKET_RAW_DIR>/reference/loughran_mcdonald/master_dictionary.csv`, with `SOURCE.txt` naming the edition; `rules/lm_dictionary.py`). Not in this
  repository: the authors ask for a licence for commercial use. No file, no text figures.
- **Halves:** management's words only (`rules/transcript_split.management_halves`). The boundary is the first analyst
  turn, the hand-over to the questions after management spoke, or the first question the company reads out for a
  shareholder, whichever comes first (version 2, #2298); the operator, the company's host and the
  analysts are left out, and safe-harbor sentences dropped. Version 1, measured on the 56: 54 split at the analyst, 1 at the
  hand-over (moderator-read questions), 1 with no Q&A; 53 have both halves.
- **Source:** `alphavantage/earnings_transcripts` -> `earnings_transcript` (need `earnings.transcript`), read by
  `store_reads.transcript_halves`. The quarter label is the provider's fiscal quarter; for fiscal years ending
  Jan-May the fetch asked one year early until #1870.
- **Quarter on quarter** needs the previous call too (#1872); today every name has one.
- The provider's own per-turn `sentiment` is stored and not read.

## Not wired

- **Small-lot share** — would re-count the same size&lt;10 prints already in retail.

Size &lt; 10 is a heuristic, not identity. Shared with R5 on purpose.
