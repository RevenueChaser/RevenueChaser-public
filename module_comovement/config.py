"""Co-movement board configuration.

Clustering membership comes from daily **returns**, not from the sector or
industry classification or filing text. Everything here is a knob so the numbers
are testable rather than magic. See docs/plan_rest.md.
"""
from __future__ import annotations

from revenuechaser.core.config import OUTPUT_DIR

COMOVEMENT_LATEST = OUTPUT_DIR / "comovement_latest.html"
COMOVEMENT_JSON = OUTPUT_DIR / "comovement" / "comovement_latest.json"

# avo, 13 Dec 2026: "Hepsi(hisse+eft) / hisse / eft" — the board's three views, default Hisse, one run per view.
VIEWS = ("stock", "all", "etf")
DEFAULT_VIEW = "stock"
VIEW_KINDS = {"stock": ("stock",), "etf": ("etf", "trust"), "all": ("stock", "etf", "trust")}

# ── Universe / OHLC ─────────────────────────────────────────────────────────
# Cluster the shared universe. There is no market-cap floor any more (avo, 29 Oct
# 2026): ``core.universe.DEFAULT_MC_MIN`` is 0 and the universe is ``my_universe``
# (``core.universe``). The board's own ``floor`` setting defaults to it, so a run can
# still ask for a floor; the default asks for none.
# The span of the prices store the board reads, back from its newest session (``ohlc.history_start``; PR 8): the
# history the old ``swing_ohlc`` cache held. The bars themselves come from the prices build only.
OHLC_PERIOD = "2y"

# ── Return matrix ───────────────────────────────────────────────────────────
WINDOW = 252          # last N sessions
MIN_OBS = 126         # drop a ticker with fewer non-null returns
MIN_PERIODS = 60      # pairwise Pearson minimum overlap
# A window never needs more than this share of its sessions (Co-movement review S2): ``min(MIN_OBS, window)`` asked
# the 6-month window for 126 of 126 returns, so one missing daily bar dropped the name. 0.95 lets the 126 window miss
# 7; the longer windows keep MIN_OBS (126). A missing session can come back (PR 8): the prices build re-reads the
# last sessions every run and the history run (Run H) fills older gaps, so a name dropped today can return.
MIN_OBS_MAX_SHARE = 0.95

# Window is a board control (like horizon); ``WINDOW`` above is only its default.
WINDOW_OPTIONS = (21, 42, 126, 189, 252, 378)   # 1m / 2m / 6m / 9m / 1y / 1.5y
# Below this many sessions the run scales MIN_OBS = MIN_PERIODS = window // 2
# (never under SHORT_MIN_FLOOR), locks the horizon to 1 and skips the lagged
# persistence test. Measured workable on the live store: 21 -> 3,603 clustered.
SHORT_WINDOW = 126
SHORT_MIN_FLOOR = 15

# Settings bounds (core/board_settings.py reads these; values default to the
# constants in this file).
MIN_OBS_LO = 60
MIN_PERIODS_LO = 20
OOS_HOLDOUT_LO, OOS_HOLDOUT_HI = 42, 126
WINSOR_K_LO, WINSOR_K_HI = 4.0, 8.0
BENCH_STALE_LO, BENCH_STALE_HI = 0, 5

# The board's type filter (PR 2, a setting): 0 correlates every type ``my_universe`` holds (ETFs and funds
# included: a return correlation means something for them too), 1 operating companies only. Retired for the run's
# universe (avo, 13 Dec 2026): the view (``VIEWS``) replaces it; the setting stays readable, unused by ``engine.run``.
OPERATING_ONLY = 0

# ── Robust inputs (S10) ─────────────────────────────────────────────────────
# A column is winsorised to median ± WINSOR_K · 1.4826 · MAD before the
# correlation, so one earnings gap or SPAC print cannot decide a group.
WINSOR_K = 5.0
# A name whose close does not move for FLAT_RUN sessions or more, over more
# than FLAT_SHARE of the window, is a halt/flat printer: excluded, and reported.
FLAT_RUN = 5
FLAT_SHARE = 0.02

