"""avo's board alerts (RC-public #1238 step 17): a message when a name newly meets a condition on a board's own result.

The board jobs call ``after_run`` with the rows a Fetch just wrote; nothing here computes a figure or runs on a timer.
Three ops-store keys, as the price alerts (``core/alert_store.py``) keep theirs:

- ``v2_alerts_board``: an alert's id and its JSON; a delete appends a NULL row. A board alert stays on until it is deleted.
- ``v2_alerts_true``: per alert, the names it was true for after the last Fetch, and per board (``run:<board>``) what that
  Fetch was. A name true now and not among them is new. Saving an alert stores the names true at that moment, so it
  speaks only of what comes later.
- ``v2_alerts_fired``: the messages, shared with the price alerts. One Fetch gives one message an alert at most.

A Fetch gives no message when the change may be ours and not the companies': it was scored by other rules (the version
or a saved threshold), or it judged under half or over twice as many names as the one before. A name is not said again
for the same alert within ``AGAIN_DAYS``; one that lacked its figures for longer than that is said once more.

The insiders' and the Congress members' trades (``FILINGS``, #3256) are no board's result but filings, so there every filing
is news, not only a name's first: ``after_ownership_build`` runs once the ownership build has ended well (``core/automations.py``
``run_task``). A trade filed on or after the day the alert was set is said once: a message carries the keys of its trades
(``filed``; Congress: of its reports), so one that leaves the store for a build and comes back is known. ``filings:<condition>`` in ``v2_alerts_true``
keeps the tickers of the last ``FILED_DAYS`` days, for the screen only.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import secrets
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from functools import cache

from revenuechaser.core import alert_store, settings_store
from revenuechaser.core.alert_store import AlertError, AlreadyThere

logger = logging.getLogger(__name__)

BOARD = "v2_alerts_board"
TRUE = "v2_alerts_true"
BOARD_ALERTS_MAX = 20
AGAIN_DAYS = 7
NAMES_SHOWN = 12
POINTS_MAX = 8        # what the default rules can reach (#2252 F5)
BY = "board job"

FILINGS = "filings"           # not a board of the menu: the trades insiders and members of Congress report
FILED_DAYS = 14               # longer than any stretch of days without a build so far, and short enough to be news
INSIDER_LEAST = 500_000

#: board -> its name and its conditions, in the words both screens and the messages use.
BOARDS = {
    "module_fundamentals": ("Fundamentals", {"all": "passes all three rules", "rule_of_40": "passes the Rule of 40",
                                             "quality": "passes Quality"}),
    "module_swing_potential": ("Swing Potential", {"minervini": "passes Minervini", "weinstein": "passes Weinstein",
                                                   "qullamaggie": "passes Qullamaggie"}),
    "module_asymmetric_growth": ("Asymmetric Growth", {"strong": "is Strong or Balanced", "points": "has {level} points or more"}),
    FILINGS: ("Insiders and Congress", {"insider_buy": f"has a new insider buy of ${INSIDER_LEAST // 1000}K or more",
                                        "insider_sale": f"has a new insider sale of ${INSIDER_LEAST // 1000}K or more, no 10b5-1 plan",
                                        "congress": "has a new Congress trade"}),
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


def _version(board: str, payload: dict) -> str:
    """The rules that scored ``payload``: the board's version and its saved thresholds, as its forecast freeze names them."""
    if board == "module_fundamentals":
        from revenuechaser.module_fundamentals import freeze
        return freeze.model_version(payload.get("setting_overrides"))
    if board == "module_swing_potential":
        from revenuechaser.module_swing_potential import freeze
        return freeze.model_version(payload)
    from revenuechaser.module_asymmetric_growth import freeze
    return freeze.model_version()


def _judged(payload: dict) -> int | None:
    """How many names the Fetch had figures for: its universe less every drop that is not by design. None without a funnel."""
    steps = payload.get("funnel_steps") or []
    start = sum(s["count"] for s in steps if s["kind"] == "start")
    return start - sum(s["count"] for s in steps if s["kind"] == "drop" and not s.get("by_design")) if start else None


