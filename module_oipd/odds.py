"""What the "Fed & CPI" view of v2's Implied Probability screen reads (#1819): Kalshi's stored contracts on the next two
Fed decisions and the next CPI and core CPI, as the words both screens draw. No provider call, no write, no file.

Kalshi's permission keeps its data on this machine: the rows go to the owner's own screens and nowhere else, so nothing
here logs one, and no answer is kept (the door sends every one ``no-store``).
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone

from revenuechaser.core.calendar import AMS

DASH = "—"
COLUMNS = ("Outcome", "Chance", "Bid", "Ask", "7 days ago", "Volume", "Open interest")
FED = ("KXFEDDECISION", "Fed decision")
INFLATION = (("KXCPIYOY", "CPI, 12 months"), ("KXCPICOREYOY", "Core CPI, 12 months"))
MEETINGS = 2
#: A middle of two prices further apart than this says little about either.
WIDEST_GAP = 0.10
#: The rungs of a ladder that are drawn: a chance in this range, and one more on each side.
DRAWN = (0.03, 0.97)
#: Two reads a day, at most 15 hours apart; one missed read stays under this, two do not.
OLD_AFTER_H = 26
NOTE = ("Prices people pay on Kalshi, not a forecast by this board, and not mixed with the option numbers in the other "
        "views. Chances are not scaled to add up to 100%.")
NO_EVEN = "Even odds: not between two quoted levels"
#: The outcome in the last part of a Fed contract's ticker: a cut, a hold or a hike and its basis points.
_MOVE = re.compile(r"([CH])(\d+)$")


def answer(now: datetime | None = None) -> dict:
    from revenuechaser.rcdata import read
    now = now or datetime.now(timezone.utc)
    rows = read.prediction_odds()
    if not rows:
        return {"ok": True, "read": "Not read yet", "asof": None, "old": True, "note": NOTE, "columns": COLUMNS, "fed": [],
                "inflation": []}
    day = date.fromisoformat(str(rows[0]["snapshot_date"])[:10])
    before = {r["market_ticker"]: r for r in read.prediction_odds(day - timedelta(days=7))}
    read_at = datetime.fromtimestamp(max(r["fetched_at"] for r in rows), timezone.utc)
    ahead = [r for r in rows if r["closes_at"] is not None and r["closes_at"] > now.timestamp()
             and r["market_status"] in (None, "active", "open")]
    series, title = FED
    meetings = [_block(title, sorted(event, key=_by_move), before) for event in _events(ahead, series)[:MEETINGS]]
    return {"ok": True, "read": f"Kalshi · read {_clock(read_at)}", "asof": _clock(read_at),
            "old": now - read_at > timedelta(hours=OLD_AFTER_H), "note": NOTE, "columns": COLUMNS, "fed": meetings or [_none(title)],
            "inflation": [_ladder(name, _events(ahead, s), before) for s, name in INFLATION]}


# ── one contract ────────────────────────────────────────────────────────────────────────────────────────────────

def _quotes(row: dict) -> tuple[float | None, float | None]:
    """Its bid and ask; a bid of 0 and an ask of 1 are what an empty side reads, not a quote."""
    return tuple(p if p is not None and 0 < p < 1 else None for p in (row["yes_bid"], row["yes_ask"]))


def _chance(row: dict | None) -> tuple[float | None, str]:
    """The chance its quotes give, and its words: the middle of both, or the bound that the only side sets."""
    if row is None:
        return None, DASH
    bid, ask = _quotes(row)
    if bid is not None and ask is not None:
        if ask - bid > WIDEST_GAP + 1e-9:        # the prices are floats: ten cents may come out a hair above ten
            return None, DASH
        middle = (bid + ask) / 2
        return middle, "under 1%" if middle < 0.01 else "over 99%" if middle > 0.99 else f"{_whole(round(middle * 100, 6))}%"
    if ask is not None and ask <= 0.10:
        return ask, f"under {_cents(ask)}%"
    if bid is not None and bid >= 0.90:
        return bid, f"over {_cents(bid)}%"
    return None, DASH


def _row(outcome: str, row: dict, before: dict[str, dict]) -> list[str]:
    bid, ask = _quotes(row)
    return [outcome, _chance(row)[1], *(DASH if p is None else f"{_cents(p)}¢" for p in (bid, ask)),
            _chance(before.get(row["market_ticker"]))[1],
            *(DASH if n is None else f"{_whole(n):,}" for n in (row["volume"], row["open_interest"]))]


# ── one event ───────────────────────────────────────────────────────────────────────────────────────────────────

def _events(rows: list[dict], series: str) -> list[list[dict]]:
    """The open contracts of a series, one list an event, the one that closes first ahead."""
    events: dict[str, list[dict]] = {}
    for r in rows:
        if r["series_ticker"] == series:
            events.setdefault(r["event_ticker"], []).append(r)
    return sorted(events.values(), key=lambda event: min(r["closes_at"] for r in event))


def _by_move(row: dict) -> tuple[int, str]:
    """From the largest cut to the largest hike; a ticker that does not say its move goes last."""
    move = _MOVE.search(row["market_ticker"])
    return (int(move[2]) * (-1 if move[1] == "C" else 1) if move else 10**6, row["market_ticker"])


def _block(title: str, event: list[dict], before: dict[str, dict], line: str | None = None) -> dict:
    closes = datetime.fromtimestamp(min(r["closes_at"] for r in event), timezone.utc)
    return {"title": f"{title} · closes {_clock(closes)}", "about": event[0]["event_title"], "line": line,
            "rows": [_row(_outcome(r), r, before) for r in event]}


def _none(title: str) -> dict:
    return {"title": title, "about": None, "line": "No open contract for this release", "rows": []}


def _ladder(title: str, events: list[list[dict]], before: dict[str, dict]) -> dict:
    if not events:
        return _none(title)
    rungs = sorted(events[0], key=lambda r: (r["floor_strike"] is None, r["floor_strike"] or 0.0, r["market_ticker"]))
    chances = [_chance(r)[0] for r in rungs]
    return _block(title, _drawn(rungs, chances), before, _even(rungs, chances))


def _even(rungs: list[dict], chances: list[float | None]) -> str:
    """The two neighbours around one half. No level is worked out between them, and none is named when a chance on
    the wrong side of them says that the ladder does not fall."""
    if any(r["strike_type"] != "greater" for r in rungs):      # another kind of level is not "above X"
        return NO_EVEN
    for i in range(len(rungs) - 1):
        here, up = chances[i], chances[i + 1]
        if here is None or up is None or not here >= 0.5 > up:
            continue
        falls = all(c >= 0.5 for c in chances[:i] if c is not None) and all(c < 0.5 for c in chances[i + 2:] if c is not None)
        levels = rungs[i]["floor_strike"], rungs[i + 1]["floor_strike"]
        if falls and None not in levels:
            return f"Even odds between {_level(levels[0])} and {_level(levels[1])}"
    return NO_EVEN


def _drawn(rungs: list[dict], chances: list[float | None]) -> list[dict]:
    inside = [i for i, c in enumerate(chances) if c is not None and DRAWN[0] <= c <= DRAWN[1]]
    return rungs[max(inside[0] - 1, 0):inside[-1] + 2] if inside else rungs


def _outcome(row: dict) -> str:
    if row["strike_type"] == "greater" and row["floor_strike"] is not None:
        return f"above {_level(row['floor_strike'])}"
    return row["label"] or row["market_ticker"]


# ── words ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _level(x: float) -> str:
    """One decimal as the published figure has, more only when the contract has more."""
    return f"{x:.1f}%" if round(x, 1) == x else f"{x:g}%"


def _whole(n: float) -> int:
    return math.floor(n + 0.5)


def _cents(price: float) -> str:
    return f"{round(price * 100, 1):g}"


def _clock(at: datetime) -> str:
    here = at.astimezone(AMS)
    return f"{here.day} {here:%b %H:%M}"
