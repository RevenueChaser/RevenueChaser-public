"""#93: the recompute speed-up must not change a single number.

``golden_recompute_parity.json`` was captured from the code *before* #93 (the
per-column ``residualize``). The fixture is a small market: 160 names in 8
blocks on a SPY factor over 400 sessions, plus one short-history name and two
names with missing bars, so the residual mask, the short-history drop and the
benchmark split all take part. Every payload key is compared except the two
clock stamps (``as_of`` / ``generated_at``); floats compare with the tolerance
of ``test_settings._diff``.

#266 regenerated the golden once: the members now carry UW's two levels (``sector``, ``industry``, ``gics`` =
``[sector, industry]``) instead of the GICS keys, and the seed stores the eight old sub-industry strings as
``industry``. Before regenerating, ``payloads()`` was compared with the old golden with those member keys
removed: no difference in any other key (labels, ids, numbers). Then ``json.dumps(payloads())`` was written.

#97 (enrichment labels) regenerated it again: compared with the old golden with ``label`` removed and each cut sorted
by cluster id, no other key differed (numbers within the 1e-9 tolerance), so only the label text and the card order
it drives changed. Then ``json.dumps(payloads())`` was written.

#379 D01 switch regenerated it again: the market is seeded as D01 bars (``d01_bars.write_bars``) and read through
``core.prices.daily_bars(basis="adjusted")``. Compared with the old golden with ``source`` removed, no key differed
(floats within the 1e-9 tolerance; the last digits move by about 1e-15); ``source`` now names D01 and drops
``ttl_days``. Then ``json.dumps(payloads())`` was written.

#379 review RB-8 regenerated it once more: a Fetch downloads no prices, so the ``no_prices`` and ``missing_bars``
funnel steps carry ``fix`` = null instead of "Fetch prices". Compared key by key with the old golden: exactly those
8 ``fix`` values differ (4 cases x 2 steps), nothing else. Then ``json.dumps(payloads())`` was written.

Data Health S11 (#80, #124) regenerated it once more: every payload gains the additive ``provider_health`` key for
the provider-health banner. Compared with the old golden with ``provider_health`` removed: no key differed (floats
within the 1e-9 tolerance). Then ``json.dumps(payloads())`` was written.

The Fable review of 28 Oct 2026, S3 (the held-out quarter read on winsorised residuals) regenerated it once more.
Compared key by key with the old golden: the four ``config_hash`` values (the hash now carries ``config.METHOD``)
and, in the persisted case only, three ``oos_r`` and two ``oos_base`` values moved (by under 2e-4); no ``held``
verdict, member, label or other number changed. Then ``json.dumps(payloads())`` was written.

S1 of the same review (h > 1: the null from shuffled daily returns summed over h sessions, the factor count on every
h-th row) regenerated it again. Compared key by key: only ``w252_h5``'s ``n_factors`` moved, 10 -> 6 (the fixture
has eight blocks; 125-odd overlapping rows read as independent had counted more than there are). The 5-day case is
store-only, so its null is the stored one and no verdict moved. Then ``json.dumps(payloads())`` was written.

The market-cap floor going (avo, 29 Oct 2026: the tier is the whole limit) regenerated it once more. Compared
key by key on a clean store: exactly 20 of 20,210 keys moved, five in each of the four cases -- ``config_hash``,
``funnel/floor`` and ``settings/floor`` and ``source/floor_mc`` (300,000,000 -> 0) and the ``below_floor`` step's
label, which no longer names a floor. No number, cluster, member, label or verdict changed: the fixture's 161
names were all above the old floor, so the set it clusters is the same one. Then ``json.dumps(payloads())`` was
written.

(The first attempt at that comparison ran ``payloads()`` from a bare script instead of under ``rawstore_tmp_db``
and reported 1,048 moved keys. They were the previous invocation's persisted run leaking into the next: on a clean
store the number is 20. A capture outside the fixture is not a capture.)

S2 (a window needs at most 95 % of its sessions) regenerated it again. Compared key by key: only ``w126_h1`` moved,
its ``min_obs`` 126 -> 119 (in ``settings``, ``funnel`` and the "Missing price bars" label) and so its
``config_hash``; the fixture's two gappy names miss more than 7 sessions and stay dropped, and no cluster changed.
Then ``json.dumps(payloads())`` was written.

PR 8 (G3) regenerated it again: the market is seeded in the prices store (``prices_bars.write_bars`` now writes
``prices.duckdb``) and read through ``rcdata.read.ticker_bars(basis="total_return")``, and ``config.METHOD`` is 3.
Compared key by key: in each of the four payloads only the ``config_hash`` (the method), the three ``source`` texts
and the "Missing price bars" label (a missing session can come back, review S2) moved; no number, member, label or
verdict changed. Then ``json.dumps(payloads())`` was written.

PR 2 (the universe is Tiers A and B whole, avo 30 Oct 2026) regenerated it once more. Compared key by key with
the old golden after removing the new keys (``funnel/operating_total``, ``funnel/operating_only`` and
``settings/operating_only``): exactly 12 differences, the three type-group funnel steps of each case, which are now
notes ("Kept, of which: ...", count 0, no ``by_design``) instead of by-design drops, since Co-movement's type filter
is off by default. No number, cluster, member, label or verdict changed. Then ``json.dumps(payloads())`` was
written. The review's M1 then put the type filter into ``config_hash``: the four ``config_hash`` values moved and
nothing else, edited by hand.

The review of 17 Nov 2026 (F6 stale names, F7 flat printers on the window) bumped ``config.METHOD`` to 4. The fixture
has no name 3+ sessions behind (its gappy names' last gaps are sessions 394 and 380 of 400) and no flat stretch, so
only the four ``config_hash`` values move; edited by hand, each recomputed from ``engine.config_hash``'s formula.

The xReview of the same day (the market beta fitted on winsorised returns) bumped it to 5. No return or market value
of the fixture lies beyond 5 MADs in any case's window, the lagged one or the held-out quarter (checked on
``_market()``), so the clip changes no beta: again only the four ``config_hash`` values move, edited by hand.

Review v2 (17 Nov 2026) moved two things. N3: the "Missing price bars" label adds "or no bar in the last 3" (4
values). N10: the h > 1 null is drawn from residualised daily returns, so ``config.METHOD`` is 6 (4 hashes). The null
runs only when a run persists, and the persisted case is at 1 day, so no number moves. Both edited by hand.

#642 moved the unknown-type note's link: the Settings page's ``identity`` card went with the universe table, so the
note points at the identity funnel that is still drawn there (``nd-identity``). Exactly the four
``funnel_steps[6]/link/anchor`` strings move, one per case; edited by hand.

The three Co-movement views (stock / all / etf, avo 13 Dec 2026) regenerated it once more, edited by hand: each of
the four ``config_hash`` values gains the ``|view=stock`` suffix, ``funnel`` gains ``view`` and ``out_of_view`` (0,
the fixture is stocks only), and ``funnel_steps`` gains the by-design "Outside this view" drop after
``no_market_cap`` (count 0), and the three "Kept, of which" type notes leave the stock view (their counts are the
whole universe's; only Hepsi shows them). The view toggle (step 3) adds the top-level ``view`` key (``"stock"``) to
every payload, edited by hand. No other key moved.

#2302 (the held-out quarter is residualised and winsorised with the formation window's betas and bounds) bumped
``config.METHOD`` to 7: the four ``config_hash`` values move, and in ``w252_h1_persist`` only the ``persist/oos_r`` and
``persist/oos_base`` values of the matched groups (34 of each, oos_r by under 0.03); no ``held`` verdict, ``oos``
summary, member, label, cluster or other number moved, which shows the board's own run and the formation are
unchanged. Taken from the CI diff (the assertion now prints every moved value) and edited by hand.

#3073 took the "Fetch caps" button off the no-market-cap drop (a Fetch downloads no caps): the four
``funnel_steps[2]/fix`` values are null, one per case; edited by hand. No other key moved.
"""
from __future__ import annotations

