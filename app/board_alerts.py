"""avo's board alerts (RC-public #1238 step 17): a message when a name newly meets a condition on a board's own result.

The board jobs call ``after_run`` with the rows they just wrote; nothing here computes a figure or runs on a timer. Three
ops-store keys, as the price alerts (``core/alert_store.py``) keep theirs:

- ``v2_alerts_board``: an alert's id and its JSON; a delete appends a NULL row. A board alert stays on until it is deleted.
- ``v2_alerts_true``: per alert, the names it was true for after the last run. A name true now and not in it is new.
  Saving an alert stores the names true at that moment, so it speaks only of what comes later.
- ``v2_alerts_fired``: the messages, shared with the price alerts. One run gives one message an alert at most.

A run of another scoring version, or with under half the rows of the last one, gives no message: the change would be ours,
not the companies'. A name is not said again for the same alert within ``AGAIN_DAYS``.
"""
from __future__ import annotations

import gzip
import json
import logging
import secrets
import time

from revenuechaser.core import alert_store, settings_store
from revenuechaser.core.alert_store import AlertError, AlreadyThere

logger = logging.getLogger(__name__)

BOARD = "v2_alerts_board"
TRUE = "v2_alerts_true"
BOARD_ALERTS_MAX = 20
AGAIN_DAYS = 7
NAMES_SHOWN = 12
POINTS_MAX = 9
BY = "board job"

#: board -> its name and its conditions, in the words both screens and the messages use.
BOARDS = {
    "module_fundamentals": ("Fundamentals", {"all": "passes all three rules", "rule_of_40": "passes the Rule of 40",
                                             "quality": "passes Quality"}),
    "module_swing_potential": ("Swing Potential", {"minervini": "passes Minervini", "weinstein": "passes Weinstein",
                                                   "qullamaggie": "passes Qullamaggie"}),
    "module_asymmetric_growth": ("Asymmetric Growth", {"strong": "is Strong or Balanced", "points": "has {level} points or more"}),
}


def _holds(board: str, cond: str, level: int | None, row: dict) -> bool:
    if board == "module_asymmetric_growth":
        value, least = (row.get("tier"), 2) if cond == "strong" else (row.get("total_points"), level)
        return isinstance(value, int) and value >= least
    gates = row.get("gates") or {}
    asked = ("rule_of_40", "quality", "momentum") if cond == "all" else (cond,)
    return all((gates.get(g) or {}).get("passed") is True for g in asked)


def _names(alert: dict, rows: list[dict]) -> list[str]:
    """The names the alert is true for, of the one it asks about or of all."""
    return sorted({r["ticker"] for r in rows if r.get("ticker") and alert["ticker"] in ("", r["ticker"])
                   and _holds(alert["board"], alert["cond"], alert["level"], r)})


def _version(board: str) -> str:
    """The version of the board's own scoring: names that change with it are our change."""
    if board == "module_fundamentals":
        from revenuechaser.module_fundamentals.config import SELECTION_VERSION
    elif board == "module_swing_potential":
        from revenuechaser.module_swing_potential.config import SELECTION_VERSION
    else:
        from revenuechaser.module_asymmetric_growth.engine import SELECTION_VERSION
    return SELECTION_VERSION


def _rows(board: str) -> list[dict]:
    """The rows of the board's last run, from the payload file its page reads; [] before the first one."""
    from revenuechaser.app import runners
    from revenuechaser.core.reporting_common import payload_path
    page = {"module_fundamentals": runners.FUNDAMENTALS_LATEST, "module_swing_potential": runners.SWING_LATEST,
            "module_asymmetric_growth": runners.ASYMMETRIC_GROWTH_LATEST}[board]
    try:
        payload = json.loads(gzip.decompress(payload_path(page).read_bytes()))
    except FileNotFoundError:
        return []
    if board == "module_asymmetric_growth":
        from revenuechaser.module_asymmetric_growth.report import payload_cards
        return payload_cards(payload)
    return payload.get("rows") or []


def phrase(alert: dict) -> str:
    return BOARDS[alert["board"]][1][alert["cond"]].format(level=alert["level"])


# ── reads ──
def alerts() -> list[dict]:
    """The live board alerts, newest first. A row this code cannot read is left out."""
    from revenuechaser.rcdata import ops
    out = []
    for alert_id, text in settings_store.fold(ops.setting_changes(BOARD)).items():
        try:
            alert = {**json.loads(text), "id": alert_id}
        except (TypeError, ValueError):
            continue
        if alert.get("board") in BOARDS and alert.get("cond") in BOARDS[alert["board"]][1] and isinstance(alert.get("ticker"), str) \
                and type(alert.get("armed_at")) is int and (alert["cond"] != "points" or type(alert.get("level")) is int):
            out.append({"note": "", "level": None, **alert})
    return sorted(out, key=lambda a: a["armed_at"], reverse=True)


def _states() -> dict[str, dict]:
    from revenuechaser.rcdata import ops
    return {k: json.loads(v) for k, v in settings_store.fold(ops.setting_changes(TRUE)).items()}


def payload() -> dict:
    """The board half of what the Alerts screen draws: the alerts, and what can be asked."""
    states = _states()
    return {"boards": [{**a, "words": phrase(a), "name": BOARDS[a["board"]][0], "true_now": len(states.get(a["id"], {}).get("names", [])),
                        "day": states.get(a["id"], {}).get("day", "")} for a in alerts()],
            "board_options": [{"board": b, "name": name, "conditions": [{"cond": c, "words": w.format(level="N"), "level": "{level}" in w}
                                                                        for c, w in conds.items()]}
                              for b, (name, conds) in BOARDS.items()],
            "points_max": POINTS_MAX}


