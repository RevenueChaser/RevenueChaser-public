"""The risk-on / risk-off score of the Welcome board's v2 parts (RC-public #1820, step 6).

avo, 22 Dec 2026 (card answer "A: Ekle"): one 0-100 number beside the VIX panel, with the rows it is made of.

- Five inputs, equal weight (``risk_rules_v1.yaml``): the S&P 500 against its 200-day average, the VIX, the
  high-yield spread, AUD/JPY's 20-session change and the copper/gold ratio's 20-session change.
- An input's value is the percentile rank of its reading among its own last 252 readings, turned round for the VIX and
  the spread, so 100 is always the most risk-on. The score is the weighted mean, rounded.
- All five are read on **one** day, the newest every input has: an input a day behind sets the day, never a mix.
- An input that is missing, short of the window or older than the need's own ``max_lag`` withholds the score
  (``DEGRADED``, no number); the rows still show what is held. As in ``stress.py``: no silent fallback.

A description of the last year, not a signal: three of the five inputs are faces of equity risk. Store-only: the rows
come from the market serving file through the need. ``build._risk`` logs each day's score as it was first computed.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from revenuechaser.core import calendar as mcal
from revenuechaser.rcdata import needs

from . import stress

logger = logging.getLogger(__name__)

NEED = "market.risk_score"
RULES_FILE = Path(__file__).with_name("risk_rules_v1.yaml")
#: Calendar days read back: 200 + 252 sessions for the oldest rank, 20 more for the line, and a margin.
LOOKBACK_DAYS = 760
LINE_DAYS = 20


def rules() -> dict:
    """The versioned rules (JSON-form YAML, as ``stress.rules``)."""
    return json.loads(RULES_FILE.read_text(encoding="utf-8"))


def _closes(rows: list[dict]) -> dict[str, pd.Series]:
    """``{series id: closes by day}`` on New York trading days only, the newest fetch of a day winning.

    Yahoo's currency history can carry Sunday bars and FRED prints on some exchange holidays; either would shift a
    20-session change.
    """
    held: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: float(r.get("fetched_at") or 0.0)):
        value = r.get("close") if r.get("close") is not None else r.get("value")
        day = r["obs_date"] if isinstance(r["obs_date"], date) else date.fromisoformat(str(r["obs_date"])[:10])
        if value is not None and float(value) > 0 and mcal.is_trading_day(day):
            held.setdefault(r["series_id"], {})[day] = float(value)
    return {k: pd.Series(v).sort_index() for k, v in held.items()}


def _reading(item: dict, closes: dict[str, pd.Series], rule: dict) -> pd.Series:
    """The input's reading per day; empty when one of its series has no row."""
    held = [closes.get(s) for s in item["series"]]
    if any(s is None for s in held):
        return pd.Series(dtype=float)
    level = held[0] if len(held) == 1 else (held[0] / held[1]).dropna()
    if item["reading"] == "trend":
        n = rule["trend_sessions"]
        return (level / level.rolling(n, min_periods=n).mean() - 1).dropna()
    if item["reading"] == "change":
        return (level / level.shift(rule["change_sessions"]) - 1).dropna()
    return level


def _percentile(reading: pd.Series, item: dict, rule: dict) -> pd.Series:
    """0-100 per day, 100 the most risk-on. A window with too many missing sessions gives no value for its day."""
    n = rule["rank_sessions"]
    if len(reading) < n:
        return pd.Series(dtype=float)
    pct = 100 * reading.rolling(n, min_periods=n).rank(pct=True)
    days = list(reading.index)
    sessions = [d.date() for d in pd.bdate_range(days[0], days[-1]) if mcal.is_trading_day(d.date())]
    at = {d: i for i, d in enumerate(sessions)}
    for i in range(n - 1, len(days)):
        if at[days[i]] - at[days[i - n + 1]] >= rule["rank_span_sessions"]:
            pct.iloc[i] = float("nan")
    pct = pct.dropna()
    return pct if item["risk_on_when"] == "high" else 100 - pct


def _signed(value: float, digits: int = 1) -> str:
    text = f"{abs(value):.{digits}f}"
    return text if float(text) == 0 else ("+" if value > 0 else "−") + text


