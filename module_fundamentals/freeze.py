"""Fundamentals board -> forecast ledger rows (#128).

``freeze_payload`` is the last step of a Fundamentals Fetch (``app/runners.run_fundamentals``): it
applies the shared freeze rule (``core.ledger.freeze_board``) to the board just built and appends the
shown candidates to ``forecast_ledger``. The mapping lives here, in the module, not in ``core/``.
"""
from __future__ import annotations

from revenuechaser.core import fiscal_year, ledger
from revenuechaser.module_fundamentals import config
from revenuechaser.module_fundamentals import debt as _debt
from revenuechaser.module_swing_potential import config as swing_config

SOURCE = "fundamentals"
LABEL = "Fundamentals"

# The thresholds the board scores with; ``model_version`` hashes exactly these. A saved setting (the two prefilter
# floors, the type filter, the seven rule thresholds and the sector cuts, ``module_fundamentals/settings.py``)
# replaces its config value or joins the hash only when overridden, so the default leaves the model version as it was.
_HASHED = (
    "MIN_PRICE", "MIN_DOLLAR_VOLUME",
    "RO40_MIN", "GROWTH_MIN", "ROIC_MIN", "ROIC_IC_MIN_SHARE", "GM_MIN", "ND_EBITDA_MAX",
    "DIST_52W_MAX", "RS_6M_MIN", "DISTORTED_GROWTH", "DISTORTED_REV_MIN", "TAX_RATE",
    "EXCLUDED_SECTORS", "RO40_BARRIER",     # #386 F1 data-health gates
    "BAR_SPAN_MAX_DAYS",                    # #2431 BD-P10-D9
)
# Fundamentals review 17 Nov N7: thresholds that live outside config.py but move a score (the debt inference, the
# debt note's date window, the stale-annual cut). ``ABOVE_200D`` left the hash: no rule reads it.
# #2485: Fundamentals reads sma200 and the 52-week high through compute_indicators, so Swing's two period names
# move its version.
_HASHED_ELSEWHERE = ((_debt, "INTEREST_FLOOR_USD"), (_debt, "NOTE_DAYS"), (fiscal_year, "STALE_DAYS"),
                     (swing_config, "SMA_LONG"), (swing_config, "YEAR_SESSIONS"))


def _overrides(overrides: dict | None) -> dict:
    """The run's own saved values (the payload's ``setting_overrides``, Grok correction 2: a Save between the scan and
    the freeze must not tag the run), else the store's now."""
    if overrides is not None:
        return dict(overrides)
    from revenuechaser.module_fundamentals import settings as fund_settings
    return fund_settings.stored_overrides()


def effective_config(overrides: dict | None = None) -> dict:
    return {**{name: getattr(config, name) for name in _HASHED},
            **{name: getattr(mod, name) for mod, name in _HASHED_ELSEWHERE},
            **_overrides(overrides)}


def model_version(overrides: dict | None = None) -> str:
    return ledger.model_version(config.SELECTION_VERSION, effective_config(overrides))


def picks(candidates: list[dict]) -> list[dict]:
    """The board's shown candidates as ledger picks. ``rank`` is the 1-based position on the board."""
    return [{
        "subject": c["ticker"],
        "rank": position,
        # #2175 M6: an "FY EBITDA" Rule of 40 is the one the rule calls unknown, so the ledger scores it as unknown too
        "score": None if "EBITDA" in str(c.get("ro40_basis") or "") else c.get("ro40"),
        "bucket": c.get("bucket"),     # #386 F2: the rules passed ("rule_of_40+quality+momentum"), not a 1-3 count
        "market_cap": c.get("market_cap"),
        "sector": c.get("sector"),
        "shown_price": c.get("price"),
        "stop": None,
        "target": None,
    } for position, c in enumerate(candidates, start=1)]


def freeze_payload(payload: dict, *, run_id: str | None = None, now=None) -> ledger.Outcome:
    """Freeze a finished Fundamentals payload when the rule allows it; the outcome is also a job note.

    The board's prices come from the prices store (D01), so the anchor and the per-candidate check are the same as
    Swing's: SPY and each frozen name must end on one complete session D.
    """
    return ledger.freeze_board(
        SOURCE, LABEL, payload, rows_key="candidates", to_rows=picks,
        model_version=model_version(payload.get("setting_overrides")),
        run_id=run_id, now=now, anchor=ledger.spy_anchor_problem,
        bar_gaps=ledger.ohlc_gaps)


# ── Turnaround mode (#67): its own ledger source and its own model version ──
TURN_SOURCE = "fundamentals_turnaround"
TURN_LABEL = "Fundamentals turnaround"
# The mode's thresholds plus the shared scan it reads (prefilter, sector exclusions, stale cut). Not the board's
# ``_HASHED``: a change on either side moves only its own model version.
_TURN_HASHED = (
    "TURN_CAP_MIN", "TURN_CAP_MAX", "TURN_MIN_SIGNALS", "TURN_EBIT_FLOOR", "TURN_MARGIN_UP", "TURN_RO40_UP",
    "TURN_BASE_GROWTH_MAX", "TURN_BASE_REV_MIN", "TURN_FY_DAYS", "TURN_EVENT_ITEMS", "TURN_ONEOFF_NI_MULT",
    "TURN_ONEOFF_REV_DROP", "MIN_PRICE", "MIN_DOLLAR_VOLUME", "EXCLUDED_SECTORS",
)


def turnaround_effective_config(overrides: dict | None = None) -> dict:
    from revenuechaser.core.board_settings import FUND_THRESHOLD_KEYS
    # The seven rule thresholds score the board, not the mode: a saved one moves only the board's model version.
    return {**{name: getattr(config, name) for name in _TURN_HASHED}, "STALE_DAYS": fiscal_year.STALE_DAYS,
            **{k: v for k, v in _overrides(overrides).items() if k not in FUND_THRESHOLD_KEYS}}


def turnaround_model_version(overrides: dict | None = None) -> str:
    return ledger.model_version(config.TURN_SELECTION_VERSION, turnaround_effective_config(overrides))


def turnaround_picks(items: list[dict]) -> list[dict]:
    """The selected turnaround names as ledger picks; ``bucket`` names the signals that fired."""
    return [{
        "subject": c["ticker"], "rank": position, "score": c.get("ro40_change"),
        "bucket": "+".join(k for k in ("fcf_turn", "margin_up3", "ro40_up10") if c.get(k)),
        "market_cap": c.get("market_cap"), "sector": c.get("sector"), "shown_price": c.get("price"),
        "stop": None, "target": None,
    } for position, c in enumerate(items, start=1)]


def freeze_turnaround(payload: dict, *, run_id: str | None = None, now=None) -> ledger.Outcome:
    """Freeze the turnaround list under the board's rule (SPY anchor, every pick's complete session bar)."""
    return ledger.freeze_board(
        TURN_SOURCE, TURN_LABEL, payload, rows_key="turnaround", to_rows=turnaround_picks,
        model_version=turnaround_model_version(payload.get("setting_overrides")), run_id=run_id, now=now, anchor=ledger.spy_anchor_problem,
        bar_gaps=ledger.ohlc_gaps)
