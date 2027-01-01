"""The side and the package flag of one option print (a UW ``flow-recent`` row), the one rule both the options data
(``rcdata/build/options/rows.py``, ``option_print.side`` / ``package``) and the Earnings Radar lean
(``core/providers/unusual_whales.py`` ``aggregate_flow``, R5) read.

Side: UW's side tag (``tags``, ``docs/openapi.yaml`` "Option Trade") when the print has one, else the side of its
NBBO's midpoint the price is on: above the midpoint ``ask``, below it ``bid``, on it ``mid``. None without a tag and
without a quote whose bid is under its ask. **Default chosen, change if avo prefers.** The first real sample
(2026-10-28, SPX, AAPL and NVDA, 300 prints, every one tagged) found this nearer-side rule agreeing with UW's tag on
235 of the 241 prints with a quote, and the strict rule (at or above the ask ``ask``, at or under the bid ``bid``,
anything inside the spread ``mid``) on only 123 of the 300, so the strict rule is not the fallback. The alternatives
are UW's tag only (a print without one has no side) and the strict rule. The 59 prints without a quote were all
``exht``, so for those the tag is the only side. The print's ``price``, ``nbbo_bid`` and ``nbbo_ask`` stay stored, so
another rule can be read from them at any time.

Package: the print's OPRA trade condition (``upstream_condition_detail``) is a multi-leg (``ml*``, ``m*sl``),
stock-tied (``tl*``, ``t*sl``) or older spread, straddle, buy-write or combo code.

Sweep and block are the two rules lane D of #1431 asked for, at the bottom of this file: sweep from OPRA's
intermarket-sweep marker (measured, UW carries it twice and the two agree), block from the size cut, because
no vendor tags one. Neither is stored on ``option_print`` yet — that column pair is a schema bump of its own.
Parked (#2248 xs3-40-I3): no code calls the two rules until ``rows.py`` stores the flags; their tests pin the
rules for that day, not anything served.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

SIDE_TAGS = {"ask_side": "ask", "bid_side": "bid", "mid_side": "mid"}
PACKAGE_CODES = frozenset({"mlet", "mlat", "mlct", "mlft", "mesl", "tlet", "tlat", "tlct", "tlft", "tasl",
                           "masl", "mfsl", "tesl", "tfsl", "sprd", "stdl", "bwrt", "cmbo", "cbmo"})
# ThetaData sends OPRA's condition as a number: spread, straddle, buy-write and combo (35-38), multi-leg and
# stock-tied (130-144). A cancel record (40-44) is no trade.
THETADATA_PACKAGE_CODES = frozenset(map(str, (*range(35, 39), *range(130, 145))))
THETADATA_CANCEL_CODES = frozenset(map(str, range(40, 45)))


def _decimal(value) -> Decimal | None:
    """Exact, so a price on the midpoint of 1.10 and 1.20 is on it (in floats 1.10 + 1.20 is 2.3000000000000003)."""
    try:
        d = None if value in (None, "") else Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return d if d is not None and d.is_finite() else None


def _texts(value) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v is not None]
    return [str(value)]


def print_side(item: dict) -> str | None:
    """``ask``, ``bid`` or ``mid`` (see the module doc), or None."""
    for tag in _texts(item.get("tags")):
        if tag.lower() in SIDE_TAGS:
            return SIDE_TAGS[tag.lower()]
    price, bid, ask = (_decimal(item.get(k)) for k in ("price", "nbbo_bid", "nbbo_ask"))
    if price is None or bid is None or ask is None or not 0 <= bid < ask:
        return None
    twice_price, spread_sum = 2 * price, bid + ask
    return "ask" if twice_price > spread_sum else "bid" if twice_price < spread_sum else "mid"


def is_package(item: dict) -> bool | None:
    """True for a package's trade condition, False for any other condition, None when the print has none."""
    code = str(item.get("upstream_condition_detail") or "").strip().lower()
    return None if not code else code in PACKAGE_CODES or code in THETADATA_PACKAGE_CODES


# ── Sweep and block (lane D of #1431) ─────────────────────────────────────────────────────────────────
# Sweep: OPRA's intermarket-sweep marker, which UW carries twice — the ``intermarket_sweep`` report flag and
# the ``isoi`` condition. Measured on the stored 2026-11-20 session (4,800 prints of the list and earnings
# sets): the two agree on every one of the 19 sweeps, so either field answers and neither is guessed. This is
# the ISO marker of one print, not UW's per-contract ``sweep_volume``, which aggregates a sweep order's legs.
SWEEP_FLAGS = frozenset({"intermarket_sweep"})
SWEEP_CODES = frozenset({"isoi", "slai", "mlai", "mlfi", "mlci"})
# Block: a size rule, because neither UW nor OPRA tags one. Measured on that same session: median size 1,
# p99 100, max 678; 56 prints of 100 contracts or more and 5 of a million dollars or more.
# shortcut: the two thresholds are the market's usual block cut, not scored against a vendor tag (there is
# none to score against); revisit if a side/flow source with its own block tag is bought.
BLOCK_SIZE = 100
BLOCK_PREMIUM = 1_000_000


def is_sweep(item: dict) -> bool | None:
    """True for an intermarket-sweep print, False for one marked otherwise, None when it carries no marker."""
    flags = {t.lower() for t in _texts(item.get("report_flags"))}
    code = str(item.get("upstream_condition_detail") or "").strip().lower()
    if flags & SWEEP_FLAGS or code in SWEEP_CODES:
        return True
    return None if not flags and not code else False


def is_block(item: dict) -> bool | None:
    """True for a print at or over either block threshold, False under both, None without a size or premium."""
    size, premium = (_decimal(item.get(k)) for k in ("size", "premium"))
    if size is None and premium is None:
        return None
    return (size is not None and size >= BLOCK_SIZE) or (premium is not None and premium >= BLOCK_PREMIUM)