def _rows(board: str) -> list[dict]:
    """The rows of the board's last run, from the payload file its page reads; [] before the first one."""
    from revenuechaser.app import runners
    from revenuechaser.core.reporting_common import payload_path
    page = {"module_fundamentals": runners.FUNDAMENTALS_LATEST, "module_swing_potential": runners.SWING_LATEST,
            "module_asymmetric_growth": runners.ASYMMETRIC_GROWTH_LATEST}[board]
    try:
        payload = json.loads(gzip.decompress(payload_path(page).read_bytes()))
    except (OSError, ValueError):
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
    out = {}
    for key, text in settings_store.fold(ops.setting_changes(TRUE)).items():
        try:
            out[key] = json.loads(text)
        except (TypeError, ValueError):
            continue
    return out


def _keep(states: dict[str, dict], *, by: str) -> None:
    from revenuechaser.rcdata import ops
    ops.setting_change(TRUE, {k: json.dumps(v, separators=(",", ":")) for k, v in states.items()}, by=by)


def _true_now(alert: dict, states: dict[str, dict]) -> int:
    """How many tickers the alert was true for the last time it was checked."""
    if alert["board"] != FILINGS:
        return len(states.get(alert["id"], {}).get("names", []))
    of = states.get(f"{FILINGS}:{alert['cond']}", {}).get("names", [])          # a company with two share classes is "GOOG GOOGL"
    return sum(alert["ticker"] in ("", *name.split()) for name in of)


def payload() -> dict:
    """The board half of what the Alerts screen draws: the alerts, and what can be asked."""
    states = _states()
    return {"boards": [{**a, "words": phrase(a), "name": BOARDS[a["board"]][0], "true_now": _true_now(a, states),
                        "day": states.get(f"run:{a['board']}", {}).get("day", "")} for a in alerts()],
            "board_options": [{"board": b, "name": name, "conditions": [{"cond": c, "words": w.format(level="N"), "level": "{level}" in w}
                                                                        for c, w in conds.items()]}
                              for b, (name, conds) in BOARDS.items()],
            "points_max": POINTS_MAX}


def _kept(ticker: str) -> bool:
    """Whether ``ownership.insider_trades_filed`` looks at the company of ``ticker``."""
    from revenuechaser.rcdata import read
    return bool({r["ticker"] for r in read.my_universe()} & {ticker, *read.company_tickers(ticker)})


# ── writes ──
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
    elif ticker and board == FILINGS and cond != "congress" and not _kept(ticker):
        errors.append(f"{ticker} is not a company whose insider trades are checked")
    live = alerts()
    if len(live) >= BOARD_ALERTS_MAX:
        errors.append(f"at most {BOARD_ALERTS_MAX} board alerts; delete one first")
    alert = {"board": board, "cond": cond, "ticker": ticker, "level": level, "note": note, "armed_at": int(time.time() * 1000)}
    same = ("board", "cond", "ticker", "level")
    if any(all(a[k] == alert[k] for k in same) for a in live):
        errors.append("this alert is already set")
    rows = _rows(board) if board != FILINGS else []
    if not rows and board != FILINGS:
        errors.append(f"{BOARDS[board][0]} has no result yet, so there is nothing to compare the next one with")
    if errors:
        raise AlertError(errors)
    names = _names(alert, rows)        # none for filings: what is told is what is filed from today on
    if ticker and names and not sure:
        raise AlreadyThere(f"{ticker} {phrase(alert)} already, so a message comes only once it has stopped and starts again")
    alert_id = secrets.token_hex(4)
    # The names first: an alert without them would take the next run as its start.
    if board != FILINGS:
        _keep({alert_id: {"names": names}}, by=by)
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
def _message(alert: dict, names: list[str], day: str, now: float, words: dict[str, str] | None = None, rest: str = "") -> dict:
    """One message for all of ``names``; for the filings ``words`` says what each did, and ``rest`` where the ones cut off are."""
    board = BOARDS[alert["board"]][0]
    of = f"Data of {day}" if day else ""
    body = {"at": now, "alert": alert["id"], "board": alert["board"], "tickers": names, "note": alert["note"]}
    if len(names) == 1:
        return {**body, "title": f"{names[0]} {phrase(alert)}", "text": ". ".join(filter(None, [board, (words or {}).get(names[0]), of])), "ticker": names[0]}
    more = f" and {len(names) - NAMES_SHOWN} more{rest}" if len(names) > NAMES_SHOWN else ""
    each = [f"{n} ({words[n]})" if words else n for n in names[:NAMES_SHOWN]]
    return {**body, "title": f"{len(names)} {'' if words else 'new '}tickers in {board}",
            "text": ". ".join(filter(None, [f"Each {phrase(alert)}: {', '.join(each)}{more}", of]))}


