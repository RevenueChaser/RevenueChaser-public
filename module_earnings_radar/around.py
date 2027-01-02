"""The price path around a company's reports, for v2's Earnings Radar (avo, 26 Dec 2026, decision C47).

One line per report: the closes from 20 sessions before the last untouched close to 20 after it, as the change from the
first of them. Beside them the coming report's own line, the averages of all reports, of those that beat and of those that
did not, the same against the fund of the company's industry group, and the move the options price for the report. It says
what happened before: no rule, gate or order of the cards reads it.

The day a report was traded is the one Edge uses (``shown.reaction_session``); where the filing times do not decide it, the
path leaves the report day's own close out, as the card's two-day "Report move" does. So the first figure after a report is
always one the card shows too.

Under it, for the reports that have them: the big option trades of the ten sessions before a report, bullish and bearish
dollars a session, short-dated and LEAPS apart (``rcdata.read.report_option_days``, loaded once from a finished file).
"""
from __future__ import annotations

import logging
import math
from datetime import date, timedelta

from revenuechaser.core import calendar, prices, rotation_reference
from revenuechaser.core.gics_map import canonical_sector
from revenuechaser.core.reaction_anchor import timing_kind
from revenuechaser.rcdata import read

from . import results, shown
from .stored_inputs import _as_date

logger = logging.getLogger(__name__)

#: Sessions on either side of the last untouched close: four weeks.
SPAN = 20
DAYS = list(range(-SPAN, SPAN + 1))
#: The table's figures: the change up to the last untouched close over the last 4, 2 and 1 weeks, and after it.
BEFORE, AFTER = (-20, -10, -5), (1, 5, 10, 20)
#: The panel shows the last four or eight reports.
WINDOWS = (4, 8)
#: Reports an average needs: all of them together, and each side of the split by beat.
NEEDS, SIDE_NEEDS = 4, 2
#: Days read before the oldest report drawn: its 20 sessions and the last untouched close, across any holidays.
_LEAD = timedelta(days=45)
#: Days more for the day history, whose own day of the oldest quarter can lie well before ours.
_LATE = timedelta(days=180)

Closes = dict[date, float]


def _before(day: date) -> date:
    return calendar.previous_trading_day(day - timedelta(days=1))


def frame(report_day: date, first: date | None) -> tuple[date, date, bool]:
    """``(last untouched close, first close after, known)`` of a report. ``first`` is the session that traded it first; when
    nothing decides it, both sessions the report can have moved lie between the two closes and ``known`` is False."""
    if first is not None:
        return _before(first), first, True
    return _before(report_day), calendar.next_trading_day(report_day), False


def sessions(day0: date, first: date) -> list[date]:
    """The sessions of ``DAYS``: 20 up to ``day0``, ``day0``, and 20 from ``first`` on."""
    before, after = [day0], [first]
    while len(before) <= SPAN:
        before.append(_before(before[-1]))
    while len(after) < SPAN:
        after.append(calendar.next_trading_day(after[-1]))
    return before[::-1] + after


def path(closes: Closes, days: list[date]) -> list[float | None] | None:
    """Each session's close as the change from the first one; a session without a close is a gap. None without the first."""
    start = closes.get(days[0])
    return [closes[d] / start - 1 if d in closes else None for d in days] if start else None


def moves(closes: Closes, days: list[date]) -> list[float | None]:
    """The table's figures of one report, in the order of ``BEFORE`` and ``AFTER``."""
    def change(start: int, end: int) -> float | None:
        a, b = closes.get(days[start + SPAN]), closes.get(days[end + SPAN])
        return b / a - 1 if a and b else None
    return [change(n, 0) for n in BEFORE] + [change(0, n) for n in AFTER]


def _less(own: list | None, fund: list | None) -> list | None:
    """``own`` minus ``fund``, day by day."""
    if own is None or fund is None:
        return None
    return [a - b if a is not None and b is not None else None for a, b in zip(own, fund)]


def _mean(lines: list[list], least: int) -> list[float | None]:
    """The mean of ``lines`` on each place that ``least`` of them have."""
    out = []
    for place in zip(*lines):
        have = [v for v in place if v is not None]
        out.append(sum(have) / len(have) if len(have) >= least else None)
    return out


