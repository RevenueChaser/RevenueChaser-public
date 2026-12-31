# R6 — Macro (warning only)

**Weight:** 0% of composite direction score (never votes bull/bear)
**Sources:** FRED `DGS10` daily + ticker OHLC already fetched for the card
**File:** `module_earnings_radar/rules/rule6_macro.py`

## What It Does

Warns on the card when the share **moved with the 10-year yield** in the last 60
sessions, and says so when an FOMC or CPI day falls beside its report. It never blocks the trade. The
numeric score is audit-only (same pattern as R4's vol-edge).

Until 23 Dec 2026 an extreme beta beside a rate event set `final_action =
NO_TRADE`. avo dropped the block and kept the warning (#2291): since 2020 the
10-year yield moved 7.0 bp on FOMC and CPI days against 5.8 bp on other days, so
the day adds little to a report's move, and a larger move asks for a smaller
position, not for none.

## Live input — 10Y yield beta

Once per earnings `run()`, FRED `DGS10` is fetched daily (not weekly). Each
ticker's already-fetched ~60d OHLC is paired on calendar date. OLS beta of
stock simple returns vs Δ yield, with FRED percent converted to **decimal**,
so β ≈ equity duration (−10 ≈ 10% price drop per 1pp yield rise).

| |β| | Effect |
|:---:|--------|
| > 26 | warning (reason) in words, without the figure; it **names the rate event** (FOMC/CPI) when one overlaps the print ±1 trading day and the beta is not noisy (`\|t\| ≥ 2`) (`R6_RATE_VETO`) |
| else | measured, nothing is said and nothing is taken off |

The two sentences (avo, 31 Dec 2026; the word "extreme" and the figure left the card, the figure stays in the daily record):

- `|t| ≥ 2`: "moved strongly with the 10-year yield in the last 60 sessions; in the past most of this faded in the next 60".
  In stored bars from 2012 to 2026 names with this warning went on to move the same way, by far less than the figure claimed.
- `|t| < 2` or no t: "moved with the 10-year yield in the last 60 sessions, but the link is weak".

**Report days leave the beta.** The return of a past report's reaction session is not a move with the yield, so it is dropped
(`pipeline._gap_sessions`): the company's reported quarters and this card's own report once it is out, each on the session its
8-K settles (`shown.reaction_session`). A report without an 8-K that decides it, most often a foreign company's, stays in.
Until 31 Dec 2026 the code read a history that was always empty and dropped nothing.

The cut is calibrated to the scale of this beta, not chosen (#635, 20 Nov 2026). The only stored run on
disk (`earnings_radar_latest.html`, 10 Nov 2026, 35 cards, 33 with a printed beta) measures
min 2.5 · p25 6.4 · **median 14.1** · p75 22.0 · p90 26.7 · max 47.4. The previous pair, 2.0 / 4.0, came from
another scale and marked **100%** and **82%** of that day's names, which separated nothing and is how one day
went from 0 to 8 `NO_TRADE` when R6 still blocked. `R6_RATE_VETO` is now that p90
(the top decile, ~3 names of 33). A second cut at the p75 (22) gave a reason and took 15 points; it was never tested and is gone
(avo, 31 Dec 2026).

One run is the whole distribution, because the per-card history went with #860, so this is a calibration to
re-take once several runs' cards are stored again (#1250).

A named rate event also subtracts 15 from R6's score, but **R6's weight in the composite is 0**, so that −15
reaches no card.

The rate event is named only for a real beta: `|t| < 2` on the beta, or no t statistic at all, is "noisy" and
the warning stands without it (`noisy_beta`, `beta_tstat` on the card; owner, 10 Nov 2026, #635).

Needs ≥ 20 paired returns and nonzero yield variance. Otherwise R6 is
`unavailable` (`score=None`, never a 0 fill).

No FRED key / failed fetch → empty series → R6 unavailable; the earnings run
continues. There is no yfinance `^TNX` fallback (`^TNX` is yield×10).

A duration above 4 is common (software, REITs, utilities) — 82% of the one
measured run — which is why the warning sits at the measured top decile
instead.

## Not wired

FX tailwind / FX exposure, regulatory / geopolitical text, consensus crowding.
Their optional kwargs had no caller and were removed (#2248 xs3-26-I2); a later
pass adds the input it wires. Pipeline passes `rate_sensitivity` (the 10Y beta),
`rate_event_overlap` and `beta_tstat`.

## Coverage

1.0 when the yield-beta slot is present, else 0. Not divided by empty FX/reg slots.