def _compared(last: dict | None, run: dict) -> str:
    """How ``run`` stands to the board's ``last`` Fetch: ``same`` compares, ``thin`` waits for the next day's before it is
    believed, ``new`` only sets the names to compare with. Without a last one an alert's names are the board's own."""
    if last is None:
        return "same"
    if last.get("version") != run["version"]:
        return "new"
    before, now = last.get("judged"), run["judged"]
    if not before or not now or before <= now * 2 and now <= before * 2:
        return "same"
    return "thin" if now < before and last.get("low") in (None, run["day"]) else "new"


def _check(board: str, payload: dict, rows: list[dict], day: str, now: float) -> None:
    states, key = _states(), f"run:{board}"
    last, run = states.get(key), {"version": _version(board, payload), "judged": _judged(payload), "day": day}
    how = _compared(last, run)
    if how != "same":
        logger.warning("board alerts: %s is a %s run (%s after %s), no message", board, how, run, last)
    if how == "thin":
        return _keep({key: {**last, "low": day or "?"}}, by=BY)
    fired, keep = alert_store.fired(), {key: run}
    for alert in alerts():
        if alert["board"] != board:
            continue
        names, before = _names(alert, rows), states.get(alert["id"])
        keep[alert["id"]] = {"names": names}
        if how == "new" or before is None:
            continue
        said = {t for f in fired if f.get("alert") == alert["id"] and f["at"] > now - AGAIN_DAYS * 86400 for t in f.get("tickers") or ()}
        if new := [t for t in names if t not in before["names"] and t not in said]:
            alert_store.record(f"{alert['id']}:{int(now * 1000)}", _message(alert, new, day, now), by=BY)
    # The messages before the names: cut off between the two, the next Fetch finds them among ``said``.
    if changed := {k: v for k, v in keep.items() if states.get(k) != v}:
        _keep(changed, by=BY)


def after_run(board: str, payload: dict, rows: list[dict] | None, asof: str | None) -> None:
    """Called by the board's job after a Fetch, once its files are written: ``payload`` is the scan's result, ``rows`` the
    board's own rows. A Refresh scores nothing, so it does not call. A fault here is logged and never fails the job."""
    if not rows or (payload.get("summary") or {}).get("spy_missing"):     # without SPY's bars nothing relative to it was judged
        return
    try:
        _check(board, payload, rows, str(asof or "")[:10], time.time())
    except Exception:       # noqa: BLE001 - the board is written; an alert must not turn its job red
        logger.exception("board alerts after %s", board)