def average(reports: list[dict], basis: str) -> dict:
    """What ``reports`` add up to on ``basis`` (``own`` or ``rel``): the mean line of all of them and of the two sides, with
    the number behind each, and the table's mean and "rose" rows. A report counts when its line can be drawn and its day is
    sure."""
    counted = [r for r in reports if r["counts"] and r[basis] and r[basis]["line"]]

    def side(those: list[dict], needs: int) -> dict:
        lines = [r[basis]["line"] for r in those]
        enough = len(those) >= needs
        return {"n": len(those), "line": _mean(lines, SIDE_NEEDS) if enough else None,
                "partial": next((i for i, place in enumerate(zip(*lines)) if i > SPAN and None in place), None) if enough else None}

    figures = [r[basis]["moves"] for r in counted]
    have = [[v for v in place if v is not None] for place in zip(*figures)] if figures else [[] for _ in BEFORE + AFTER]
    return {"all": side(counted, NEEDS), "beat": side([r for r in counted if r["beat"] is True], SIDE_NEEDS),
            "not": side([r for r in counted if r["beat"] is False], SIDE_NEEDS),
            "mean": [sum(v) / len(v) if len(counted) >= NEEDS and len(v) >= SIDE_NEEDS else None for v in have],
            "rose": [[sum(x > 0 for x in v), len(v)] for v in have]}


# ── the reads ────────────────────────────────────────────────────────────────

def _closes(names: set[str], start: date) -> dict[str, Closes]:
    """The stored daily closes, splits taken out and dividends left in: the basis of the card's own moves."""
    out: dict[str, Closes] = {name: {} for name in names}
    for rec in prices.daily_bars(sorted(names), basis="nominal", start=start).to_dict("records"):
        day, close = _as_date(rec.get("session_date")), rec.get("close")
        if day is not None and close is not None and close > 0:
            out[str(rec["ticker"]).upper()][day] = float(close)
    return out


def _funds(ticker: str) -> list[tuple[str, str]]:
    """``(fund, what it holds)`` the company can be read against, the closest first: the first fund of its industry group,
    then its sector's. None while the industry list cannot be read: the company's own lines need no fund."""
    row = next(iter(read.identity([ticker])), {})
    code, sector = str(row.get("ggroup") or ""), canonical_sector(row.get("sector"))
    try:
        out = [(etfs[0], name) for group, name, _sector, etfs in rotation_reference.industry_groups() if group == code and etfs]
        by_sector = rotation_reference.sector_etf()
    except read.JobListUnreadable as exc:
        logger.warning("moves around earnings of %s: no fund, %s", ticker, exc)
        return []
    if sector in by_sector:
        out.append((by_sector[sector], sector))
    return [(fund.upper(), name) for fund, name in out if fund.upper() != ticker]


def _number(v) -> float | None:
    return float(v) if v is not None and math.isfinite(v) else None


def _result_times(cik: str, since: date) -> list:
    """When EDGAR accepted the company's 8-Ks with results, oldest first (UTC)."""
    return sorted(r["accepted_at"] for r in read.filing_items([cik], "8-K", since)
                  if r.get("item") == "2.02" and r.get("accepted_at") is not None)


def _other_days(cik: str, since: date) -> dict[str, date]:
    """``{quarter end: report day}`` by the day history, which asks Compustat first."""
    return {str(r["period_end"])[:10]: _as_date(r["report_date"])
            for r in read.earnings_report_history(cik, since)}