# ── Horizon / remove-market (see docs/dashboard_ui.md §8b) ──────────────────
# Overlapping ``log(P_t / P_{t-n})`` returns. One benchmark at a time: SPY,
# DIA and QQQ are collinear, so regressing on all three is unstable.
HORIZONS = (1, 3, 5, 10)
# Decision D4 (2026-09-26): the default is the 1-day return. At h=5 the 252-row
# window holds only ~50 independent observations, and split-half ARI is 0.23 vs
# 0.36 at 1d (review §4d), so 1d is the more stable of the two.
DEFAULT_HORIZON = 1
DEFAULT_BENCHMARK = "spy"
BENCHMARKS = {"off": None, "spy": "SPY", "dia": "DIA", "qqq": "QQQ"}
BENCH_STALE_SESSIONS = 2   # benchmark this many sessions behind → truncate + warn
# A name with no bar in the last ``STALE_SESSIONS + 1`` sessions up to ``prices_through`` is left out of the groups and
# counted with the missing bars (review 17 Nov 2026, F6): its returns would end sessions before everyone else's, so its
# correlations read a different window. Live, 37 of 5,391 names were 3+ sessions behind (HCHL 108).
STALE_SESSIONS = 2
# Review v2 N2 (avo's card, 17 Nov 2026: "14 günden eskiyi sil"): a stored run deletes runs older than this many
# days, keeping each config hash's newest run (a Refresh and the Relatedness board read the newest).
KEEP_DAYS = 14
# #95: windows a Fetch also computes and stores (store-only, after the board is
# written), so switching to them serves the stored run instead of re-clustering.
PRECOMPUTE_WINDOWS = (126, 252)   # 6m, 1y
# A stored run with an ``as_of`` older than this is never served by a window
# switch or precompute (it always re-clusters instead). Bump it to the current
# UTC time whenever a change alters the engine's numbers at the same config
# hash and prices (e.g. #117's multi-day move) — otherwise a stale stored run
# could be served as if it already reflected the change.
# #379 D01 switch: the closes are D01's adjusted ones, not swing_ohlc's. Stamped when the R8a stack was frozen
# (2026-10-17 03:30 Amsterdam); the merge gate checks before the restart that no stored run is newer, since a run the
# older build stored after this time would be served until the next D01 write.
# #583: bumped so a run stored before the neighbour list (no ``neighbours_json``) re-clusters instead of being served.
ENGINE_EPOCH = "2026-12-06T22:15:00+00:00"
# The engine's method, part of ``engine.config_hash``: bump it when a change alters a run's numbers at the same
# inputs. A stored run, null or lagged test of an older method then never matches, so it is neither served nor
# reused, with no race against a run the older build stores before the restart (unlike ``ENGINE_EPOCH``).
# 2: the Fable review of 28 Oct 2026 (held-out test winsorised, S3; h>1 null and factor count, S1; null mean, N1).
# 3: PR 8 (G3), the closes come from the prices store (Alpaca, total-return factors) instead of D01.
# 4: the review of 17 Nov 2026, F6 (a name with no recent bar is not clustered) and F7 (flat printers judged on the
#    run's window, not the whole stored history).
# 5: the xReview of 17 Nov 2026: the market beta is fitted on winsorised returns.
# 6: review v2 (17 Nov 2026), N10: the h > 1 null shuffles residualised daily returns, like the groups it judges.
# 7: #2302, the held-out quarter is residualised and winsorised with the formation window's betas and bounds.
METHOD = 7

# ── "Moves with" neighbour list (#583) ──────────────────────────────────────
# avo's decision (6 Dec 2026, via Brain): up to NEIGHBOUR_TOP neighbours with r >= NEIGHBOUR_MIN_R, cut from the
# run's own residual correlation matrix; a name with fewer than NEIGHBOUR_MIN_N shows "no reliable co-movers".
# Measured only on the 252-session, 1-day, SPY-residual run (claude-coordinator PR 2484, RESULT.md: all 6 rolling
# folds clear r >= 0.40 / 80 % above the pair noise bar / 50 % of names listed), so only that run carries a list.
NEIGHBOUR_MIN_R = 0.35
NEIGHBOUR_TOP = 10
NEIGHBOUR_MIN_N = 3
NEIGHBOUR_WINDOW, NEIGHBOUR_HORIZON, NEIGHBOUR_BENCHMARK = 252, 1, "spy"

# ── Clustering ──────────────────────────────────────────────────────────────
# Ward (review 2026-10-01 §1): average linkage chained a quarter to half of the
# universe into one catch-all group; Ward on the same √(2(1−ρ)) distance (a
# Euclidean distance on standardised series, so Ward is admissible) explained
# 0.306 of next-year residual co-movement at k=80 vs 0.195 average and 0.244
# for GICS sub-industry (a measurement from before #266 retired the GICS tree).
LINKAGE = "ward"

# Cut tiers by universe size: (min_n, cuts). The first tier whose min_n <= n
# applies. Three views — broad / medium / tight — never a single hidden k.
# The large tier, measured on live data (#582, 17 Nov 2026, ~5,100 names, two held-out quarters): the out-of-sample
# R² of a name on its group's other members (lift over same-size random groups) was k20 .15 with one group holding 33 %
# of the names, k60 .19-.20 (largest 13-16 %), k120 .22, k250 .23, k600 .24-.25 with 36+ groups under 4 names. R² is flat
# above ~120. avo chose 60 / 120 / 250 (17 Nov 2026).
CUT_TIERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (2000, (60, 120, 250)),
    (500, (10, 30, 80)),
    (0, (5, 15, 40)),
)

# S12: a group holding more than this share of the clustered names at its cut
# is the catch-all — a weak shared move, not a theme. Derived, never stored.
CATCHALL_SHARE = 0.40

# ── Out-of-sample persistence (review 2026-10-01 §1, persistence.py) ───────
# Groups are also formed on the window ending OOS_HOLDOUT sessions ago and
# tested on that last quarter only (Fetch-only, one extra clustering). A current
# group whose best Jaccard overlap with a lagged group is at least
# PERSIST_MIN_JACCARD is "the same group a quarter ago"; below it, "new".
OOS_HOLDOUT = 63
OOS_MIN_SHARE = 0.63  # held-out returns a name needs = round(0.63 x OOS_HOLDOUT)
OOS_MIN_OBS = round(OOS_MIN_SHARE * OOS_HOLDOUT)   # 40 at the default holdout
PERSIST_MIN_JACCARD = 0.5

# ── Labeling ────────────────────────────────────────────────────────────────
# Legacy majority rule (label_cluster, research scripts only): more than half
# the members share one industry or theme, and the cluster is big enough.
LABEL_MIN_SHARE = 0.5
# Both rules: a cluster smaller than this is never named.
LABEL_MIN_N = 4
# Enrichment rule (label_level, #97). Against the names clustered at that cut,
# an industry (else a theme) must pass every gate: BH q, hits, share and lift.
LABEL_Q_MAX = 0.01
LABEL_MIN_HITS = 4
LABEL_MIN_ENRICH_SHARE = 0.25
LABEL_MIN_LIFT = 3.0


def cuts_for(n: int) -> tuple[int, ...]:
    """Cut set for a universe of ``n`` tickers (see ``CUT_TIERS``)."""
    for min_n, cuts in CUT_TIERS:
        if n >= min_n:
            return cuts
    return CUT_TIERS[-1][1]
