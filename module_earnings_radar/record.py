"""Earnings Radar -> ``earnings_rule_record``: what the board says of every report, once a trading day (avo, 27 Dec 2026:
"Earnings radar da kayit edilsin hergun").

The job ``earnings_record`` runs the board's own pipeline over the stored data in memory and writes only this record: no page, no
provider call, no forecast in the ledger. Of every company of the calendar with a report in the last ``BACK`` or the next
``AHEAD`` sessions it keeps one row a rule, one for each of the card's three results and one ``card`` row with everything the
card shows and has no column for: the names a gate threw out too, scored like the others. ``run`` is the day's one row about the
run itself: the days it read, the build of every store and the gates' counts.

``forecast_date`` is the latest complete New York session. The first run of a session writes it, whole; a later one writes
nothing. A session without a run stays empty: what was known then cannot be read later. A record, not a test: a row whose
``day_state`` is "out" is no forecast, and ``later_inputs`` names every input of a card that is younger than its session. A price that is younger
stops the run.
"""
from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from datetime import date, timedelta

from revenuechaser.core import calendar, config, ledger, rawstore
from revenuechaser.module_earnings_radar import composite
from revenuechaser.module_earnings_radar.pipeline import option_premium
from revenuechaser.rcdata import read, serving

logger = logging.getLogger(__name__)

TABLE = "earnings_rule_record"
#: Reports of the last three complete sessions (a late report's day can still change) and of the next five.
BACK, AHEAD = 3, 5
RULES = ("rule1_drivers", "rule2_guidance", "rule3_financial", "rule4_volatility", "rule5_positioning", "rule6_macro",
         "rule7_accounting", "rule8_sentiment")
RESULTS = {"direction": "direction_score", "volatility_edge": "volatility_edge_score", "confidence": "confidence_score"}
COMPONENTS = (*RULES, *RESULTS, "card")
#: The run's own row stands under this subject; no company has it.
RUN = "_RUN"

#: The card's fields kept in its ``card`` row under their own names.
SHOWN = ("name", "sector", "cluster", "report_time_label", "day_state", "day_note", "eps_estimate", "expected_move_pct", "edge_ratio",
         "edge_median_realized", "edge_note", "bias_label", "final_action", "conviction", "trade_read", "trade_read_reason",
         "suggested_structure", "filter_status", "filter_reasons", "pre_score", "attention_score", "data_completeness",
         "liquidity_label", "stock_volume", "option_volume", "total_open_interest", "market_cap_value", "shown_price", "price_as_of",
         "gex_structure", "gex_spot", "gex_as_of", "gex_call_wall", "gex_put_wall", "gex_gamma_flip", "gex_gamma_magnet",
         "rotation_quadrant", "rotation_basis", "past_1d", "past_1w", "past_2w", "return_4w", "return_since_er", "earn_days",
         "earn_m1_pct", "earn_m2_pct", "earn_m3_pct", "earn_m4_pct", "beat_history", "insider_buys", "agh_points", "agh_accel",
         "agh_owners", "agh_dilution")
#: Of the calendar's row: where the report's day came from.
CALENDAR = ("source", "calendar_date", "report_time", "filed_form", "results_date", "street_mean_est")

_GATES = ("MIN_OPTION_VOLUME", "MIN_TOTAL_OI", "MIN_DOLLAR_OPTION_VOLUME", "MIN_EXPECTED_MOVE_PCT", "MAX_EXPECTED_MOVE_PCT",
          "WATCHLIST_BYPASS", "MAX_DEEP_CHECKS_PER_DAY")
_LOCK = threading.Lock()


def model_version() -> str:
    """The rules' version: the weights, the ranges, the gates and the cuts a card is scored with."""
    return ledger.model_version(composite.SELECTION_VERSION, {
        "RULE_WEIGHTS": dict(config.RULE_WEIGHTS), "DIRECTION_RANGE": list(config.DIRECTION_RANGE),
        "VOLATILITY_EDGE_RANGE": list(config.VOLATILITY_EDGE_RANGE), "GATES": {name: getattr(config, name) for name in _GATES},
        "CUTS": dict(composite.SCORING_CUTS)})


def window(session: date) -> list[date]:
    """The report days one run reads: ``BACK`` complete sessions up to ``session`` and the next ``AHEAD``, oldest first."""
    days = [session]
    while len(days) < BACK:
        days.insert(0, calendar.previous_trading_day(days[0] - timedelta(days=1)))
    for _ in range(AHEAD):
        days.append(calendar.next_trading_day(days[-1]))
    return days


def stands(session: date) -> bool:
    return bool(rawstore.query(f"SELECT 1 AS hit FROM {TABLE} WHERE forecast_date = ? LIMIT 1", [session], db="forecast"))


