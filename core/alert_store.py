"""avo's price alerts (RC-public #1238 step 17; plan: claude-coordinator ``repos/revenuechaser/_V2plan/plans/``
``2026-12-25_0036_claude-a_price-and-board-alerts-plan.md``).

Both halves are rows of the ops store's append-only ``board_setting_change`` table, as the saved views are
(``core/view_store.py``), so no store and no schema is new:

- ``v2_alerts``: the key is the alert's id, ``value_text`` its JSON; a delete appends a NULL row.
- ``v2_alerts_fired``: one row per message: a firing, or "prices are not watched" (``v2/live/alerts.py``). A firing's key is ``<alert id>:<armed_at>``, so the firing and "this alert is now
  off" are one write: an alert is armed while no row carries its key. Arming it again gives it a new ``armed_at``. A
  key written twice (a write that timed out but landed) is one firing: the first row counts. The board alerts
  (``app/board_alerts.py``) write their messages here too.

``save`` is the trust boundary. An alert is data only: it buys nothing and starts no job.
"""
from __future__ import annotations

import json
import re
import secrets
import time
import unicodedata

BOARD = "v2_alerts"
FIRED = "v2_alerts_fired"
OPS = {"above": "at or above", "below": "at or below"}
ARMED_MAX = 30           # each armed ticker holds one of the live feed's 90 lines while New York trades
ALERTS_MAX = 200
NOTE_MAX = 80
PRICE_MAX = 1e7
FIRED_SHOWN = 50
_TICKER = re.compile(r"[A-Z0-9][A-Z0-9-]{0,9}\Z")


class AlertError(ValueError):
    """An alert that broke one or more rules (``.messages`` names each)."""

    def __init__(self, messages: list[str]):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


class AlreadyThere(ValueError):
    """The newest stored close already meets the condition: the alert would fire at once. Saved only when asked again."""


def fire_key(alert: dict) -> str:
    return f"{alert['id']}:{alert['armed_at']}"


def met(op: str, level: float, price: float) -> bool:
    return price >= level if op == "above" else price <= level


def money(price: float) -> str:
    """Two decimals, up to four when the price has them: 150.00, 0.0532."""
    return f"{price:,.2f}" if round(price, 2) == price else f"{price:,.4f}".rstrip("0")     # save() refuses a fifth decimal


def words(alert: dict) -> str:
    return f"{alert['ticker']} {OPS[alert['op']]} {money(alert['price'])}"


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and -1e15 < v < 1e15      # NaN, inf and 10**400 fail


def _readable(alert) -> bool:
    """Whether this code knows the alert; another kind of a later version is not shown and not touched."""
    return (isinstance(alert, dict) and alert.get("kind") == "price" and isinstance(alert.get("ticker"), str)
            and alert.get("op") in list(OPS) and _number(alert.get("price")) and type(alert.get("armed_at")) is int)


# ── reads ──
def fired() -> list[dict]:
    """Every message, oldest first, each key once: ``{key, title, text, at, ...}`` as stored."""
    from revenuechaser.rcdata import ops
    out: dict[str, dict] = {}
    for row in ops.setting_changes(FIRED):
        try:
            body = json.loads(row.get("value_text") or "")
        except ValueError:
            continue
        if isinstance(body, dict) and _number(body.get("at")):
            out.setdefault(row["key"], {**body, "key": row["key"]})
    return list(out.values())


def alerts(firings: list[dict] | None = None) -> list[dict]:
    """The live alerts, newest first, each with ``armed`` and the ``fired`` row that turned it off (or None)."""
    from revenuechaser.core import settings_store
    from revenuechaser.rcdata import ops
    by_key = {f["key"]: f for f in (fired() if firings is None else firings)}
    out = []
    for alert_id, text in settings_store.fold(ops.setting_changes(BOARD)).items():
        try:
            alert = json.loads(text)
        except (TypeError, ValueError):
            continue
        if not _readable(alert):          # left out, never an error for the rest
            continue
        alert["id"] = alert_id
        off = by_key.get(fire_key(alert))
        out.append({**alert, "armed": off is None, "fired": off})
    return sorted(out, key=lambda a: a["armed_at"], reverse=True)


def newest(firings: list[dict]) -> list[dict]:
    return sorted(firings, key=lambda f: f["at"], reverse=True)[:FIRED_SHOWN]


def payload() -> dict:
    """What the Alerts screen draws."""
    firings = fired()
    live = alerts(firings)
    return {"alerts": live, "fired": newest(firings),
            "armed": sum(a["armed"] for a in live), "armed_max": ARMED_MAX}


