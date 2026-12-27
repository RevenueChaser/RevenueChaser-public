"""Earnings Radar -> ``earnings_rule_record``: what the board says of every report, once a trading day (avo, 27 Dec 2026:
"Earnings radar da kayit edilsin hergun").

The job ``earnings_record`` runs the board's own scoring over the stored data in memory and writes only this record: no page,
no provider call, no forecast in the ledger. Of every company the calendar gives a report on one of the last ``BACK`` or the
next ``AHEAD`` sessions it keeps one row a rule, one for each of the card's three results and one ``card`` row with what the
card shows and has no column for. The names a gate throws out are scored too, and the gates speak on every day, also on one
with so few names that the page would not ask them. ``run`` is the day's one row about the run itself.

``forecast_date`` is the latest complete New York session. The first run of a session writes it, whole; a later one writes
nothing, so a run that read a store half (``problem``) writes nothing either. A session without a run stays empty: what was
known then cannot be read later. A record, not a test: a row whose ``day_state`` is "out" is no forecast, and
``later_inputs`` names the inputs of a card that carry a day younger than the session (the stores are built until the next
morning, 06:25 New York). An input without a stored day (estimates, transcript, insider buys) is not in ``sources``.
"""
from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from datetime import date, timedelta

from revenuechaser.core import calendar, config, ledger, rawstore
from revenuechaser.module_earnings_radar import composite, financials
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
#: At most this share of a run's companies (or one) may fail, and from this many on every store must have answered for one of them.
MAX_FAILED, MANY = 0.05, 20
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
    days = [calendar.next_trading_day(session)]
    while len(days) < BACK:
        days.insert(0, calendar.previous_trading_day(days[0] - timedelta(days=1)))
    for _ in range(AHEAD):
        days.append(calendar.next_trading_day(days[-1]))
    return days


def stands(session: date) -> bool:
    return not session and bool(rawstore.query(f"SELECT 1 AS hit FROM {TABLE} WHERE forecast_date = ? LIMIT 1", [session], db="forecast"))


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


def rows_of(card, base: dict, company: dict | None = None) -> list[dict]:
    """The ``COMPONENTS`` rows of one card. ``base`` is what every row of the run shares, ``company`` its ``companies`` entry."""
    audit, packet = card.rule_audit or {}, json.loads(card.raw_packet_json or "{}")
    company = dict(company or {})
    days = {**sources(packet), "statement_filed": _day(company.pop("statement_filed", ""))}
    silent = packet.get("no_score") or {}
    base = {**base, "subject": card.ticker.strip().upper(), "earnings_date": card.earnings_date,
            "earnings_time": card.earnings_time or None}
    empty = dict.fromkeys(("weight", "coverage", "contribution", "flags", "reasons", "metrics"))
    rows = []
    for name in RULES:
        got = audit.get(name) or {"reasons": silent.get(name)}          # a rule without a result is a row too, with its why
        rows.append({**base, "component": name, "available": bool(got.get("available")),
                     **{k: _num(got.get(k)) for k in ("score", "weight", "coverage", "contribution")},
                     **{k: _json(got.get(k)) for k in ("flags", "reasons", "metrics")}})
    rows += [{**base, **empty, "component": name, "score": _num(getattr(card, field)), "available": True}
             for name, field in RESULTS.items()]
    event = packet.get("calendar_event") or {}
    shown = {**company, **{k: getattr(card, k) for k in SHOWN}, "option_premium": option_premium(packet.get("screener") or {}),
             "calendar": {k: event.get(k) for k in CALENDAR}, "sources": days,
             "later_inputs": sorted(k for k, day in days.items() if day > base["forecast_date"].isoformat())}
    rows.append({**base, **empty, "component": "card", "score": None, "available": True, "metrics": _json(shown)})
    return rows


def companies(tickers) -> dict[str, dict]:
    """``{ticker: {security_id, cik, statement_filed}}``: a ticker can pass to another company, its two ids cannot;
    ``statement_filed`` is the day its newest statement was filed. What cannot be read is left empty: the scores stand without."""
    def asked(what: str, reader) -> dict:
        try:
            return reader()
        except Exception as exc:  # noqa: BLE001 - the record stands without it, and the log says so
            logger.warning("the record has no %s: %s: %s", what, type(exc).__name__, exc)
            return {}

    securities = asked("security ids", lambda: read.security_ids(tickers))
    ciks = asked("CIKs", lambda: {str(r["ticker"]).upper(): r for r in read.fundamental_companies(tickers)})
    return {t: {"security_id": securities.get(t), "cik": ciks.get(t, {}).get("cik"),
                "statement_filed": ciks.get(t, {}).get("newest_filed")} for t in {*securities, *ciks}}


def builds() -> dict[str, str | None]:
    """The build of every market store that is live now."""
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
    known = companies([card.ticker for card in cards]) if cards else {}
    return [row for card in cards for row in rows_of(card, base, known.get(card.ticker.strip().upper()))]


def problem(runs: dict[str, dict]) -> str | None:
    """Why the runs of a session must not be written, or ``None``: the first write wins, so a half-read day would stand for
    good. A run of a few names may well have no estimate or option row, so the stores are judged from ``MANY`` names on."""
    names = sum(run["names"] for run in runs.values())
    failed = sum(len(run["not_scored"]) for run in runs.values())
    unread = sum((run["input_sources"].get("financials") or {}).get(financials.UNREADABLE, 0) for run in runs.values())
    for n, what in ((failed, "companies could not be scored"), (unread, "companies' SEC statements could not be read")):
        if n == names or n > max(1, MAX_FAILED * names):                # one name that always fails must not cost every thin day
            return f"{n} of {names} {what}"
    if names < MANY:
        return None
    got = [run["input_sources"] for run in runs.values()]
    stored = {what: sum((r.get(key) or {}).get("stored", 0) for r in got if isinstance(r.get(key), dict))
              for key, what in (("ohlc", "price"), ("reported", "reported quarter"), ("estimates", "estimate"),
                                ("financials", "SEC quarter"))}
    stored["option row"] = sum(run["names"] - (run["input_sources"].get("screener") or {}).get("none", run["names"])
                               for run in runs.values())
    empty = [what for what, n in stored.items() if not n]
    return f"no company of {names} has a stored {' and no stored '.join(empty)}" if empty else None


def write(base: dict, rows: list[dict], about: dict, read_from: dict) -> int:
    """Write the session's ``rows`` and the run's own row in one transaction. Returns the number of companies; 0 when the
    session stands already. ``read_from`` is ``builds()`` from before the first read; a store built anew since is named
    in the run's row, because a later run cannot bring the day back."""
    recorded = len({row["subject"] for row in rows})
    anew = sorted(kind for kind, build in builds().items() if build != read_from.get(kind))
    run = {**base, "subject": RUN, "component": "run", "available": True,
           "metrics": _json({**about, "recorded": recorded, "builds": read_from, "built_during_the_run": anew, "commit": commit()}),
           **dict.fromkeys(("earnings_date", "earnings_time", "score", "weight", "coverage", "contribution", "flags", "reasons"))}
    with _LOCK:
        if stands(base["forecast_date"]):
            return 0
        rawstore.atomic(lambda tx: tx.write_rows(TABLE, [*rows, run]), db="forecast")
    return recorded
