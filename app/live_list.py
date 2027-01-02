"""One list of companies out of what is stored: the answer v2 draws with a single screen on the web and on the phone
(``v2/web/src/lists/``, ``ui/Lists.kt``). "On several boards" (``on_boards.py``, #3544) and the Volatility list
(``volatility_list.py``, #3545) are made with it.

A row is ``{"t", "name", "etf", "cells", "words"}``: ``cells`` carry what a column sorts and a pick tests by, ``words`` what is
drawn, so that neither client formats a figure. A pick is a row of choices, each with a ``test``: ``{"key", "min", "max"}``
over ``cells``, and ``none`` True where a row without the figure stays in.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import calendar, spine_reads
from revenuechaser.rcdata import read

MISSING = "\u2014"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def column(key: str, label: str, **more) -> dict:
    """A ``ColumnSpec`` of ``v2/web/src/board/envelope.ts``."""
    return {"key": key, "label": label, "kind": "text", **more}


def choice(key: str, label: str, test: dict | None = None) -> dict:
    return {"key": key, "label": label, "test": test}


def money(value: float | None) -> str:
    if value is None:
        return MISSING
    for size, mark in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(value) >= size:
            scaled = value / size
            return f"${scaled:.0f}{mark}" if abs(scaled) >= 100 else f"${scaled:.1f}{mark}"
    return f"${value:,.0f}"


def day_words(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]}"


def who(tickers) -> dict[str, dict]:
    """``{ticker: {"name", "etf", "cap", "report"}}``: the company's own name and market cap (every share class together, as the
    ticker page has it) and its next report day."""
    names = sorted(set(tickers))
    if not names:
        return {}
    funds = {r["ticker"]: r.get("name") for r in read.etf_names(names)}
    known = {r["ticker"]: r.get("name") for r in read.identity(names)}
    market, reports = spine_reads.latest_market(names), spine_reads.next_earnings()
    out = {}
    for t in names:
        row = market.get(t) or {}
        caps = ("market_cap",) if t in funds else ("issuer_market_cap", "market_cap")
        out[t] = {"name": known.get(t) or funds.get(t), "etf": t in funds,
                  "cap": next((row[k] for k in caps if row.get(k) is not None), None), "report": None if t in funds else reports.get(t)}
    return out


def row(ticker: str, about: dict, cells: dict, words: dict) -> dict:
    """One row: the board's own ``cells`` and ``words``, the market cap and the days until the next report."""
    day, cap = about["report"], about["cap"]
    left = None if day is None else (day - calendar.today_ny()).days
    until = None if left is None else "today" if left == 0 else "tomorrow" if left == 1 else f"in {left} days"
    return {"t": ticker, "name": about["name"], "etf": about["etf"],
            "cells": {"t": ticker, **cells, "cap": cap, "report": left, "until": until},
            "words": {**words, "cap": money(cap), "report": MISSING if day is None else day_words(day)}}


#: The last two columns of every list.
TAIL = ({"key": "cap", "label": "Market cap", "kind": "number"},
        {"key": "report", "label": "Next report", "kind": "number", "detailKey": "until"})


def files(*kinds: str) -> tuple:
    """Which build of each market file is live, for the key an answer is kept under."""
    return (calendar.today_ny().isoformat(), *(spine_reads._file_key(kind) for kind in kinds))