# ── writes ──
def _keep(alert_id: str, names: list[str], rows: int, version: str, day: str, *, by: str, low: str | None = None) -> None:
    from revenuechaser.rcdata import ops
    state = {"names": names, "rows": rows, "version": version, "day": day, **({"low": low} if low else {})}
    ops.setting_change(TRUE, {alert_id: json.dumps(state, separators=(",", ":"))}, by=by)


def save(board, cond, ticker="", level=None, note="", *, by: str, sure: bool = False) -> dict:
    """Store a new board alert; ``AlertError`` names every broken rule and nothing is written then."""
    from revenuechaser.rcdata import ops
    conds = BOARDS[board][1] if isinstance(board, str) and board in BOARDS else {}
    errors = [] if conds else ["board must be one of " + ", ".join(name for name, _ in BOARDS.values())]
    if conds and not (isinstance(cond, str) and cond in conds):
        errors.append("condition must be one of " + ", ".join(conds))
    if cond != "points":
        level = None
    elif type(level) is not int or not 1 <= level <= POINTS_MAX:
        errors.append(f"points must be a whole number from 1 to {POINTS_MAX}")
    ticker, wrong = alert_store.clean_ticker(ticker) if ticker else ("", None)
    note, bad = alert_store.clean_note(note)
    errors += [e for e in (wrong, bad) if e]
    if errors:
        raise AlertError(errors)
    if ticker and not alert_store._close(ticker)[0]:
        errors.append(f"{ticker} is not a ticker we hold prices for")
    live = alerts()
    if len(live) >= BOARD_ALERTS_MAX:
        errors.append(f"at most {BOARD_ALERTS_MAX} board alerts; delete one first")
    alert = {"board": board, "cond": cond, "ticker": ticker, "level": level, "note": note, "armed_at": int(time.time() * 1000)}
    same = ("board", "cond", "ticker", "level")
    if any(all(a[k] == alert[k] for k in same) for a in live):
        errors.append("this alert is already set")
    rows = _rows(board)
    if not rows:
        errors.append(f"{BOARDS[board][0]} has no result yet, so there is nothing to compare the next one with")
    if errors:
        raise AlertError(errors)
    names = _names(alert, rows)
    if ticker and names and not sure:
        raise AlreadyThere(f"{ticker} {phrase(alert)} already, so a message comes only once it has stopped and starts again")
    alert_id = secrets.token_hex(4)
    # The names first: an alert without them would take the next run as its start.
    _keep(alert_id, names, len(rows), _version(board), "", by=by)
    ops.setting_change(BOARD, {alert_id: json.dumps(alert, separators=(",", ":"), ensure_ascii=False)}, by=by)
    return {**alert, "id": alert_id}


def delete(alert_id, *, by: str) -> bool:
    from revenuechaser.rcdata import ops
    if not any(a["id"] == alert_id for a in alerts()):
        return False
    ops.setting_change(BOARD, {alert_id: None}, by=by)
    ops.setting_change(TRUE, {alert_id: None}, by=by)
    return True


# ── the board jobs ──
def _message(alert: dict, names: list[str], day: str, now: float) -> dict:
    board = BOARDS[alert["board"]][0]
    of = f"Data of {day}" if day else ""
    body = {"at": now, "alert": alert["id"], "board": alert["board"], "tickers": names, "note": alert["note"]}
    if len(names) == 1:
        return {**body, "title": f"{names[0]} {phrase(alert)}", "text": ". ".join(filter(None, [board, of])), "ticker": names[0]}
    more = f" and {len(names) - NAMES_SHOWN} more" if len(names) > NAMES_SHOWN else ""
    return {**body, "title": f"{len(names)} new names in {board}",
            "text": ". ".join(filter(None, [f"Each {phrase(alert)}: {', '.join(names[:NAMES_SHOWN])}{more}", of]))}


def _check(board: str, rows: list[dict], day: str, now: float) -> None:
    mine = [a for a in alerts() if a["board"] == board]
    if not mine or not rows:
        return
    states, version, fired = _states(), _version(board), alert_store.fired()
    for alert in mine:
        names, state = _names(alert, rows), states.get(alert["id"])
        if state is not None and state["version"] == version and len(rows) * 2 < state["rows"] and state.get("low") in (None, day):
            logger.warning("board alerts: %s has %s rows after %s, no message this run", board, len(rows), state["rows"])
            if state.get("low") is None:
                _keep(alert["id"], state["names"], state["rows"], version, state["day"], by=BY, low=day)
            continue
        if state is None or state["version"] != version or len(rows) * 2 < state["rows"]:       # a new start: nothing to compare
            _keep(alert["id"], names, len(rows), version, day, by=BY)
            continue
        said = {t for f in fired if f.get("alert") == alert["id"] and f["at"] > now - AGAIN_DAYS * 86400 for t in f.get("tickers") or ()}
        new = [t for t in names if t not in state["names"] and t not in said]
        if new:     # the message before the names: cut off between the two, the next run finds it among ``said``
            alert_store.record(f"{alert['id']}:{int(now * 1000)}", _message(alert, new, day, now), by=BY)
        if (names, len(rows), day) != (state["names"], state["rows"], state["day"]) or state.get("low"):
            _keep(alert["id"], names, len(rows), version, day, by=BY)


def after_run(board: str, rows: list[dict] | None, asof: str | None) -> None:
    """Called by the board's job once its files are written. A fault here is logged and never fails the job."""
    try:
        _check(board, rows or [], str(asof or "")[:10], time.time())
    except Exception:       # noqa: BLE001 - the board is written; an alert must not turn its job red
        logger.exception("board alerts after %s", board)
