# R7 — Accounting Quality

**Weight:** 0% of the composite direction score: scored and shown, no vote since 23 Dec 2026 (avo) until a forward test shows an edge; NRC skips its quality slot too
**Source:** provider financials (the same `fin_records` as R3); no store serves them to this board yet (#1860), so R7 is unavailable in a live run
**File:** `module_earnings_radar/rules/rule7_accounting.py`

## What It Measures

Are reported earnings cash-backed, or booked ahead of cash? Signed Sloan
accruals only. Deferred revenue / RPO live in **R3** (SaaS cluster) — scoring
them here double-counted SaaS and false-fired names whose “DR” is
`customer_deposits`.

## Sloan Accruals

```
accruals = (net_income − cash_from_operations) / total_assets
```

Need all three fields and `TA ≠ 0`. Else `unavailable` (`score=None`, never 0). A net-income mismatch between
the income statement and the cash-flow statement is `unavailable` too, before Sloan is computed
("Sloan period mismatch").

| Accruals | Score | Signal |
|:--------:|:-----:|--------|
| > +10% | **−30** + flag | Earnings not cash |
| > +5% | −10 | Elevated accruals |
| ≤ +5% (incl. negative) | **+20** | Cash-backed; `< −5%` reason is “cash well above earnings” |

No `abs()`. CFO ≫ NI is not manipulation.

Coverage is 1.0 when Sloan is present, else 0. The score is **not** scaled by coverage.

## Interpretation

R7 leans the **direction** score (Sloan: high positive accruals underperform).
It is not a veto; no rule blocks a card.
