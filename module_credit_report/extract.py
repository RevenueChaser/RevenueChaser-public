"""The reading of one report, ``<sha256>.extract.json``, checked against the report's own page text (#63).

The reader (the job ``credit_report.reading`` on EVREN, :mod:`module_credit_report.reader`) writes the file, or a
hand-written one still works; this module trusts none of it. Contract (``SCHEMA`` = 1)::

    {"schema": 1,
     "report": {"report_date": "2026-01-03", "date_page": 1, "date_printed": "3 Ocak 2026",
                "layout": "numbered", "run": "X1"},
     "cells": [{"section": "credit_spreads", "item": "<row label as printed>", "column": "<column as printed>",
                "printed": "<number token exactly as printed>", "unit": "bp",
                "asof_date": "2026-01-02", "page": 3, "snippet": "<the row's span of that page, with the token>"},
               {"section": "week_diff", "item": "...", "column": "Ne değişti", "text": "<prose as printed>",
                "page": 15, "snippet": "..."}]}

The report is keyed on its date, never on its issue number: the number is printed five ways or not at all (step 0b,
part 2), so ``run`` is only the label as printed, when there is one. The date is checked like a cell: the reading
quotes it as printed (``date_printed``) and names its page, the quote must stand on that page and read as that day.
``layout`` is the reading's word for the report's shape: ``numbered`` (the numbered-section layout) or ``tables`` (a
hand-written reading of a report in another shape whose spread and yield tables were read, avo 23 Dec 2026). Any other
word raises ``OtherLayout`` and the report is listed, unread, as such.

A cell carries either ``printed`` (a number) or ``text`` (prose). Every cell names its page; the page is read from
the PDF here, never from the file. A cell is ``rejected`` (stored, with no value and a reason) when a field is of the
wrong type, its page is not in the PDF, its snippet is not on that page, its number token is not inside its snippet as
a whole token there (a sign or a percent sign the page prints before it is part of the token, so a dropped sign is
not a match), its unit does not fit the token (``pct`` if and only if the token has a percent sign; a dot group in a
``pct`` or ``ratio`` token is refused as ambiguous; a number printed in "trilyon" is ``usd_tn``), its token is not a number (``numbers.parse``), or its prose does
not stand where its snippet does (the two overlap on the page). Whitespace is
compared collapsed, because ``pdftotext -layout`` wraps a table cell over several lines (step 0b, finding 4).
"""
from __future__ import annotations

import re
from datetime import date

from revenuechaser.module_credit_report import numbers

SCHEMA = 1
# Slice 1 (Brain, 6 Dec 2026): Bölüm 1, Bölüm 2 and 3, "Geçen Haftadan Farklar".
SECTIONS = ("credit_spreads", "treasury_curve", "week_diff")
UNITS = ("bp", "pct", "usd_tn", "usd_bn", "usd_mn", "thousand", "index", "ratio", "count")
NO_DOT_GROUP = ("pct", "ratio")   # a "4.125" there is a misread decimal as often as a thousands group
MAX_SNIPPET = 400

OK, REJECTED = "ok", "rejected"
LAYOUT = "numbered"   # the only layout the EVREN reader reads
LAYOUTS = (LAYOUT, "tables")
# Bump when a check changes which cells pass: ingest stores it with each reading's hash, so every stored reading is
# checked again once after the deploy (#2520). 2: column gaps (#2520). 3: a text cell stands at its snippet (#2432).
# 4: ``usd_tn``, and a token the page follows with "trilyon" has no other unit (#63). 5: the word after the token itself.
FIREWALL = 5

