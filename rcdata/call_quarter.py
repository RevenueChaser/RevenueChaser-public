"""Which quarter a stored earnings call is about, in Alpha Vantage's calendar (#2719, #3242).

Alpha Vantage labels a quarter in two ways that do not always agree. Its fiscal calendar (``read.fiscal_calendar``,
from ``EARNINGS``) names a fiscal year by the calendar year it ends in, but the label a **transcript** is served under
can be the company's own name for that quarter, and a retailer names its year by the year it starts in. Measured on
28 Dec 2026 over 3,544 stored calls: LULU's call of 8 Dec 2026 is stored as ``2026Q3`` while the calendar calls that
quarter ``2027Q3``, so the card dated it 3 Dec 2025 and said "older call", and the reader got no press release.
AEO's ``2026Q3`` beside the same ``2027Q3`` really is the call of December 2025. The label and the year end cannot
tell the two apart; the company's own words can.

:func:`calendar_label` takes the name the company gives its newest quarter in that quarter's press release ("third
quarter fiscal 2026"), and only when that release never names the quarter as the calendar does: AMZN's names last
year's quarter first. When the call names its own stored label in its opening, that label is the company's name too,
and the distance between the release's name and the calendar's is added to it. Everything else keeps the stored label.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

#: The release of a report is filed with it; a few filers are late by days.
RELEASE_DAYS = 10
#: A name is at most this many quarters behind the calendar's: a year named by the year it starts in is four behind.
MAX_BEHIND = 4
#: Characters of a release in which it says which quarter it reports (its title, within 3,000 characters in 136 of
#: the 139 stored releases read on 28 Dec 2026 that name one).
#: Farther down stands any quarter: SCHW's first name is the quarter before, at character 15,678.
HEAD = 3_000
#: Turns in which a call says which quarter it is about: the operator's and the first speakers' welcome.
OPENING = 4
_LABEL = re.compile(r"(\d{4})Q([1-4])")
_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_FISCAL = r"(?:(?:fiscal|financial)(?:\s+year)?\s+|fy\s?)"
#: Two digits are a year only behind an apostrophe or "fiscal": "third quarter 26 stores" names none.
_YEAR = rf"(?:{_FISCAL}?(?=['’]?20)['’]?(20\d\d)|(?:{_FISCAL}['’]?|['’])(\d\d)(?!\d))"
_QUARTER = r"(?:(first|second|third|fourth)[- ](?:fiscal[- ])?quarter|q([1-4]))"
#: "third quarter of fiscal 2026", "third quarter fiscal year 2026", "Q3 2026", "fiscal 2026 third quarter".
_NAMED = re.compile(rf"\b{_QUARTER}(?:\s+(?:of\s+)?(?:the\s+|our\s+)?|(?=['’])){_YEAR}\b"
                    rf"|\b(?:fiscal|financial)(?:\s+year)?\s+(20\d\d)[,\s]+{_QUARTER}\b|\b(20\d\d)\s+{_QUARTER}\b", re.I)


def number(label) -> int | None:
    """``2026Q3`` as a count of quarters, None when it is no label."""
    m = _LABEL.fullmatch(str(label or "").strip().upper())
    return int(m[1]) * 4 + int(m[2]) - 1 if m else None


def _label(count: int) -> str:
    return f"{count // 4}Q{count % 4 + 1}"


def named(text) -> list[str]:
    """The quarters ``text`` names with their year, as ``YYYYQn``, in its order."""
    out = []
    for m in _NAMED.finditer(str(text or "")):
        year = m[3] or (f"20{m[4]}" if m[4] else m[5] or m[8])
        word, digit = next((pair for pair in ((m[1], m[2]), (m[6], m[7]), (m[9], m[10])) if any(pair)))
        out.append(f"{year}Q{_ORDINAL[word.lower()] if word else digit}")
    return out


def _day(value) -> date | None:
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def newest_release(calendar: dict | None, release: dict | None) -> dict | None:
    """``release`` when it was filed with the calendar's newest report, else None."""
    if not calendar or not release or not str(release.get("text") or "").strip():
        return None
    report, filed = _day(calendar.get("latest_report_date")), _day(release.get("filing_date"))
    if report is None or filed is None:
        return None
    return release if report - timedelta(days=1) <= filed <= report + timedelta(days=RELEASE_DAYS) else None


def calendar_label(quarter, calendar: dict | None, turns: list[dict], release: dict | None) -> str:
    """The calendar's label of the call stored under ``quarter`` (see the module text); ``quarter`` itself when the
    release or the call does not say otherwise. ``turns`` are the call's, in the order spoken."""
    quarter = str(quarter or "").strip().upper()
    held, newest = number(quarter), number((calendar or {}).get("latest_label"))
    if held is None or newest is None or held >= newest:
        return quarter
    text = str((newest_release(calendar, release) or {}).get("text") or "")
    own = next(iter(named(text[:HEAD])), None)
    if own is None or _label(newest) in named(text) or not 0 < newest - number(own) <= MAX_BEHIND:
        return quarter
    opening = " ".join(str(t.get("content") or "") for t in turns[:OPENING])
    meant = held + newest - number(own)
    return _label(meant) if quarter in named(opening) and meant <= newest else quarter
