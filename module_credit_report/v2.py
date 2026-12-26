"""What v2's Credit Report screen draws: v1's page as words, from the same functions v1 draws with (#1238).

No number is formatted here or in the browser: every text comes from the ``*_words``, ``*_of`` functions of ``board.py``,
``ai_debt.py`` and ``own_debt.py``, so v2 cannot say another value than v1. The week's part and the two debt sections are
two answers: a picked week reads the report again and not the debts, which no week changes. Nothing is written, no
provider is asked and no reading is started. The numbers are private (the weekly report is avo's own copy); the tests use
invented ones.
"""
from __future__ import annotations

import logging
from datetime import date

from revenuechaser.core import calendar
from revenuechaser.module_credit_report import ai_debt, board, extract, own_debt

logger = logging.getLogger(__name__)

HELP_JOBS = ("The reports are read by a job on the server; this screen has no button for it. REFRESH reads the stored "
             "rows again.")


def report_answer(data: dict, today: date | None = None) -> dict:
    """:func:`board.report`'s answer as words: the age line, the weeks table, the picker, the sections and the files."""
    latest, shown = data["latest"], data["shown"]
    age, late = (board.NO_REPORT, False) if latest is None else board.age_words(latest, today or calendar.today_ny())
    on = shown["sha256"] if shown else None
    return {
        "ok": True, "title": board.TITLE, "sub": " ".join(board.SUB.split()),
        "help": [board.HELP_REPORT.strip(), HELP_JOBS, board.HELP_DEBT.strip()],
        "age": age, "late": late, "read": latest is not None,
        "shown": (_said(shown["report_date"]) or None) if shown else None,
        "weeks": [{"date": _said(w["report_date"]), "label": board.week_label(w)} for w in data["weeks"]],
        "trend": {"title": board.TREND_TITLE,
                  "weeks": [{"date": str(w["report_date"]), "label": f'{w["report_date"]:%d %b}' if w["report_date"] else "—",
                             "shown": w["sha256"] == on} for w in data["trend_weeks"]],
                  "rows": [{"name": t["name"], "unit": "%" if t["unit"] == "pct" else "bp",
                            "cells": [board.trend_words(c) for c in t["cells"]]} for t in data["trend"]]},
        "sections": [_section(key, data["cells"]) for key in extract.SECTIONS] if latest else [],
        "skipped": board.skipped_words(data.get("skipped") or []),
        "files": board.status_words(data["reports"]),
    }


def _section(key: str, cells: list[dict]) -> dict:
    rows = [{"item": _said(c["item"]), "col": _said(c["col"]), **board.cell_words(c), "page": f'p. {_said(c["page"])}'}
            for c in cells if c["section"] == key]
    return {"title": board.SECTION_TITLES[key], "rows": rows, "empty": "" if rows else board.NO_SECTION}


def _said(value: object) -> str:
    return "" if value is None else str(value)


def debts_answer(ai: dict | None, own: dict | None) -> dict:
    """The two debt sections as words; ``whole`` is False when a store could not be read, so the answer is not kept."""
    out = {"ok": True, "ai": _ai(ai), "own": _own(own)}
    out["whole"] = ai != {} and own != {} and (own is None or own.get("debts") is not None)
    return out


def _ai(p: dict | None) -> dict:
    head = {"title": ai_debt.TITLE}
    if p is None:
        return head | {"message": ai_debt.NOT_BUILT}
    try:
        snap = p["snapshot"]
        return head | {
            "message": "", "line": ai_debt.line_of(snap), "tiles": ai_debt.tiles_of(p),
            "legend": [ai_debt.KINDS[key][0] for key in ai_debt.STACK],
            "bars": [b | {"total": ai_debt.money(b["total"])} for b in map(ai_debt.bar_of, p["sets"])],
            "kinds": ai_debt.kinds_of(snap), "rows": ai_debt.rows_of(p),
            "source": [ai_debt.SOURCE[0], ai_debt.PAGE, ai_debt.SOURCE[1]]}
    except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        logger.warning("credit report v2: AI debt section not drawn: %r", exc)
        return head | {"message": ai_debt.not_drawn(exc)}


def _own(p: dict | None) -> dict:
    head = {"title": own_debt.TITLE}
    if p is None:
        return head | {"message": own_debt.NOT_BUILT}
    try:
        return head | {
            "message": "", "line": own_debt.line_of(p), "tiles": own_debt.tiles_of(p), "rows": own_debt.rows_of(p),
            "open": own_debt.TOP, "more": own_debt.more_of(p),
            "no_debts": own_debt.NO_DEBTS if p.get("debts") is None else "", "note": own_debt.NOTE}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        logger.warning("credit report v2: own debt section not drawn: %r", exc)
        return head | {"message": own_debt.not_drawn(exc)}