# ── writes ──
def clean_ticker(ticker) -> tuple[str, str | None]:
    """The ticker in our spelling, and what is wrong with it."""
    ticker = ticker.strip().upper().replace(".", "-") if isinstance(ticker, str) else ""
    return ticker, None if _TICKER.match(ticker) else "ticker must be a symbol such as NVDA or BRK-B"


def clean_note(note) -> tuple[str, str | None]:
    note = unicodedata.normalize("NFC", note).strip() if isinstance(note, str) else None
    if note is None or len(note) > NOTE_MAX or any(unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp") for c in note):
        return "", f"note must be one line of at most {NOTE_MAX} characters"
    return note, None


def _close(ticker: str) -> tuple[bool, float | None, str]:
    """Whether the spine knows ``ticker``, its newest stored close and that close's day."""
    from revenuechaser.core import spine_reads
    from revenuechaser.rcdata import read
    row = spine_reads.latest_market([ticker]).get(ticker) or {}
    known = bool(row) or bool(read.identity([ticker]))
    return known, row.get("price"), str(row.get("price_session") or "")[:10]


def _ask_if_met(alert: dict, close: float | None, day: str, sure: bool) -> None:
    if close is not None and not sure and met(alert["op"], alert["price"], close):
        raise AlreadyThere(f"{alert['ticker']} closed at {money(close)}{f' on {day}' if day else ''}, "
                           f"so \"{words(alert)}\" is already true and would fire at the next price")


def _put(alert: dict, by: str) -> dict:
    from revenuechaser.rcdata import ops
    body = {k: v for k, v in alert.items() if k not in ("id", "armed", "fired")}
    ops.setting_change(BOARD, {alert["id"]: json.dumps(body, separators=(",", ":"), ensure_ascii=False)}, by=by)
    return alert


def _room(live: list[dict]) -> list[str]:
    # shortcut: checked before the insert, outside its transaction, as view_store's cap is; one person saves by hand.
    full = sum(a["armed"] for a in live) >= ARMED_MAX
    return [f"at most {ARMED_MAX} alerts armed at once; delete one first"] if full else []


def save(ticker, op, price, note="", *, by: str, sure: bool = False) -> dict:
    """Store a new armed price alert. ``AlertError`` names every broken rule; nothing is written then."""
    ticker, wrong = clean_ticker(ticker)
    errors = [wrong] if wrong else []
    if not isinstance(op, str) or op not in OPS:
        errors.append("op must be above or below")
    if not _number(price) or not 0 < price <= PRICE_MAX or round(price, 4) != price:
        errors.append("price must be a number above 0 with at most 4 decimals")
    note, bad = clean_note(note)
    if bad:
        errors.append(bad)
    if errors:
        raise AlertError(errors)
    known, close, day = _close(ticker)
    live = alerts()
    errors = _room(live)
    if not known:
        errors.append(f"{ticker} is not a ticker we hold prices for")
    if len(live) >= ALERTS_MAX:
        errors.append(f"at most {ALERTS_MAX} alerts; delete one first")
    if any(a["armed"] and (a["ticker"], a["op"], a["price"]) == (ticker, op, float(price)) for a in live):
        errors.append("this alert is already set")
    if errors:
        raise AlertError(errors)
    alert = {"id": secrets.token_hex(4), "kind": "price", "ticker": ticker, "op": op, "price": float(price), "note": note,
             "armed_at": int(time.time() * 1000)}
    _ask_if_met(alert, close, day, sure)
    return _put(alert, by)


def arm(alert_id, *, by: str, sure: bool = False) -> dict | None:
    """Arm a fired alert again; None when no live alert has that id. One that is armed already stays as it is."""
    live = alerts()
    alert = next((a for a in live if a["id"] == alert_id), None)
    if alert is None or alert["armed"]:
        return alert
    if errors := _room(live):
        raise AlertError(errors)
    _, close, day = _close(alert["ticker"])
    _ask_if_met(alert, close, day, sure)
    return _put({**alert, "armed_at": max(int(time.time() * 1000), alert["armed_at"] + 1)}, by)


def delete(alert_id, *, by: str) -> bool:
    """Append a NULL row for the alert; False when no live alert has that id (nothing written)."""
    from revenuechaser.rcdata import ops
    if not any(a["id"] == alert_id for a in alerts()):
        return False
    ops.setting_change(BOARD, {alert_id: None}, by=by)
    return True


def record(key: str, body: dict, *, by: str) -> None:
    """Record one message, ``{title, text, at, ...}``. Under an alert's ``fire_key`` this one row also turns it off."""
    from revenuechaser.rcdata import ops
    ops.setting_change(FIRED, {key: json.dumps(body, separators=(",", ":"), ensure_ascii=False)}, by=by)
