"""Invented prices and reports for "Moves around earnings" (C47): what the stores would answer for one company, and v2's sample
of the panel's answers.

No company, price or figure here is real. ``python -m revenuechaser.module_earnings_radar.tests.around_rows`` writes
``v2/web/src/earnings/around.sample.json``; a test fails while the checked-in file differs.
"""
from __future__ import annotations

import json
import sys
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pandas as pd

from revenuechaser.core import calendar, prices, rotation_reference
from revenuechaser.module_earnings_radar import around
from revenuechaser.rcdata import read

SAMPLE = Path(__file__).resolve().parents[2] / "v2/web/src/earnings/around.sample.json"
TODAY = date(2026, 12, 24)
TICKER, FUND, SECTOR_FUND = "ZQAA", "ZQIND", "ZQSEC"
SECURITY = "999999:01"
CARD = {"day": "2026-12-24", "session": "AM", "implied": 6.4}
#: Report day, EPS, expected EPS and the first session's move; newest first, all after the close.
REPORTS = [("2026-10-22", 1.40, 1.31, 0.05), ("2026-07-23", 1.22, 1.25, -0.04), ("2026-04-23", 1.18, 1.10, 0.08), ("2026-01-22", 1.05, 1.01, -0.03),
           ("2025-10-23", 0.98, 0.98, -0.06), ("2025-07-24", 0.90, 0.93, 0.02), ("2025-04-24", 0.88, 0.80, 0.03), ("2025-01-23", 0.79, None, 0.01)]


def earnings(reports=REPORTS) -> list[dict]:
    """``earnings_reported`` rows, as the store orders them."""
    return [{"cik": "1", "period_end": f"{_quarter_end(date.fromisoformat(day))}", "report_date": date.fromisoformat(day), "eps_reported": eps,
             "eps_estimate": est, "source": "alphavantage"} for day, eps, est, _ in reversed(reports)]