import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from revenuechaser.rcdata.tests import universe_store
from revenuechaser.module_comovement import engine
from revenuechaser.module_comovement import returns as returns_mod
from revenuechaser.module_comovement.tests import prices_bars
from revenuechaser.module_comovement.tests.test_settings import _diff

_GOLDEN = Path(__file__).with_name("golden_recompute_parity.json")
# The same eight strings the golden was captured with (they were sub-industries then, #266 reads them
# from ``industry``): changing them would re-sort the equal-sized groups and move every cluster id.
_INDUSTRIES = ("Semiconductors", "Regional Banks", "Oil & Gas Exploration & Production",
               "Biotechnology", "Electric Utilities", "Application Software",
               "Restaurants", "Aerospace & Defense")
# (window, horizon, persist) — the persisted case runs last, so the three
# store-only cases see no stored run and judge nothing.
CASES = (("w252_h1", 252, 1, False), ("w126_h1", 126, 1, False),
         ("w252_h5", 252, 5, False), ("w252_h1_persist", 252, 1, True))


def _market(n: int = 400, blocks: int = 8, per: int = 20, seed: int = 93):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="B")
    mkt = rng.normal(0, 0.011, n)
    data = {"SPY": mkt}
    for b in range(blocks):
        factor = rng.normal(0, 0.006, n)
        for i in range(per):
            beta = 0.6 + 0.8 * rng.random()
            load = 0.5 + rng.random()
            data[f"B{b}N{i:02d}"] = (beta * mkt + load * factor
                                     + rng.normal(0, 0.008, n))
    ret = pd.DataFrame(data, index=idx)
    ret["SHORT"] = rng.normal(0, 0.01, n)
    ret.iloc[: n - 60, ret.columns.get_loc("SHORT")] = np.nan   # listed 60 sessions ago
    for name in ("B1N03", "B5N11"):                              # missing bars
        gaps = rng.choice(np.arange(1, n), size=25, replace=False)
        ret.iloc[gaps, ret.columns.get_loc(name)] = np.nan
    return ret


