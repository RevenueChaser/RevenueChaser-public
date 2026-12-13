"""Earnings Radar board -> forecast ledger rows (#580, the rule of #128).

``freeze_cards`` is the last step of an Earnings Fetch (``app/runners.run_earnings_range``): it applies the shared
freeze rule (``core.ledger.freeze_board``) to the cards just rendered and appends them to ``forecast_ledger``, so the
board's calls can be scored later the way the screeners' are (#25). The mapping lives here, in the module, not in
``core/``.

Two rules are this board's own, because its cards are forward-looking:

- **Only a report still to come is a forecast.** A card whose earnings date is on or before the freeze session D is a
  report the market has already heard, so it is left out and the rest keep the board's order (``picks``). A Fetch of
  past days therefore freezes nothing, and the note says there were no usable picks.
- **No per-card bar check.** Swing and Fundamentals refuse the whole day when one shown name lacks its complete D bar,
  because every one of their scores is read from that bar. An Earnings Radar card is scored from the option chain, the
  flow and the estimates; one halted name must not refuse the board. SPY's own complete D bar in D01 still anchors the
  day (``core.ledger.spy_anchor_problem``), so ``forecast_date`` is a session the prices store has closed.

``market_cap`` and ``shown_price`` come from the card's two numeric fields (``market_cap_value``, ``shown_price``),
never from the rendered "$1.2B" / "$12.34" strings, which are rounded for the screen.

**The rule record (#1250).** When the ledger froze the day, every card it froze also leaves one
``earnings_rule_record`` row per rule and per result (``RECORD_COMPONENTS``, 11 a card) with the card's own
``rule_audit``: the score, weight, coverage, contribution, flags, reasons and the figures behind the score. The
record rows are built from the ledger rows themselves and written in the ledger's own transaction (#2129), so they
carry the ledger row's ``run_id``, ``frozen_at`` and ``model_version``, join on ``(forecast_date, subject)``, and
land together with the ledger rows or not at all. A day the ledger refuses, or has already frozen, writes no record.
"""
from __future__ import annotations

from datetime import date, datetime

from revenuechaser.core import ledger
from revenuechaser.core.config import (
    FLOW_SWEEP_BLOCK_MIN, INST_FLOW_MIN_NET, MAX_DEEP_CHECKS_PER_DAY, MAX_EXPECTED_MOVE_PCT,
    MIN_DOLLAR_OPTION_VOLUME, MIN_EXPECTED_MOVE_PCT, MIN_OPTION_VOLUME, MIN_TOTAL_OI, RULE_WEIGHTS,
    DIRECTION_RANGE, VOLATILITY_EDGE_RANGE, WATCHLIST_BYPASS,
)
from revenuechaser.module_earnings_radar import composite

SOURCE = "earnings_radar"
LABEL = "Earnings Radar"
RECORD_TABLE = "earnings_rule_record"
# Every rule, whether it votes or not (R1 an empty slot, R4 the volatility edge, R5 a tag, R6 the veto), then the
# card's three results. A rule absent from a card's ``rule_audit`` is stored as "had nothing to say".
RULES = ("rule1_drivers", "rule2_guidance", "rule3_financial", "rule4_volatility", "rule5_positioning",
         "rule6_macro", "rule7_accounting", "rule8_sentiment")
RESULTS = {"direction": "direction_score", "volatility_edge": "volatility_edge_score",
           "confidence": "confidence_score"}
RECORD_COMPONENTS = RULES + tuple(RESULTS)

# The gates in ``core/config.py`` that decide which calendar name is scored at all, and how deep the day goes.
_HASHED_GATES = {
    "MIN_OPTION_VOLUME": MIN_OPTION_VOLUME, "MIN_TOTAL_OI": MIN_TOTAL_OI,
    "MIN_DOLLAR_OPTION_VOLUME": MIN_DOLLAR_OPTION_VOLUME,
    "MIN_EXPECTED_MOVE_PCT": MIN_EXPECTED_MOVE_PCT, "MAX_EXPECTED_MOVE_PCT": MAX_EXPECTED_MOVE_PCT,
    "WATCHLIST_BYPASS": WATCHLIST_BYPASS, "MAX_DEEP_CHECKS_PER_DAY": MAX_DEEP_CHECKS_PER_DAY,
    "FLOW_SWEEP_BLOCK_MIN": FLOW_SWEEP_BLOCK_MIN, "INST_FLOW_MIN_NET": INST_FLOW_MIN_NET,
}


def effective_config() -> dict:
    """What the board scores with: the rule weights, the two score ranges, the filter gates and the call cuts."""
    return {
        "RULE_WEIGHTS": dict(RULE_WEIGHTS),
        "DIRECTION_RANGE": list(DIRECTION_RANGE),
        "VOLATILITY_EDGE_RANGE": list(VOLATILITY_EDGE_RANGE),
        "GATES": dict(_HASHED_GATES),
        "CUTS": dict(composite.SCORING_CUTS),
    }


def model_version() -> str:
    return ledger.model_version(composite.SELECTION_VERSION, effective_config())