# Before a token: no digit, separator, sign (ASCII, U+2212, en dash) or percent sign, no digit one single space back
# (a space thousands group "1 234"), and no sign or percent sign one space or one column gap back (a spaced sign
# "- 11", a left-aligned sign "-     11"); after it: no digit, and no separator followed by a digit. So "11" is not
# found in "+11" or "- 11", nor "0,25" in "%0,25", nor "30" in "301", nor "234" in "1 234".
# The page is read with its column gaps marked (``_gaps``): a run of two or more spaces is a gap between two table
# cells, so "%5,09" in "%5,00    %5,09" is a token (#2520). One space, a no-break space or a line break is not a gap:
# a real neighbouring number there is still rejected, the safe side (Brain, 6 Dec 2026).
# A letter or underscore glued to either side makes the token part of a word ("12" in "HY12", "301" in "301bp"), so it
# is not a token there either (#2254 BC-CRED-F4).
_BEFORE = r"(?<![\w.,+\-\u2212\u2013%])(?<![+\-\u2212\u2013%][ \t])(?<!\d )"
_AFTER = r"(?!\w|[.,]\d)"
# What stands right after a number printed in trillions. A dollar amount may also be the first of a range ("1,4 - 1,6 trilyon") or
# have a wide space before the word; beside another unit those are the next number or table cell ("320 bp - 1,4 trilyon").
_TRILLION = re.compile(" trilyon", re.IGNORECASE)
_TRILLION_DOLLARS = re.compile(r"(?:\s?[-\u2013]\s?\d[\d.,]*)?\strilyon", re.IGNORECASE)

_MONTHS = {m: i for i, m in enumerate(("ocak", "şubat", "mart", "nisan", "mayis", "haziran", "temmuz", "ağustos",
                                       "eylül", "ekim", "kasim", "aralik"), start=1)}
_DATE_WORDS = re.compile(r"(\d{1,2}) (\w+) (\d{4})")
_DATE_DOTS = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


class OtherLayout(ValueError):
    """The reading says the report is in a layout that is not read."""


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _gaps(text: str) -> str:
    """``_squash``, but each column gap (a run of two or more ASCII spaces) becomes one tab, so the two line up index
    for index once the tabs are spaces; every real tab is inside a whitespace run, so a tab here is a gap (#2520)."""
    return re.sub(r"\s+", lambda m: "\t" if re.fullmatch(" {2,}", m[0]) else " ", text).strip()


def _starts(flat: str, part: str) -> list[int]:
    return [m.start() for m in re.finditer(f"(?={re.escape(part)})", flat)]


def _token_ends(marked: str, snippet: str, token: str) -> list[int]:
    """Where ``token`` ends on the page, each time it stands in ``snippet`` as a whole token; its boundaries are read on the
    page around the snippet.

    ``marked`` is the page from ``_gaps``: the snippet is found on its squashed form, the boundaries on the marks."""
    whole = re.compile(_BEFORE + re.escape(token) + _AFTER)
    flat = marked.replace("\t", " ")
    # the lookbehind sees the page before the snippet
    found = (whole.match(marked, start + m.start()) for start in _starts(flat, snippet)
             for m in re.finditer(re.escape(token), snippet))
    return [m.end() for m in found if m]


def _day(value) -> date | None:
    return date.fromisoformat(value) if value else None


def _printed_day(text: str) -> date:
    """A date as the report prints it: ``3 Ocak 2026``, ``03.01.2026`` or ``2026-01-03``; ``ValueError`` otherwise."""
    flat = re.sub(r"['’]\w+$", "", _squash(text)).replace("İ", "i").replace("ı", "i").replace("I", "i").lower()
    if m := _DATE_WORDS.fullmatch(flat):
        month = _MONTHS.get(m[2])
        if month:
            return date(int(m[3]), month, int(m[1]))
    elif m := _DATE_DOTS.fullmatch(flat):
        return date(int(m[3]), int(m[2]), int(m[1]))
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", flat):
        return date.fromisoformat(flat)
    raise ValueError(f"date_printed {text!r} is not a date")


def _report_date(report: dict, pages: list[str]) -> date:
    """The report's key, read from the PDF's own page and compared with the reading's ``report_date``."""
    try:
        said = _day(report.get("report_date"))
    except (TypeError, ValueError):
        said = None
    if said is None:
        raise ValueError("the reading states no report_date (yyyy-mm-dd), the report's key")
    page, printed = report.get("date_page"), report.get("date_printed")
    if not isinstance(printed, str) or not printed.strip():
        raise ValueError("the reading quotes no date_printed for its report_date")
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= len(pages):
        raise ValueError(f"date_page {page!r} is not in the PDF ({len(pages)} pages)")
    if _squash(printed) not in _squash(pages[page - 1]):
        raise ValueError(f"date_printed {printed!r} is not on page {page}")
    printed_day = _printed_day(printed)
    if printed_day != said:
        raise ValueError(f"report_date {said} does not match the printed date {printed!r}")
    return said