def _seed(ret: pd.DataFrame) -> list[str]:
    """Store the market (a NaN return = no bar that day) and its universe."""
    tickers = [t for t in ret.columns if t != "SPY"]
    universe_store.replace([{
        "ticker": t, "market_cap": 1.0e10, "sector": "Technology",
        "price": 10.0, "name": t,
        "industry": (_INDUSTRIES[int(t[1])] if t.startswith("B") else "Unclassified"),
        "quote": {"symbol": t}} for t in tickers])
    now = time.time()
    rows = []
    for t in ret.columns:
        col = ret[t]
        price = 100 * np.exp(col.fillna(0.0).cumsum())
        # Plain lists, not ret[t].loc[ts] per row: 1.5M pandas lookups were 66 s of the suite (#896).
        for ts, p, r in zip(price.index, price.tolist(), col.tolist()):
            if np.isnan(r):
                continue
            rows.append({"ticker": t, "ts": ts.isoformat(), "open": p, "high": p,
                         "low": p, "close": float(p), "volume": 1.0, "cached_at": now})
    prices_bars.write_bars(rows)
    return tickers


def _strip(p: dict) -> dict:
    # #583 adds ``neighbours``, a cut of the same matrix; the golden predates it, and the clustering it guards is
    # unchanged (``test_neighbours_583`` covers the list).
    out = {k: v for k, v in p.items() if k not in ("as_of", "generated_at", "neighbours")}
    return json.loads(json.dumps(out, default=str))


def payloads() -> dict:
    """The four case payloads on a freshly seeded store (also used to capture)."""
    tickers = _seed(_market())
    return {name: _strip(engine.run(no_fetch=True, tickers=tickers, window=w,
                                    horizon=h, persist=p))
            for name, w, h, p in CASES}


def test_recompute_reproduces_the_pre_change_payload(rawstore_tmp_db):
    golden = json.loads(_GOLDEN.read_text(encoding="utf-8"))
    got = payloads()
    assert list(got) == list(golden)
    diffs = [d for name in golden for d in _diff(got[name], golden[name], name)]
    assert not diffs, "\n".join(diffs)


def test_residualize_does_not_fragment_a_wide_frame():
    rng = np.random.default_rng(0)
    idx = pd.date_range("2025-01-01", periods=80, freq="B")
    ret = pd.DataFrame(rng.normal(0, 0.01, (80, 300)), index=idx,
                       columns=[f"T{i:03d}" for i in range(300)])
    market = pd.Series(rng.normal(0, 0.01, 80), index=idx)
    with warnings.catch_warnings():
        warnings.simplefilter("error", pd.errors.PerformanceWarning)
        out = returns_mod.residualize(ret, market)
    assert out.shape == ret.shape and list(out.columns) == list(ret.columns)