def bucket(card) -> str:
    """The ledger bucket: the call and its conviction, e.g. ``OPTIONS_BULL|HIGH`` or ``WATCH|LOW``.

    The action carries the direction, so a scorer can tell a long call from a short one without the card.
    """
    return f"{getattr(card, 'final_action', '') or ''}|{getattr(card, 'conviction', '') or ''}"


def board_score(card) -> float:
    """The number the board ranks by (``pipeline.run``: confidence plus the preselect score)."""
    return round(float(getattr(card, "confidence_score", 0) or 0) + float(getattr(card, "pre_score", 0) or 0), 1)


def _report_date(card) -> date | None:
    return report_day(getattr(card, "earnings_date", None))


def report_day(value) -> date | None:
    """A report day from a ``date``, a ``datetime`` or ISO text; None when unreadable."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def picks(cards: list, session: date) -> list[dict]:
    """The shown cards whose report is still to come, as ledger picks, in board order.

    ``rank`` is the 1-based position among the frozen cards: a card left out does not leave a hole in the ranks.
    A card with no readable earnings date is left out too — without one there is nothing to say the report is ahead.
    """
    rows = []
    for card in cards:
        day = _report_date(card)
        if day is None or day <= session:
            continue
        rows.append({
            "subject": getattr(card, "ticker", ""),
            "rank": len(rows) + 1,
            "score": board_score(card),
            "bucket": bucket(card),
            "market_cap": getattr(card, "market_cap_value", None),
            "sector": getattr(card, "sector", "") or None,
            "shown_price": getattr(card, "shown_price", None),
            "stop": None,
            "target": None,
        })
    return rows


def freeze_cards(cards: list, *, run_id: str | None = None, now=None) -> ledger.Outcome:
    """Freeze a finished Earnings Fetch's cards when the rule allows it; the outcome is also a job note.

    Never raises for a refused freeze: the runner calls this after the board file is written.
    """
    payload = {"cards": list(cards or ())}
    return ledger.freeze_board(
        SOURCE, LABEL, payload, rows_key="cards", to_rows=lambda items: picks(items, _session(now)),
        model_version=model_version(), run_id=run_id, now=now, check_spy=False,
        anchor=ledger.spy_anchor_problem, extra=lambda frozen: record_rules(payload["cards"], frozen))


def _num(value):
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def record_rows(card, frozen: dict) -> list[dict]:
    """One card's rule record: a row per rule and per result, keyed like its ledger row (``frozen``)."""
    audit = getattr(card, "rule_audit", None) or {}
    base = {"forecast_date": frozen["forecast_date"], "subject": frozen["subject"],
            "earnings_date": _report_date(card), "earnings_time": getattr(card, "earnings_time", "") or None,
            "model_version": frozen["model_version"], "run_id": frozen["run_id"], "frozen_at": frozen["frozen_at"]}
    rows = []
    for name in RULES:
        rd = audit.get(name) or {}
        rows.append({**base, "component": name, "score": _num(rd.get("score")), "weight": _num(rd.get("weight")),
                     "coverage": _num(rd.get("coverage")), "available": bool(rd.get("available")),
                     "contribution": _num(rd.get("contribution")), "flags": rd.get("flags"),
                     "reasons": rd.get("reasons"), "metrics": rd.get("metrics")})
    for name, attr in RESULTS.items():
        rows.append({**base, "component": name, "score": _num(getattr(card, attr, None)), "weight": None,
                     "coverage": None, "available": True, "contribution": None, "flags": None, "reasons": None,
                     "metrics": None})
    return rows


def record_rules(cards: list, frozen_rows: list[dict]) -> tuple[str, list[dict]]:
    """``(RECORD_TABLE, rows)``: the rule record of the cards behind ``frozen_rows``, the ledger rows being written.

    ``core.ledger.write_picks`` calls this as its ``extra`` and writes both in one transaction (#2129), so it reads
    nothing from the store: a card the ledger leaves out (report not ahead, a second copy of a ticker) is absent from
    ``frozen_rows`` and gets no record, and the record carries the ledger row's own ``run_id``, ``frozen_at`` and
    ``model_version``. The first card of a ticker that ``picks`` keeps wins, as in the ledger: a copy whose report is
    not ahead is skipped here too, so it cannot take the record of the copy the ledger froze.
    """
    frozen = {r["subject"]: r for r in frozen_rows}
    rows, seen = [], set()
    for card in cards:
        subject = str(getattr(card, "ticker", "") or "").strip().upper()
        if subject not in frozen or subject in seen:
            continue
        day = _report_date(card)
        if day is None or day <= frozen[subject]["forecast_date"]:   # the cards ``picks`` leaves out
            continue
        seen.add(subject)
        rows.extend(record_rows(card, frozen[subject]))
    return RECORD_TABLE, rows


def _session(now) -> date:
    """The session ``freeze_board`` is about to freeze under. ``to_rows`` is called only after its gate passed, so
    the gate has already answered; asking it again is the one way to hand the session to the mapping."""
    session, _why = ledger.session_gate(now)
    return session or date.min