def _num(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _json(value):
    """``value`` as plain JSON holds it: a date as its text, a NaN as null (it is no JSON)."""
    return json.loads(json.dumps(value, default=str), parse_constant=lambda _: None)


def _day(value) -> str:
    return str(value or "")[:10]


def sources(packet: dict) -> dict[str, str]:
    """The day each input of the card is of, as far as the card's own packet says it."""
    bars, statements, reported = (packet.get(k) or [] for k in ("ohlc_year", "fin_records", "r2_series"))
    option = str(packet.get("options_source") or "")
    return {"price": max((_day(b.get("date")) for b in bars), default=""),
            "options": _day(option.removeprefix("stored ")) if option.startswith("stored ") else "",
            "statement_quarter": max((_day(r.get("fiscal_date")) for r in statements), default=""),
            "reported_quarter": max((_day(r.get("report_date")) for r in reported), default=""),
            "short_interest": _day((packet.get("short_interest") or {}).get("settlement_date"))}


def rows_of(card, base: dict, ids: dict | None = None) -> list[dict]:
    """The ``COMPONENTS`` rows of one card. ``base`` is what every row of the run shares, ``ids`` the company's ``security_id``
    and ``cik``. Raises when the card stands on a price after the session: the day would hold what nobody knew then."""
    audit, packet = card.rule_audit or {}, json.loads(card.raw_packet_json or "{}")
    session = base["forecast_date"].isoformat()
    days = sources(packet)
    if days["price"] > session:
        raise ValueError(f"{card.ticker} has a price of {days['price']}, after the session {session}")
    base = {**base, "subject": card.ticker.strip().upper(), "earnings_date": card.earnings_date,
            "earnings_time": card.earnings_time or None}
    empty = dict.fromkeys(("weight", "coverage", "contribution", "flags", "reasons", "metrics"))
    rows = []
    for name in RULES:
        got = audit.get(name) or {}          # a rule without a result is a row too: it had nothing to say
        rows.append({**base, "component": name, "available": bool(got.get("available")),
                     **{k: _num(got.get(k)) for k in ("score", "weight", "coverage", "contribution")},
                     **{k: _json(got.get(k)) for k in ("flags", "reasons", "metrics")}})
    rows += [{**base, **empty, "component": name, "score": _num(getattr(card, field)), "available": True}
             for name, field in RESULTS.items()]
    event = packet.get("calendar_event") or {}
    shown = {**(ids or {}), **{k: getattr(card, k) for k in SHOWN}, "option_premium": option_premium(packet.get("screener") or {}),
             "calendar": {k: event.get(k) for k in CALENDAR}, "sources": days,
             "later_inputs": sorted(k for k, day in days.items() if day > session)}
    rows.append({**base, **empty, "component": "card", "score": None, "available": True, "metrics": _json(shown)})
    return rows


def identities(tickers) -> dict[str, dict]:
    """``{ticker: {security_id, cik}}``: a ticker can pass to another company, these two cannot. A store that cannot be read
    leaves its one empty: a day lost for good would cost more."""
    def asked(what: str, reader) -> dict:
        try:
            return reader()
        except Exception as exc:  # noqa: BLE001 - the record stands without it, and the log says so
            logger.warning("the record has no %s: %s: %s", what, type(exc).__name__, exc)
            return {}

    securities = asked("security ids", lambda: read.security_ids(tickers))
    ciks = asked("CIKs", lambda: {str(r["ticker"]).upper(): r.get("cik") for r in read.fundamental_companies(tickers)})
    return {t: {"security_id": securities.get(t), "cik": ciks.get(t)} for t in {*securities, *ciks}}


def builds() -> dict[str, str | None]:
    """The build of every market store the run read."""
    return {kind: (serving.live_stamp(kind) or {}).get("build_id") for kind in serving.KINDS}


def commit() -> str:
    """The commit of the code that ran, or "" outside a checkout."""
    try:
        return subprocess.run(["git", "-C", str(config.BASE_DIR), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def stamp(session: date, run_id: str) -> dict:
    """What every row of one run shares."""
    return {"forecast_date": session, "model_version": model_version(), "run_id": run_id, "frozen_at": time.time()}


def rows_of_cards(cards: list, base: dict) -> list[dict]:
    ids = identities([card.ticker for card in cards]) if cards else {}
    return [row for card in cards for row in rows_of(card, base, ids.get(card.ticker.strip().upper()))]


def write(base: dict, rows: list[dict], about: dict) -> int:
    """Write the session's ``rows`` and the run's own row in one transaction. Returns the number of companies; 0 when the
    session stands already."""
    companies = len({row["subject"] for row in rows})
    run = {**base, "subject": RUN, "component": "run", "available": True,
           "metrics": _json({**about, "recorded": companies, "builds": builds(), "commit": commit()}),
           **dict.fromkeys(("earnings_date", "earnings_time", "score", "weight", "coverage", "contribution", "flags", "reasons"))}
    with _LOCK:
        if stands(base["forecast_date"]):
            return 0
        rawstore.atomic(lambda tx: tx.write_rows(TABLE, [*rows, run]), db="forecast")
    return companies
