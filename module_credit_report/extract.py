"""The reading of one report, ``<sha256>.extract.json``, checked against the report's own page text (#63).

A Fable session writes the file; this module trusts none of it. Contract (``SCHEMA`` = 1)::

    {"schema": 1,
     "report": {"report_date": "2026-11-21", "layout": "numbered", "run": "R33"},
     "cells": [{"section": "credit_spreads", "item": "<row label as printed>", "column": "<column as printed>",
                "printed": "<number token exactly as printed>", "unit": "bp",
                "asof_date": "2026-11-20", "page": 3, "snippet": "<a short span of that page's text>"},
               {"section": "week_diff", "item": "...", "column": "Ne değişti", "text": "<prose as printed>",
                "page": 15, "snippet": "..."}]}

The report is keyed on its date, never on its issue number: the number is printed five ways or not at all (step 0b,
part 2), so ``run`` is only the label as printed, when there is one. ``layout`` is the reading's word for the report's
shape. Slice 1 reads only the numbered-section layout (Brain, 6 Dec 2026, claude-coordinator PR 2525); any other
(the old 19 Aug shape, the 10 Sep mid-week cut) raises ``OtherLayout`` and the report is listed, unread, as such.

A cell carries either ``printed`` (a number) or ``text`` (prose). Every cell names its page; the page is read from
the PDF here, never from the file. A cell is ``rejected`` (stored, with no value and a reason) when its page is not
in the PDF, its snippet is not on that page, its number token is not on that page as a whole token, its token is not
a number (``numbers.parse``), or its section or unit is unknown. Whitespace is compared collapsed, because
``pdftotext -layout`` wraps a table cell over several lines (step 0b, finding 4).
"""
from __future__ import annotations

import re
from datetime import date

from revenuechaser.module_credit_report import numbers

SCHEMA = 1
# Slice 1 (Brain, 6 Dec 2026): Bölüm 1, Bölüm 2 and 3, "Geçen Haftadan Farklar".
SECTIONS = ("credit_spreads", "treasury_curve", "week_diff")
UNITS = ("bp", "pct", "usd_bn", "usd_mn", "thousand", "index", "ratio", "count")
MAX_SNIPPET = 400

OK, REJECTED = "ok", "rejected"
LAYOUT = "numbered"   # the only layout Slice 1 reads


class OtherLayout(ValueError):
    """The reading says the report is not in the numbered-section layout."""


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _token_on(page: str, token: str) -> bool:
    """``token`` stands on ``page`` as a whole token: no digit, and no separator followed by a digit, on either side."""
    pattern = r"(?<![\d.,])" + re.escape(token) + r"(?!\d|[.,]\d)"
    return re.search(pattern, page) is not None


def _day(value) -> date | None:
    return date.fromisoformat(value) if value else None


def check_cell(cell: dict, pages: list[str]) -> dict:
    """One stored row for one cell of the reading: its value when every check passes, else the reason."""
    row = {"section": str(cell.get("section") or ""), "item": str(cell.get("item") or ""),
           "col": str(cell.get("column") or ""), "printed": cell.get("printed"), "text": cell.get("text"),
           "value": None, "unit": cell.get("unit"), "asof_date": None, "page": cell.get("page"),
           "status": REJECTED, "reason": None}

    def no(reason: str) -> dict:
        row["reason"] = reason
        return row

    if row["section"] not in SECTIONS:
        return no(f"unknown section {row['section']!r}")
    if not row["item"]:
        return no("no item label")
    page = cell.get("page")
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= len(pages):
        return no(f"page {page!r} is not in the PDF ({len(pages)} pages)")
    text = pages[page - 1]
    flat = _squash(text)
    snippet = _squash(cell.get("snippet"))
    if not snippet or len(snippet) > MAX_SNIPPET:
        return no("snippet missing or too long")
    if snippet not in flat:
        return no(f"snippet not on page {page}")
    try:
        row["asof_date"] = _day(cell.get("asof_date"))
    except (TypeError, ValueError):
        return no(f"asof_date {cell.get('asof_date')!r} is not yyyy-mm-dd")
    if row["printed"] is not None:
        token = str(row["printed"]).strip()
        if row["unit"] not in UNITS:
            return no(f"unknown unit {row['unit']!r}")
        if not _token_on(text, token):
            return no(f"token {token!r} not on page {page}")
        try:
            row["value"] = numbers.parse(token)
        except ValueError as exc:
            return no(str(exc))
    elif row["text"] is not None:
        if _squash(row["text"]) not in flat:
            return no(f"text not on page {page}")
    else:
        return no("cell has neither printed nor text")
    row["status"] = OK
    return row


def check(extract: dict, pages: list[str]) -> tuple[dict, list[dict]]:
    """``(report, rows)`` for one reading; ``ValueError`` when the file itself is not a reading of this schema."""
    if not isinstance(extract, dict) or extract.get("schema") != SCHEMA:
        raise ValueError(f"not an extract file of schema {SCHEMA}")
    report = extract.get("report") or {}
    cells = extract.get("cells")
    if not isinstance(cells, list):
        raise ValueError("extract file has no cells list")
    if report.get("layout") != LAYOUT:
        raise OtherLayout(f"different layout: {report.get('layout')!r}")
    try:
        day = _day(report.get("report_date"))
    except (TypeError, ValueError):
        day = None
    if day is None:
        raise ValueError("the reading states no report_date (yyyy-mm-dd), the report's key")
    return ({"run": report.get("run"), "report_date": day},
            [check_cell(c if isinstance(c, dict) else {}, pages) for c in cells])