def check_cell(cell: dict, pages: list[str]) -> dict:
    """One stored row for one cell of the reading: its value when every check passes, else the reason."""
    row = {"section": str(cell.get("section") or ""), "item": str(cell.get("item") or ""),
           "col": str(cell.get("column") or ""), "printed": None, "text": None,
           "value": None, "unit": None, "asof_date": None, "page": None,
           "status": REJECTED, "reason": None}

    def no(reason: str) -> dict:
        row["reason"] = reason
        return row

    if row["section"] not in SECTIONS:
        return no(f"unknown section {row['section']!r}")
    if not row["item"]:
        return no("no item label")
    for field in ("printed", "text", "snippet"):
        if cell.get(field) is not None and not isinstance(cell[field], str):
            return no(f"{field} is not a string")
    row["printed"], row["text"] = cell.get("printed"), cell.get("text")
    unit = cell.get("unit")
    row["unit"] = unit if isinstance(unit, str) else None
    page = cell.get("page")
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= len(pages):
        return no(f"page {page!r} is not in the PDF ({len(pages)} pages)")
    row["page"] = page
    marked = _gaps(pages[page - 1])
    flat = marked.replace("\t", " ")
    snippet = _squash(cell.get("snippet") or "")
    if not snippet or len(snippet) > MAX_SNIPPET:
        return no("snippet missing or too long")
    if snippet not in flat:
        return no(f"snippet not on page {page}")
    try:
        row["asof_date"] = _day(cell.get("asof_date"))
    except (TypeError, ValueError):
        return no(f"asof_date {cell.get('asof_date')!r} is not yyyy-mm-dd")
    if row["printed"] is not None:
        token = row["printed"].strip()
        if unit not in UNITS:
            return no(f"unknown unit {unit!r}")
        if "%" in token and unit != "pct":
            return no(f"unit {unit!r} does not fit a percent token")
        if unit == "pct" and "%" not in token:
            return no("unit 'pct' needs a percent token")
        if unit in NO_DOT_GROUP and "." in token:
            return no(f"a dot group in a {unit} token is ambiguous")
        ends = _token_ends(marked, snippet, token) if token else []
        if not ends:
            return no(f"token {token!r} not in its snippet")
        trillion = _TRILLION_DOLLARS if unit in ("usd_bn", "usd_mn") else _TRILLION
        if unit != "usd_tn" and all(trillion.match(marked, end) for end in ends):
            return no(f"unit {unit!r} does not fit a trillion")
        try:
            row["value"] = numbers.parse(token)
        except ValueError as exc:
            return no(str(exc))
    elif row["text"] is not None:
        text = _squash(row["text"])
        if not text:
            return no("text is empty")
        if text not in flat:
            return no(f"text not on page {page}")
        # Overlap, not containment: a sentence longer than MAX_SNIPPET can only be quoted in part (#2432 P-mc-B2).
        if not any(i < j + len(snippet) and j < i + len(text)
                   for i in _starts(flat, text) for j in _starts(flat, snippet)):
            return no("text not at its snippet")
    else:
        return no("cell has neither printed nor text")
    row["status"] = OK
    return row


def check(extract: dict, pages: list[str]) -> tuple[dict, list[dict]]:
    """``(report, rows)`` for one reading; ``ValueError`` when the file itself is not a reading of this schema, its
    report is in another layout (``OtherLayout``), or its report date is not the one the PDF prints."""
    if not isinstance(extract, dict) or extract.get("schema") != SCHEMA:
        raise ValueError(f"not an extract file of schema {SCHEMA}")
    report = extract.get("report")
    if not isinstance(report, dict):
        raise ValueError("extract file has no report object")
    cells = extract.get("cells")
    if not isinstance(cells, list):
        raise ValueError("extract file has no cells list")
    if report.get("layout") not in LAYOUTS:
        raise OtherLayout(f"different layout: {report.get('layout')!r}")
    day = _report_date(report, pages)
    run = report.get("run")
    return ({"run": run if isinstance(run, str) else None, "report_date": day},
            [check_cell(c if isinstance(c, dict) else {}, pages) for c in cells])