# ── the filings ──
def _filed(cond: str, today: date, insiders: Callable[[], list[dict]]) -> list[dict]:
    """The trades of the last ``FILED_DAYS`` days that ``cond`` counts, the largest first: ``ticker``, all the ``tickers`` of
    its company, the day it was ``filed``, its ``size`` in dollars, its ``words``, and the ``key`` a message remembers it by."""
    from revenuechaser.core import ownership
    out = []

    def add(key: tuple, ticker: str, tickers: list[str], filed: str, size: float, words: str) -> None:
        out.append({"key": hashlib.blake2s(repr(key).encode(), digest_size=8).hexdigest(), "ticker": ticker, "tickers": tickers,
                    "filed": filed, "size": size, "words": words})

    if cond == "congress":
        from revenuechaser.module_sec_13f import report
        rows = ownership.congress_reports()        # a year of them: a trade a second report repeats is not news
        if rows is None:
            raise RuntimeError("the Congress reports could not be read")
        least = {report._band(r["amount_min"], r["amount_max"], r["amount_range"]): r["amount_min"] or 0.0 for r in rows}
        since = (today - timedelta(days=FILED_DAYS)).isoformat()
        for t in report.congress_view(rows)["rows"]:
            if t["filed"] >= since:            # by report, for one can hold hundreds of trades
                add((t["url"] or (t["member"], t["office"], t["filed"]),), t["ticker"], [t["ticker"]], t["filed"], least[t["amount"]],
                    f"{t['member'] or 'Name not given'}, {t['type'] or t['type_raw'] or 'trade'} {t['amount']}")
    else:
        side = cond.removeprefix("insider_")
        for t in insiders():
            if t["side"] == side and not (side == "sale" and "10b5-1 plan" in t["notes"]):
                # The company, not the ticker: that is the share class with the most filings, another one some nights later.
                # Nor the notes: a correction can name the share class or tick the plan box.
                add((t["cik"], t["day"], t["name"]), t["ticker"], t["tickers"], t["filed"], t["value"], f"{t['name']}, {side} ${t['value']:,.0f}")
    return sorted(out, key=lambda t: (-t["size"], t["ticker"]))


def after_ownership_build() -> None:
    """Called once the ownership build has ended well. A condition nobody set an alert on is not read; a fault in one is
    logged and leaves the others their turn, and its trades are news again at the next build."""
    from revenuechaser.core import calendar, ownership
    today, now, states, fired = calendar.today_ny(), time.time(), _states(), alert_store.fired()
    live = [a for a in alerts() if a["board"] == FILINGS]

    @cache                                      # buys and sales are one read
    def insiders() -> list[dict]:
        return ownership.insider_trades_filed(today - timedelta(days=FILED_DAYS), INSIDER_LEAST, today)
    for cond in sorted({a["cond"] for a in live}):
        key = f"{FILINGS}:{cond}"
        try:
            filed = _filed(cond, today, insiders)
            for alert in live:
                if alert["cond"] != cond:
                    continue
                armed = datetime.fromtimestamp(alert["armed_at"] / 1000, calendar.NY).date().isoformat()
                said = {k for f in fired if f.get("alert") == alert["id"] for k in f.get("filed") or ()}
                news = [t for t in filed if t["key"] not in said and t["filed"] >= armed and alert["ticker"] in ("", *t["tickers"])]
                if not news:
                    continue
                told: dict[str, list[str]] = {}
                for t in news:
                    told.setdefault(t["ticker"], []).append(t["words"])
                words = {t: w[0] + (f" and {len(w) - 1} more" if len(w) > 1 else "") for t, w in told.items()}
                body = _message(alert, list(told), today.isoformat(), now, words, ", all on SEC 13F's Congress tab" if cond == "congress" else "")
                # Every open screen asks for the messages again and again, so this one carries no more names than it shows.
                alert_store.record(f"{alert['id']}:{int(now * 1000)}",
                                   {**body, "tickers": body["tickers"][:NAMES_SHOWN], "filed": sorted({t["key"] for t in news})}, by=BY)
            state = {key: {"names": sorted({" ".join(t["tickers"]) for t in filed})}, f"run:{FILINGS}": {"day": today.isoformat()}}
            if changed := {k: v for k, v in state.items() if states.get(k) != v}:
                _keep(changed, by=BY)
        except Exception:       # noqa: BLE001 - the other conditions still have their turn
            logger.exception("board alerts: %s", key)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    after_ownership_build()
