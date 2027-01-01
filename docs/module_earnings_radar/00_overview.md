# RevenueChaser — Rule System Documentation

> **INTENDED DESIGN — not a description of what runs today.**
>
> This folder records the **intended** rule design: original weights, action
> ladder, NRC cutoffs and extra rule terms (e.g. R2 beat-trend, R3 RPO,
> R8 transcripts). It can diverge from the live scorers.
>
> **What actually runs:** `module_earnings_radar/rules/*.py` + `core/config.py`
> (`RULE_WEIGHTS`). **Code wins** for current behaviour; treat this folder as
> backlog/aspiration. R1 is reserved at 0% in code (see README); building it is
> board issue "improve RevenueChaser" (#15).
>
> **What actually ran, measured:** [`2026-11-21_rules-measured.md`](2026-11-21_rules-measured.md)
> — one board file, 35 cards, per-rule availability and the reason lines that fired (read-only, 21 Nov 2026).

## Architecture

RevenueChaser scores every earnings event across **8 independent rules**, then combines them into a weighted composite direction score and confidence level. Rules that can't access data (unavailable endpoints, missing fundamentals) are excluded from the composite — only available rules contribute to the direction score. The confidence score divides by a fixed 0.45 (the weights of R3, R7 and R8 while all three voted), so a missing rule lowers it.

```
Calendar → Ticker → Per-Rule Scoring → Composite → Direction + Confidence + Action
```

## Active Rules

| Rule | Weight | Role | Status |
|------|:------:|------|--------|
| R2 EPS surprise history | 0% | EPS surprise history; scored and recorded, no vote until the forward record (#1964) shows an edge (#1980) | Logged |
| R3 Financial Quality | 0% | Sector-adaptive fundamental quality; scored and shown, no vote since 23 Dec 2026 until a forward test shows an edge | No vote |
| R5 Positioning | 0% | A tag (flow lean, squeeze fuel), never a direction vote; its read shows in the drawer | Tag |
| R7 Accounting | 0% | Sloan accruals; scored and shown, no vote since 23 Dec 2026 until a forward test shows an edge | No vote |
| R8 Sentiment | 0% | Retail call share (momentum; `R8_SIGN` tunable); scored and shown, no vote until a test shows an edge | No vote |

## Inactive / Special

| Rule | Role | Why |
|------|------|-----|
| R1 Drivers | Revenue growth drivers | Requires 3rd-party supplier data |
| R4 Volatility | Direction-free option figures | Separate volatility_edge_score, in the daily record only; the page shows the figures without it |
| R6 Macro | Warning-only layer | Warns on the card, never blocks or creates a trade |
| R0 NRC | Pre-filter | Categorizes into Tier A/B/C/Ignore |

## Composite Formula

```
direction_score = Σ(weight_i × score_i) / Σ(weight_i)    [available rules only]
confidence_score = 100 × Σ(weight_i × coverage_i) / 0.45 × (1 − disagreement_penalty)
                   [numerator: available rules only; denominator: fixed, `COVERAGE_WEIGHT_TOTAL`]
```

- **Today no rule votes**: direction and confidence are 0 on every card, and the action is WATCH, until a rule passes its test
- **disagreement penalty**: 0.20 when R3 and R7 land on opposite signs while both have a weight above 0 (no other pair counts); off since 23 Dec 2026
- **Capped**: direction ∈ [-100, 100], confidence ∈ [0, 100]

## Action Ladder

| Condition | Action |
|-----------|--------|
| \|direction\| < 20 | WATCH_ONLY |
| direction ≥ 45 AND vol_edge ≥ 60 | BULLISH_OPTIONS_SETUP |
| direction ≤ -45 AND vol_edge ≥ 60 | BEARISH_OPTIONS_SETUP |
| direction ≥ 45 | BULLISH_SHARES_OR_DEFINED_RISK |
| direction ≤ -45 | BEARISH_OR_HEDGE |
| Otherwise | WATCH_ONLY |

## NRC Tiers

| Tier | Score | Meaning |
|------|:-----:|---------|
| Tier A | ≥ 70 | Revenue Catalyst — strongest revenue signal |
| Tier B | 55–69 | Watchlist — solid indicators, track closely |
| Tier C | 40–54 | Emerging — mixed signals, monitor |
| Ignore | < 40 | No clear revenue catalyst |

## Data Sources

| Data | Endpoint | Used By |
|------|----------|---------|
| Earnings calendar | `/api/earnings/{premarket,afterhours}` | Event timing, estimates, sector |
| Earnings history | `/api/earnings/{ticker}` | R2 (beat history), price reactions |
| Stock OHLC | `/api/stock/{ticker}/ohlc/1d` | Price action, returns, Since ER |
| Financials | SEC statements in `fundamentals.duckdb` (`store_reads.rule_financials`) | R3, R7 |
| Options flow | `/api/stock/{ticker}/flow-recent` | R5 (flow asymmetry), R8 (retail share) |
| Short interest | `/api/short_screener` | R5 (in-sector squeeze Z) |
| Dark pool | `/api/darkpool/ticker` | reserved (unused by R5 today) |
| Screener | `/api/screener/stocks` | Liquidity filters, OI, volume |
| Rotation | ETF OHLC weekly vs SPY | Rotation quadrant per ticker |

### Shown, and read by no rule (#2819)

Since Unusual Whales ended (#1860) these card fields come from the store, through `module_earnings_radar/shown.py`. They are
kept apart from the rules' inputs: R4 still has no price and no past moves. R6 reads one thing of them: the reaction
days of past reports, only to leave them out of its beta (31 Dec 2026).

| Field | From | Empty when |
|---|---|---|
| Price | the last stored daily close, with its day when it is older than the latest session | no stored bar |
| Past quarters, EPS | `earnings_reported`, the series R2 reads | the company has no row there |
| Break in the EPS numbers | the row's report day and source (`shown.eps_basis`, #2777). Alpha Vantage's reported EPS and estimate change once, for reports from 22 June 2026 on. A line stands in the Beat/miss cells where the basis changes, the older cells say "other EPS basis", the run counts only cells on the newest basis, and a line under the drawer's EPS chart says how many quarters are on another one. No colour or number changes | all shown quarters are on one basis: spring 2028 for a quarterly reporter |
| Past move, two-day | the first close after the report day over the last close before it: the time of day of a past report is not stored, and the present one was wrong for 7.3 % of 1,491 past reports (24 Dec 2026) | one of the two sessions has no bar |
| Return since print | the last stored close over the first close after the report day. Once the card's day has passed, -1E is the card's own report: its row in `earnings_reported` within ten days of the card's day, else the nearest 8-K with item 2.02 in those days (a preliminary result counts too; the bar names the day) | -1E: no result of the card's own report is stored (an older report never takes its place). All: no close is stored after the report day, or the stored prices are older than the latest session. The bar says which report it starts from, or why it is empty |
| Newest quarter, in the drawer | a line under the EPS chart when the newest quarter is an older report than the card's | the card's own report is stored, or still to come |
| Past implied move | nothing: no option price from before those reports is stored | always |
| Edge (#2825) | the median 1-day move of the last four reports before the card's own over the expected move. `filing_item.accepted_at` of the 8-K with item 2.02 says which session traded a report first: before 09:30 New York that day, from 16:00 the next one; in between nothing is decided. 949 of 955 decided reports were right (24 Dec 2026). R4's own `hist_move_ratio` stays empty | fewer than three of the four are decided, the company files no such 8-K ("report time not known", most often a foreign one), no expected move, or the report has passed |
| GEX of a report that has passed | the last stored evening before the report day (`store_reads.evenings_before`), against that evening's close | the chain did not hold the name, or the report is more than two evenings ahead |

### The expected move of a report that is out (#2822)

The gate, R4 and the card read one expected move. For a coming report it comes from the newest option evening. Once the
report is out, that evening prices the days after the news, so the move comes from the last stored evening before the
report (at most five calendar days before it), and the company stays on the page (avo, 25 Dec 2026). When no such evening
is stored, the move is empty and neither move gate judges the name. Volume, open interest and premium are the newest
evening's in every case. The report's day is the calendar's, or the filing day of the 8-K with results next to it. A name whose
calendar day is still ahead counts as coming, also when such an 8-K is out: it can be a preliminary result.

**Which calendar rows make a card (#2830).** Only a row the calendar's newest snapshot that covers its day still lists
(`core/earnings_dates.py`; Welcome, News and the screeners read the same rule). A dropped day gives a card only where the store
shows that the report is out. A coming row closes, and its card moves to the day the report came out, when a 10-Q, 10-K, 20-F or
40-F of the awaited period is filed, or when a result of that period is stored and a filing stands by it: the stored day alone
can be a guess. A company that filed a 10-Q or 10-K in the last three years needs one, or an 8-K with results, within ten days
of the result (three where the calendar's day is within ten too), and the nearest of them is from before the calendar's day; any
other a 20-F or 40-F within three days of it, or a 6-K, once the filing lists reach past the third session after the calendar's
day and hold no 6-K as near to that day or nearer. The card stays on the report's day after the calendar's day has passed. A
10-Q that follows the release by days moves the card no further when an 8-K with results was filed within three days of the
stored day; with one further off the 10-Q's own day is the surer one. A dropped day speaks against nothing, and a result on that
very day keeps the card there, as does one stored for a day after it; a failed read of the filings shows no dropped day, because
most of them never were a report; the company's row of another period does not count as the same report. A 6-K alone closes
nothing: the stored filing list names no item and no period for it.

**Which stored results a card shows (#2830, `module_earnings_radar/results.py`).** Not one of exactly 0 against an estimate of
0.05 or more, and not the same result and estimate under two quarters reported less than 50 days apart. A result whose estimate
is on another share basis stays without the estimate. A result of a 10-Q filer without an 8-K with results, 10-Q, 10-K, 6-K,
20-F or 40-F within ten days stays and has a dashed edge.

## Sector Classification

Tick are classified into 6 clusters via GICS sector → cluster routing:

| Cluster | Sectors | Example Tickers |
|---------|---------|-----------------|
| C1 — SaaS | Software, Cloud, Internet Services | NET, DDOG, CRWD |
| C2 — Hardware | Semiconductors, Electronics, Aerospace | SMCI, AAOI, PH |
| C3 — Fintech | Banks, Lending, Financial Services | RKT, SOFI |
| C4 — Crypto | Crypto Mining, Blockchain | MARA, CLSK |
| C5 — Consumer | Retail, Travel, Entertainment | ABNB, LYFT, CAVA |
| C6 — Energy | Oil, Gas, Utilities, Mining | XOM, VST, PPL |