def _flow(ticker: str, frames: list[tuple[str, str]]) -> dict | None:
    """The option days of the reports in ``frames`` (``(report day, last untouched close)``), or None when the store holds none.
    A report's places run from its first stored session to the last untouched close, which for a report after the close is
    the report day itself and is never stored. ``why`` says what kept a session from being read; a read session in which
    nothing was counted has None for its dollars. ``unlisted``: the reports whose stored sessions all say that the provider knew
    no such option name, only when no session of any report says anything else. The files go by Compustat's report day, which may
    lie a session beside ours."""
    frames = list(dict.fromkeys(frames))              # two quarters reported on one day are one report here
    held = read.security_ids([ticker]).get(ticker) if frames else None
    days = [date.fromisoformat(day) for day, _ in frames]
    stored: dict[date, dict[date, dict]] = {}
    for r in read.report_option_days(held, _before(min(days)), calendar.next_trading_day(max(days))) if held else []:
        stored.setdefault(_as_date(r["report_day"]), {})[_as_date(r["session_date"])] = r
    out, unread = [], {}
    for day, (said, day0) in zip(days, frames):
        near = [d for d in stored if _before(day) <= d <= calendar.next_trading_day(day)]
        rows = stored[min(near, key=lambda d: abs(d - day))] if near else {}
        if rows:
            unread[said] = {"" if r["read"] else r["reason"] for r in rows.values()}
        places, here = [], min(rows, default=None)
        while here is not None and here <= date.fromisoformat(day0):
            r = rows.get(here) or {"read": False, "reason": "the stored sessions end before the report day"}
            places.append({"day": here.isoformat(), "why": "" if r["read"] else r["reason"],
                           **{g: [float(r[f"{g}_{c}"]) for c in ("up", "down")] if r["read"] and r[f"{g}_up"] is not None else None
                              for g in ("short", "leaps")}})
            here = calendar.next_trading_day(here)
        if any(not p["why"] for p in places):
            out.append({"day": said, "places": places})
    if not stored:
        return None
    return {"reports": out, "failed": False, **({"unlisted": list(unread)} if unread and all(why == {"unknown symbol"} for why in unread.values()) else {})}


def _flow_or_word(ticker: str, frames: list[tuple[str, str]]) -> dict | None:
    """``_flow``; a read that fails takes only this part of the panel with it, and ``whole`` keeps the answer from being kept."""
    try:
        return _flow(ticker, frames)
    except Exception as exc:  # noqa: BLE001 - the prices and reports above it were read
        logger.warning("option days of %s failed: %s: %s", ticker, type(exc).__name__, exc)
        return {"reports": [], "failed": True}


def whole(answer: dict) -> bool:
    return not (answer.get("flow") or {}).get("failed")


# ── the answer ───────────────────────────────────────────────────────────────

def _view(closes: Closes, fund: Closes | None, days: list[date]) -> dict:
    """One report's line and figures, on its own and against the fund. No line without the first close, or without the last
    untouched one of a session that is over; ``rel`` is None without a fund."""
    line = path(closes, days)
    if line and line[SPAN] is None and days[SPAN] <= max(closes):
        line = None
    figures = moves(closes, days)
    return {"own": {"line": line, "moves": figures},
            "rel": {"line": _less(line, path(fund, days)), "moves": _less(figures, moves(fund, days))} if fund else None}


def _coming(card: dict, times: list, closes: Closes, fund: Closes | None, today: date) -> tuple[dict | None, str]:
    """``(the card's own report, why there is none)``: the coming one, or the one that is out and has no stored result yet."""
    day = date.fromisoformat(card["day"])
    if card.get("unconfirmed"):
        return None, f"Nothing stored says that the report of {day:%d %b %Y} came, so no path is drawn for it."
    kind = timing_kind(card["session"])
    if kind and calendar.is_trading_day(day):          # the card's session has the 8-K's time in it already (#2990)
        first = day if kind == "bmo" else calendar.next_trading_day(day)
    else:
        decided = shown.reaction_session(card["day"], times) if day <= today else None
        first = date.fromisoformat(decided) if decided else None
    day0, first, known = frame(day, first)
    days = sessions(day0, first)
    if days[0] > today:
        return None, f"The next report, {day:%d %b %Y}, is more than four weeks away."
    if days[0] > max(closes):
        return None, f"The stored prices end on {max(closes):%d %b %Y}, before the four weeks ahead of the next report, {day:%d %b %Y}."
    view = _view(closes, fund, days)
    if view["own"]["line"] is None:
        return None, "The stored prices do not reach four weeks before the next report."
    return {"day": card["day"], "out": day < today, "day0": day0.isoformat(), "known": known, **view}, ""


def _implied(pct: float, line: list | None) -> dict | None:
    """The move the options price for the card's report, as the two levels it reaches from the last untouched close, or from
    the newest close while the report is still to come. It is as large up as down and holds for the report alone."""
    level = next((v for v in reversed(line[:SPAN + 1]) if v is not None), None) if line else None
    if not pct or pct <= 0 or level is None:
        return None
    return {"pct": pct / 100, "up": (1 + level) * (1 + pct / 100) - 1, "down": (1 + level) * (1 - pct / 100) - 1}


