"""Drift guard: every Unusual Whales endpoint RevenueChaser calls must exist in the OpenAPI spec.

- ``docs/openapi.yaml``          — authoritative Unusual Whales API export (paths:).
- ``core/providers/unusual_whales.py``,
  ``core/index_registry.py``,
  ``module_spx_gamma/snapshot.py`` — the code that actually calls the API.

The three checks against the agent's UW skill (``SKILL.md``, which lives outside this repo) were removed: CI never
has that file, so they skipped on every run and guarded nothing (#2246 xs3-35-I3). Pure file reads — no network, no
provider imports, so this runs anywhere the repo does.
"""
from __future__ import annotations

import re
from pathlib import Path

_FILE = Path(__file__).resolve()
RC_ROOT = _FILE.parents[2]          # revenuechaser/
SPEC = RC_ROOT / "docs" / "openapi.yaml"


# Endpoint templates referenced by RevenueChaser source today, in canonical spec
# form (/api prefix, {param} braces). Mirrors: the UW provider's call sites
# (core/providers/unusual_whales.py), the index registry
# (core/index_registry.py) and the SPX-gamma snapshot / client
# (module_spx_gamma/snapshot.py). Each entry is checked against the spec below.
RC_ENDPOINTS = (
    # Calendar & earnings history (calendar_day_raw / earnings_data / earnings_history)
    "/api/earnings/premarket",
    "/api/earnings/afterhours",
    "/api/earnings/{ticker}",
    # Screener + ticker directory (screener_batch / screener_stocks / index registry)
    "/api/screener/stocks",
    "/api/stock-directory/ticker-exchanges",
    # Fundamentals (financials / income / balance / cash-flow)
    "/api/stock/{ticker}/financials",
    "/api/stock/{ticker}/income-statements",
    "/api/stock/{ticker}/balance-sheets",
    "/api/stock/{ticker}/cash-flows",
    # Flow (flow_recent / aggregate_flow / flow_per_expiry / spx flow-per-strike)
    "/api/stock/{ticker}/flow-recent",
    "/api/stock/{ticker}/flow-per-expiry",
    "/api/stock/{ticker}/flow-per-strike",
    # Dark pool
    "/api/darkpool/{ticker}",
    # Market
    "/api/market/oi-change",
    # Greeks & GEX (greeks / gex_levels / greek_exposure* / spot_exposures_by_strike)
    "/api/stock/{ticker}/greeks",
    "/api/stock/{ticker}/gex-levels",
    "/api/stock/{ticker}/greek-exposure",
    "/api/stock/{ticker}/greek-exposure/strike",
    "/api/stock/{ticker}/greek-exposure/expiry",
    "/api/stock/{ticker}/greek-exposure/strike-expiry",
    "/api/stock/{ticker}/spot-exposures/strike",
    # OI / IV / volume (oi_per_expiry / iv_rank / options_volume)
    "/api/stock/{ticker}/oi-per-expiry",
    "/api/stock/{ticker}/iv-rank",
    "/api/stock/{ticker}/options-volume",
    # Option tape & chains (option_trades / flow_alerts / option-contracts / expiry-breakdown)
    "/api/option-trades",
    "/api/option-trades/flow-alerts",
    "/api/stock/{ticker}/option-contracts",
    "/api/stock/{ticker}/expiry-breakdown",
    # SPX-gamma extras (interpolated_iv / max-pain / volatility*)
    "/api/stock/{ticker}/interpolated-iv",
    "/api/stock/{ticker}/max-pain",
    "/api/stock/{ticker}/volatility/term-structure",
    "/api/stock/{ticker}/volatility/realized",
    "/api/stock/{ticker}/volatility/variance-risk-premium",
    # Shorts / insider / 13F ownership / ETF holdings
    "/api/short_screener",
    "/api/shorts/{ticker}/interest-float/v2",
    "/api/insider/{ticker}",
    "/api/institution/{ticker}/ownership",
    "/api/etfs/{ticker}/holdings",
    # Price / info (ohlc / info)
    "/api/stock/{ticker}/ohlc/{candle_size}",
    "/api/stock/{ticker}/info",
)

_SPEC_PATH_RE = re.compile(r"^  (/api/\S+):\s*$")


def _spec_paths() -> set[str]:
    assert SPEC.exists(), f"spec not found: {SPEC}"
    found = set()
    for line in SPEC.read_text(encoding="utf-8").splitlines():
        m = _SPEC_PATH_RE.match(line)
        if m:
            found.add(m.group(1))
    return found


def test_rc_endpoints_all_exist_in_spec():
    spec = _spec_paths()
    assert spec, "no /api paths parsed from the spec — extraction may be broken"
    assert len(spec) >= 200, f"expected ~207 spec paths, parsed {len(spec)}"
    missing = [e for e in RC_ENDPOINTS if e not in spec]
    assert not missing, (
        "RevenueChaser calls endpoints that are not in docs/openapi.yaml:\n  "
        + "\n  ".join(missing)
    )