def _words(item: dict, value: float, rule: dict) -> str:
    """The reading as a reader sees it, written once here for the web and the phone."""
    if item["reading"] == "trend":
        return f"{_signed(100 * value)}% vs {rule['trend_sessions']}-day average"
    if item["reading"] == "change":
        return f"{_signed(100 * value)}% over {rule['change_sessions']} sessions"
    return f"{value:.2f}%" if item["reading"] == "spread" else f"{value:.1f}"


def _fresh(day: date, reference: date) -> bool:
    spec = needs.NEEDS[NEED]
    try:
        return needs.lag_in(spec.max_lag_unit, day, reference) <= spec.max_lag
    except ValueError:      # a day outside the calendar's holiday table: the lag cannot be counted, so stale
        return False


def risk_part(rows: list[dict], reference: date, rule: dict | None = None) -> dict | None:
    """The score's part from the need's rows, judged against ``reference``; ``None`` when no row is stored at all."""
    rule = rule or rules()
    if not rows:
        return None
    closes = _closes(rows)
    readings = [_reading(i, closes, rule) for i in rule["inputs"]]
    ranks = [_percentile(r, i, rule) for r, i in zip(readings, rule["inputs"])]
    common = pd.concat(ranks, axis=1, join="inner").sort_index()
    # An old common day is no day: each row then shows its own newest reading, not every input's value of that day.
    day = common.index[-1] if len(common) and _fresh(common.index[-1], reference) else None
    items, reasons = [], []
    for item, reading, rank in zip(rule["inputs"], readings, ranks):
        at = day if day is not None else (reading.index[-1] if len(reading) else None)
        stale = not len(rank) or not _fresh(rank.index[-1], reference)
        items.append({"input": item["input"], "label": item["label"], "source": item["source"],
                      "what": None if at is None else _words(item, float(reading[at]), rule),
                      "reading": None if at is None else round(float(reading[at]), 6),
                      "value": round(float(rank[at]), 1) if at is not None and at in rank.index else None,
                      "as_of": None if at is None else at.isoformat(), "stale": stale})
        if any(s not in closes for s in item["series"]):
            reasons.append(f"{item['label']}: no rows")
        elif len(reading) < rule["rank_sessions"]:
            reasons.append(f"{item['label']}: fewer than {rule['rank_sessions']} sessions held")
        elif not _fresh(reading.index[-1], reference):
            reasons.append(f"{item['label']}: newest value {reading.index[-1].isoformat()}")
        elif stale:
            reasons.append(f"{item['label']}: sessions missing in its {rule['rank_sessions']}-session window")
    if not reasons and day is None:
        reasons.append("no recent day has all five inputs")
    line = (common * [i["weight"] for i in rule["inputs"]]).sum(axis=1).iloc[-LINE_DAYS:]
    composite = None if reasons else round(float(line.iloc[-1]))
    dated = [i["as_of"] for i in items if i["as_of"]]
    return {"as_of": min(dated) if dated else None, "reference": reference.isoformat(),
            "source": "market store (Cboe, FRED, Yahoo)", "rules_version": rule["version"],
            "window_sessions": rule["rank_sessions"], "composite": composite,
            "regime": stress.regime(composite, rule), "degraded_reasons": reasons, "regimes": rule["regimes"],
            "inputs": items, "line": [] if reasons else [round(float(v), 1) for v in line],
            "note": "Each input ranked against its own last 252 sessions (about one year). "
                    "A description, not a signal: three of the five are equity risk."}


def part(day: date) -> dict | None:
    """The score's part for ``day`` (New York). An unreadable need or a failed calculation is no part, so the Welcome
    job goes on without the score."""
    try:
        ans = needs.ask(NEED, as_of=day, start=day - timedelta(days=LOOKBACK_DAYS), end=day)
        return risk_part(ans.rows, ans.freshness.get("reference") or day)
    except Exception:  # noqa: BLE001 - the score not answering must not stop the other parts
        logger.warning("welcome risk score: no part from %s", NEED, exc_info=True)
        return None