def _quarter_end(day: date) -> date:
    first = date(day.year, (day.month - 1) // 3 * 3 + 1, 1)
    return first - timedelta(days=1)


def evening(day: str) -> datetime:
    """16:05 New York of ``day``, as EDGAR's time is stored (UTC)."""
    local = datetime.combine(date.fromisoformat(day), calendar.SESSION_CLOSE, calendar.NY) + timedelta(minutes=5)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def bars(ticker: str, moves: dict[str, float], drift: float, last: date = date(2026, 12, 23), first: date = date(2024, 6, 3)) -> list[dict]:
    """A close per session: ``drift`` a day, and a session's own move from ``moves`` in its place."""
    out, close, day = [], 40.0, first
    while day <= last:
        close *= 1 + moves.get(day.isoformat(), drift)
        out.append({"ticker": ticker, "session_date": pd.Timestamp(day), "close": close})
        day = calendar.next_trading_day(day)
    return out


def jumps(reports=REPORTS) -> dict[str, float]:
    return {calendar.next_trading_day(date.fromisoformat(day)).isoformat(): move for day, _, _, move in reports}


def option_days(report_day: str, unread: dict[int, str] | None = None, first: int = 0) -> list[dict]:
    """``rcdata.read.report_option_days`` of one report: the ten sessions up to the one before ``report_day``, oldest first.
    The third has no big trade; ``unread``: the places nothing was read for, with the reason. ``first`` scales the dollars."""
    days, day = [], date.fromisoformat(report_day)
    for _ in range(10):
        day = calendar.previous_trading_day(day - timedelta(days=1))
        days.insert(0, day)
    out = []
    for i, d in enumerate(days):
        why = (unread or {}).get(i)
        short = None if why or i == 2 else [40_000.0 * (i + 1 + first), 25_000.0 * ((i * 3) % 7), 30_000.0 * (i + 1), 0.0]
        leaps = None if why or i not in (4, 8) else [0.0, 310_000.0, 0.0, 60_000.0] if i == 4 else [1_250_000.0, 0.0, 200_000.0, 0.0]
        out.append({"security_id": SECURITY, "report_day": date.fromisoformat(report_day), "t0": days[-1], "session_date": d, "read": why is None, "reason": why,
                    **{f"{g}_{c}": v for g, four in (("short", short), ("leaps", leaps)) for c, v in zip(("up", "down", "s_up", "s_down"), four or [None] * 4)}})
    return out


@contextmanager
def stores(*, reported=None, times=None, history=(), closes=None, ggroup="2010", options=()):
    """The stores with these answers. By default: the eight reports with an 8-K each, the company 0.2 % a day and its fund
    0.1 %, and no option day."""
    reported = earnings() if reported is None else reported
    times = [evening(day) for day, *_ in REPORTS] if times is None else times
    closes = [*bars(TICKER, jumps(), 0.002), *bars(FUND, {}, 0.001)] if closes is None else closes
    filed = [{"cik": "1", "form": "8-K", "item": "2.02", "accepted_at": t} for t in times]

    def daily_bars(names, basis, start):
        assert basis == "nominal"
        rows = [r for r in closes if r["ticker"] in names and r["session_date"].date() >= start]
        return pd.DataFrame(rows, columns=["ticker", "session_date", "close"])

    with ExitStack() as patches:
        for where, name, answer in (
                (read, "fundamental_companies", lambda names: [{"ticker": n, "cik": "1"} for n in names]),
                (read, "earnings_reported", lambda cik: reported),
                (read, "earnings_report_history", lambda cik, since: list(history)),
                (read, "filing_items", lambda ciks, form, since: filed),
                (read, "identity", lambda names: [{"ticker": n, "ggroup": ggroup, "sector": "Industrials"} for n in names]),
                (read, "security_ids", lambda names: {TICKER: SECURITY}),
                (read, "report_option_days", lambda sid, start, end: [r for r in options if sid == SECURITY and start <= r["report_day"] <= end]),
                (rotation_reference, "industry_groups", lambda: (("2010", "Capital Goods", "Industrials", (FUND,)), ("2030", "Transport", "Industrials", ()))),
                (rotation_reference, "sector_etf", lambda: {"Industrials": SECTOR_FUND}),
                (prices, "daily_bars", daily_bars)):
            patches.enter_context(mock.patch.object(where, name, answer))
        yield


def answers() -> dict[str, dict]:
    """The panel's answers the screen has a look for: a whole one, the same with option days, a report two weeks out that is stored, a foreign company
    with a young listing, and none."""
    history = [{"period_end": date(2025, 3, 31), "report_date": date(2025, 4, 10)}]
    times = [evening(day) for day, *_ in REPORTS if day != "2025-07-24"]
    with stores(times=times, history=history):
        out = {"whole": around.answer(TICKER, CARD, TODAY)}
    # the newest report has no option days; of the third one the files have the day after ours
    held = [*option_days("2026-07-23"), *option_days("2026-04-24", {0: "no data", 6: "no data"}, 2)]
    with stores(times=times, history=history, options=held):
        out["options"] = around.answer(TICKER, CARD, TODAY)
    just_out = [("2026-12-09", 1.40, 1.31, 0.05), *REPORTS[1:]]
    with stores(reported=earnings(just_out), times=[evening(day) for day, *_ in just_out], closes=[*bars(TICKER, jumps(just_out), 0.002), *bars(FUND, {}, 0.001)]):
        out["fresh"] = around.answer(TICKER, {**CARD, "day": "2026-12-09", "session": "PM"}, TODAY)
    young = bars(TICKER, jumps(), 0.002, first=date(2026, 3, 2))
    with stores(times=[], closes=young, reported=earnings(REPORTS[:3])):
        out["young"] = around.answer(TICKER, {**CARD, "day": "2027-02-18", "session": "", "implied": 0}, TODAY)
    with stores(reported=[]):
        out["none"] = around.answer(TICKER, None, TODAY)
    return out


def text() -> str:
    def short(v):
        return round(v, 5) if isinstance(v, float) else {k: short(x) for k, x in v.items()} if isinstance(v, dict) else [short(x) for x in v] if isinstance(v, list) else v
    said = short(answers())
    return "{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in said.items()) + "\n}\n"


if __name__ == "__main__":
    sys.stdout.write(f"{SAMPLE.write_text(text(), encoding='utf-8')} characters\n")