def answer(ticker: str, card: dict | None, today: date | None = None) -> dict:
    """What the panel draws of ``ticker``. ``card``: ``{day, session, implied, unconfirmed}`` of its row on the Radar's page, None when it
    has none. A read that fails raises, so a half answer is never kept; only the option days may fail alone (``whole``)."""
    today = today or calendar.today_ny()
    cik = next((str(r["cik"]) for r in read.fundamental_companies([ticker]) if r.get("cik")), None)
    rows = shown.past_reports(results.believable(read.earnings_reported(cik)) if cik else [], [], today)[:max(WINDOWS)]
    # from the oldest report on: eight of a company that reports twice a year take four years, of the others two
    oldest = min(date.fromisoformat(day) for day in (today.isoformat(), *(r["report_date"] for r in rows), *([card["day"]] if card else [])))
    start = oldest - _LEAD
    funds = _funds(ticker)
    closes = _closes({ticker, *(f for f, _ in funds)}, start)
    own, fund = closes.pop(ticker), next((f for f in funds if closes[f[0]]), None)
    against = closes[fund[0]] if fund else None
    times = _result_times(cik, start) if rows else []
    other = _other_days(cik, start - _LATE) if rows else {}

    reports = []
    for r in rows if own else []:
        day = date.fromisoformat(r["report_date"])
        decided = shown.reaction_session(r["report_date"], times)
        day0, first, known = frame(day, date.fromisoformat(decided) if decided else None)
        view = _view(own, against, sessions(day0, first))
        said = other.get(r["ending_fiscal_quarter"])
        unsure = said is not None and not _before(day) <= said <= calendar.next_trading_day(day)
        eps, est = _number(r["actual_eps"]), _number(r["street_mean_est"])
        reports.append({"day": r["report_date"], "day0": day0.isoformat(), "known": known, "eps": eps, "est": est,
                        "beat": None if eps is None or est is None else eps > est, "basis": r["eps_basis"],
                        "unsure": said.isoformat() if unsure else "", "counts": view["own"]["line"] is not None and not unsure, **view})
    for i, report in enumerate(reports):                          # the EPS numbers change kind below this row (#2777)
        report["cut"] = i + 1 < len(reports) and report["basis"] != reports[i + 1]["basis"]
    coming, why, lead = None, "", reports[0] if reports else None
    # the card's report, once its result is stored, is the newest of the past ones
    stored = card is not None and lead is not None and abs(
        (date.fromisoformat(card["day"]) - date.fromisoformat(lead["day"])).days) <= shown.OWN_REPORT_DAYS
    if card is None:
        why = "This company is not on the Radar's page, so no coming report is drawn."
    elif own and not stored:
        coming, why = _coming(card, times, own, against, today)
    # a second report inside a window moved that line too, so its row names it
    frames = [(r["day"], date.fromisoformat(r["day0"])) for r in [*reports, *([coming] if coming else [])]]
    for r in reports:
        here = sessions(date.fromisoformat(r["day0"]), calendar.next_trading_day(date.fromisoformat(r["day0"])))
        r["also"] = [day for day, day0 in frames if day != r["day"] and here[0] <= day0 < here[-1]]
    lead = coming or lead
    return {
        "ticker": ticker, "days": DAYS, "before": list(BEFORE), "after": list(AFTER), "needs": NEEDS, "side_needs": SIDE_NEEDS,
        "asof": max(own).isoformat() if own else None,
        "none": "" if reports else "No price is stored for this company." if not own else "No past report is stored for this company.",
        "sector": {"fund": fund[0], "name": fund[1]} if fund else None,
        "reports": reports, "coming": coming, "why": why,
        "implied": _implied(card["implied"], lead["own"]["line"]) if coming or stored else None,
        "windows": {str(n): {basis: average(reports[:n], basis) for basis in ("own", "rel")} for n in WINDOWS},
        "flow": _flow_or_word(ticker, [(r["day"], r["day0"]) for r in reports]),
    }


def card_of(page: dict, ticker: str) -> dict | None:
    """The row of ``ticker`` on the Radar's page (``v2_split.answer``) as ``answer`` reads it."""
    row = next((r for s in page.get("sections") or () for r in s["rows"] if r["ticker"] == ticker), None)
    if row is None or not row["sort"].get("date"):
        return None
    return {"day": str(row["sort"]["date"])[:10], "session": row["session"], "implied": row["sort"].get("em") or 0,
            "unconfirmed": "unconfirmed" in ((row["cells"].get("datetime") or {}).get("t") or "")}
