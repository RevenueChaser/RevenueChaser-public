"""Which quarter a stored earnings call is about, in Alpha Vantage's calendar (#2719, #3242).

Alpha Vantage labels a quarter in two ways that do not always agree. Its fiscal calendar (``read.fiscal_calendar``,
from ``EARNINGS``) names a fiscal year by the calendar year it ends in, but the label a **transcript** is served under
can be the company's own name for that quarter, and a retailer names its year by the year it starts in. Measured on
28 Dec 2026 over 3,544 stored calls: LULU's call of 8 Dec 2026 is stored as ``2026Q3`` while the calendar calls that
quarter ``2027Q3``, so the card dated it 3 Dec 2025 and said "older call", and the reader got no press release.
AEO's ``2026Q3`` beside the same ``2027Q3`` really is the call of December 2025. The label and the year end cannot
tell the two apart; the company's own words can.

A year end that is out of date does the same: Alpha Vantage gives QNT and some 40 other new listings a year ending in
September, so their call and release of "third quarter 2026" stand beside a ``2026Q4``.

:func:`calendar_label` takes the name the company gives its newest quarter in that quarter's press release ("third
quarter fiscal 2026"). When the call's opening names its own stored label first, that label is the company's name too,
and the distance between the release's name and the calendar's is added to it. When the call could be either and its
opening fits neither, the answer is None: no date is better than a wrong one. Everything else keeps the stored label.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

#: The release of a report is filed with it; a few filers are late by days.
RELEASE_DAYS = 10
#: A year named by the year it starts in is four quarters behind, and only a year that ends by May is named so.
YEAR, LAST_EARLY_MONTH = 4, 5
#: Characters of a release in which it says which quarter it reports (its title, within 3,000 characters in 136 of
#: the 139 stored releases read on 28 Dec 2026 that name one).
#: Farther down stands any quarter: SCHW's first name is the quarter before, at character 15,678.
HEAD = 3_000
#: Turns in which a call says which quarter it is about: the operator's and the first speakers' welcome.
OPENING = 4
_LABEL = re.compile(r"(\d{4})Q([1-4])")
_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}
_FISCAL = r"(?:(?:fiscal|financial)(?:\s+year)?\s+|fy\s?)"
#: Two digits are a year only behind an apostrophe or "fiscal": "third quarter 26 stores" names none.
_YEAR = rf"(?:{_FISCAL}?(?=['’]?20)['’]?(20\d\d)|(?:{_FISCAL}['’]?|['’])(\d\d)(?![\d.]))"
_QUARTER = r"(?:(first|second|third|fourth|1st|2nd|3rd|4th)[-\s](?:fiscal[-\s])?quarter|q([1-4])|([1-4])q)"
_BETWEEN = r"(?:,?\s+(?:(?:and|&)\s+(?:full[-\s])?(?:(?:fiscal[-\s])?year\s+)?)?(?:of\s+)?(?:the\s+|our\s+)?|(?=['’]))"
#: "third quarter of fiscal 2026", "fourth quarter and full year 2026", "3Q 2026", "fiscal 2026 third quarter".
_NAMED = re.compile(rf"\b{_QUARTER}{_BETWEEN}{_YEAR}\b"
                    rf"|\b(?:(?:fiscal|financial)(?:\s+year)?\s+)?(?<!\d, )(20\d\d),?[ \xa0]+{_QUARTER}\b", re.I)
_ANY_QUARTER = re.compile(rf"\b{_QUARTER}\b", re.I)
#: The words before a quarter another one is compared with: it is not the text's own.
_COMPARED = re.compile(r"\b(?:compared|versus|vs|over|from|than|against)\b(?:[^.;\n]|\.(?=\d)){0,45}$", re.I)
_HALF = re.compile(r"\b(first|second)[-\s]half\s+(?:of\s+)?(?:year\s+)?(20\d\d)\b", re.I)


def number(label) -> int | None:
    """``2026Q3`` as a count of quarters, None when it is no label."""
    m = _LABEL.fullmatch(str(label or "").strip().upper())
    return int(m[1]) * 4 + int(m[2]) - 1 if m else None


def _label(count: int) -> str:
    return f"{count // 4}Q{count % 4 + 1}"


def _digit(word, digit) -> int:
    return _ORDINAL[word.lower()] if word else int(digit)


def named(text, own: bool = False) -> list[str]:
    """The quarters ``text`` names with their year, as ``YYYYQn``, in its order; ``own``: without those it compares with."""
    text, out = str(text or ""), []
    for m in _NAMED.finditer(text):
        if own and _COMPARED.search(text[max(0, m.start() - 60):m.start()]):
            continue
        year = m[4] or (f"20{m[5]}" if m[5] else m[6])
        word, digit = (m[1], m[2] or m[3]) if not m[6] else (m[7], m[8] or m[9])
        out.append(f"{year}Q{_digit(word, digit)}")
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


def _period(calendar: dict) -> str | None:
    """The calendar quarter in which the newest reported period ended, as ``YYYYQn``; a first week counts for the month before."""
    end = _day(calendar.get("latest_period_end"))
    if end is None:
        return None
    end -= timedelta(days=7 if end.day <= 7 else 0)
    return f"{end.year}Q{(end.month + 2) // 3}"


def _distance(calendar: dict, release: dict | None) -> int:
    """How many quarters the company's names are behind the calendar's, by its newest release; 0 when it names them alike or
    does not say."""
    text = str((newest_release(calendar, release) or {}).get("text") or "")
    own, first = next(iter(named(text[:HEAD], own=True)), None), _ANY_QUARTER.search(text[:HEAD])
    # The release's title comes first: "Fourth Quarter Results" with no year is not the third quarter named after it.
    if own is None or _digit(first[1], first[2] or first[3]) != int(own[-1]):
        return 0
    behind = number(calendar["latest_label"]) - number(own)
    if behind == YEAR:
        early = 1 <= int(calendar.get("fiscal_year_end_month") or 0) <= LAST_EARLY_MONTH
        return behind if early and _label(number(calendar["latest_label"])) not in named(text) else 0
    # The calendar's year end is out of date: only a company that names its quarters by the calendar year shows it. Its release
    # may name the calendar's label too, as a quarter to come.
    return behind if 0 < behind < YEAR and own == _period(calendar) else 0


def readings(quarter, calendar: dict | None, turns: list[dict], release: dict | None) -> list[str]:
    """The calendar's label of the call stored under ``quarter`` (see the module text): ``quarter`` itself when the release
    does not say otherwise, both possible ones when the call does not tell. ``turns`` are the call's, in the order spoken."""
    quarter = str(quarter or "").strip().upper()
    held, newest = number(quarter), number((calendar or {}).get("latest_label"))
    if held is None or newest is None or held >= newest:
        return [quarter]
    opening = " ".join(str(t.get("content") or "") for t in turns[:OPENING])
    names, behind = named(opening), _distance(calendar, release)
    if not behind:
        # A half-year reporter says "first half 2026", the very half the newest report ends, under an older label (LOT).
        half = None if _ANY_QUARTER.search(opening) else _HALF.search(opening)
        newer = half is not None and f"{half[2]}Q{2 if half[1].lower() == 'first' else 4}" == _period(calendar)
        return [quarter, _label(newest)] if newer else [quarter]
    if held + behind > newest:
        return [quarter]                                # as the company's own name it would be a quarter not reported yet
    if names and names[0] == quarter:
        return [_label(held + behind)]
    # The call's own quarter in the company's words, beside older ones it is compared with.
    alike = _label(held - behind) in names and number(names[0]) <= held - behind
    return [quarter] if alike else [quarter, _label(held + behind)]


def calendar_label(quarter, calendar: dict | None, turns: list[dict], release: dict | None) -> str | None:
    """The one label of :func:`readings`, None when there are two."""
    found = readings(quarter, calendar, turns, release)
    return found[0] if len(found) == 1 else None
