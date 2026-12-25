"""Invented weeks, borrowers and companies for v2's Credit Report screen (F34: nothing from a real report or from
TickerInside goes into this public repository), in the shape ``board.report``, ``ai_debt.payload`` and
``own_debt.payload`` give. ``python -m revenuechaser.module_credit_report.tests.v2_rows`` writes the web's sample.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from revenuechaser.module_credit_report import board, extract, ingest, v2

SAMPLE = Path(__file__).resolve().parents[2] / "v2" / "web" / "src" / "credit" / "credit.sample.json"
TODAY = date(2031, 9, 1)
NEWEST = date(2031, 8, 29)


def _report(back: int, status: str = ingest.OK, **more) -> dict:
    day = NEWEST - timedelta(days=7 * back)
    return {"sha256": f"sha{back}", "file_name": f"weekly-{day}.pdf", "run": f"No {40 - back}" if back != 1 else None,
            "report_date": day, "status": status, "cells": 24, "rejected": 0, "reason": None} | more


def _cell(section: str, item: str, col: str, printed: str | None, value: float | None, unit: str | None, **more) -> dict:
    return {"section": section, "item": item, "col": col, "printed": printed, "value": value, "text": None, "unit": unit,
            "asof_date": date(2031, 8, 28), "page": 2, "status": extract.OK, "reason": None} | more


def _level(row: int, week: int) -> dict | None:
    if (row, week) == (2, 4):
        return None
    if (row, week) == (3, 11):
        return {"status": "rejected", "value": None, "unit": "bp", "printed": "999", "asof_date": None}
    _name, unit, _about = board.TREND[row]
    value = 300 + 40 * row + 3 * week if unit == "bp" else 3 + row / 10 + week / 100
    printed = str(value) if unit == "bp" else f"%{value:.2f}".replace(".", ",")
    return {"status": extract.OK, "value": float(value), "unit": unit, "printed": printed,
            "asof_date": NEWEST - timedelta(days=7 * (11 - week) + 1)}


def report(back: int = 0) -> dict:
    """The answer of ``board.report`` for the report ``back`` weeks before the newest: fourteen read, twelve in the table."""
    read = [_report(i, ingest.ISSUES, rejected=2) if i == 0 else _report(i) for i in range(14)]
    others = [_report(14, ingest.WAITING), _report(15, ingest.OTHER_LAYOUT), _report(16, ingest.UNREADABLE, reason="no date on its page")]
    skipped = [{"report": others[0], "does": "read", "failures": 1, "error": "the reading has no cells"},
               {"report": others[1], "does": "nothing", "failures": 0, "error": None},
               {"report": others[2], "does": "check", "failures": 0, "error": None}]
    table = read[:12][::-1]
    cells = [
        _cell("credit_spreads", "High yield spread", "level", "333", 333.0, "bp"),
        _cell("credit_spreads", "High yield spread", "change", "-12", -12.0, "bp"),
        _cell("credit_spreads", "CCC spread", "level", "999", None, "bp", status="rejected", reason="snippet not on page 2"),
        _cell("credit_spreads", "New issues this week", "volume", "12,5", 12.5, "usd_bn", page=3),
        _cell("treasury_curve", "10-year yield", "level", "%4,25", 4.25, "pct", asof_date=None, page=4),
        _cell("treasury_curve", "Curve", "reading", None, None, None, text="steeper than a week ago", page=4),
        _cell("treasury_curve", "Auction cover", "ratio", "2,4", 2.4, "times", page=5),
    ]
    if back:
        cells = [_cell("credit_spreads", "High yield spread", "level", "330", 330.0, "bp", asof_date=NEWEST - timedelta(days=8))]
    return {"reports": read + others, "skipped": skipped, "latest": read[0], "shown": read[back], "weeks": read, "trend_weeks": table,
            "trend": [{"name": n, "unit": u, "cells": [_level(i, w) for w in range(12)]} for i, (n, u, _a) in enumerate(board.TREND)],
            "cells": cells}


EMPTY = {"reports": [], "skipped": [], "latest": None, "shown": None, "weeks": [], "trend_weeks": [], "trend": [], "cells": []}


def ai(**more) -> dict:
    """The answer of ``ai_debt.payload``: six data sets and five borrowers, one with no known split and one new."""
    def borrower(name, slug, kind, value, share, funds, rate):
        return {"borrower": name, "slug": slug, "borrower_kind_key": kind, "value_usd": value, "convertible_share": share,
                "funds": funds, "typical_rate": rate}

    def kind(key, value, share=0.0, rate=5.5, borrowers=1):
        return {"borrower_kind_key": key, "borrowers": borrowers, "value_usd": value, "convertible_share": share, "typical_rate": rate}
    snap = {"dataset": "2031q2", "source": "snapshot", "value_usd": 8.4e9, "funds": 1234,
            "periods_ended": [date(2031, 4, 30), date(2031, 6, 30)],
            "borrower_kinds": [kind("gpu", 3.2e9, .25, 9.0), kind("campus", 1.4e9), kind("miner", 0.8e9, None, None), kind("dc", 3.0e9, borrowers=2)],
            "borrowers": [borrower("Alpha Compute", "alpha", "gpu", 3.2e9, .25, 412, 9.0),
                          borrower("Beta Racks (Gamma campus)", "beta", "dc", 2.1e9, 0.0, 305, 5.5),
                          borrower("Delta Campus Finance (Epsilon Cloud)", "delta", "campus", 1.4e9, 0.0, 120, 6.125),
                          borrower("Zeta Halls", "zeta", "dc", 0.9e9, 0.0, 80, None),
                          borrower("Eta Hash", "eta", "miner", 0.8e9, None, None, None)]}
    sets = [{"dataset": label, "value_usd": (i + 2) * 1e9, "borrowers": [],
             "borrower_kinds": [kind("dc", 1.5e9 + i * 3e8), kind("gpu", 0.5e9 + i * 7e8)]}
            for i, label in enumerate(("2030q1", "2030q2", "2030q3", "2030q4", "2031q1"))]
    return {"snapshot": snap, "sets": [*sets, snap], "prev": {"alpha": 2.6e9, "beta": 2.2e9, "delta": 1.4e9, "zeta": 0.9e9},
            "prev_total": 7.1e9, "year_total": 3.0e9,
            "spreads": {"BAMLH0A0HYM2": {"value": 3.33, "date": date(2031, 8, 28), "low": 2.5, "high": 3.75},
                        "BAMLC0A0CM": {"value": 0.92, "date": date(2031, 8, 28), "low": 0.8, "high": 1.1}}} | more


def own(count: int = 30, **more) -> dict:
    """The answer of ``own_debt.payload`` for ``count`` companies, with every kind of total debt."""
    rows = [{"quarter": "2031q2", "ticker": f"ZZ{chr(65 + i // 26)}{chr(65 + i % 26)}", "funds": 900 - i,
             "value_usd": (60 - i) * 1e8, "via_parent_usd": 5e8 if i % 4 == 0 else 0.0, "convertible_usd": 2.5e8 if i % 3 == 0 else None,
             "period_from": date(2031, 5, 31), "period_to": date(2031, 7, 31)} for i in range(count)]
    near, note, far = date(2031, 6, 30), date(2031, 3, 31), date(2030, 12, 31)
    kinds = [{"value": 2.4e10, "date": near, "basis": "filed"}, {"value": 1.1e10, "date": note, "basis": "note"},
             {"value": None, "date": near, "basis": "partial"}, None, {"value": 5.0e9, "date": far, "basis": "filed"},
             {"value": 0.0, "date": near, "basis": "filed"}, {"value": 9.0e12, "date": near, "basis": "filed"}]
    return {"quarter": "2031q2", "rows": rows, "more": 4, "companies": count + 4, "total": 1.4e11, "prev_total": 1.3e11,
            "convertible": 2.5e9, "via_parent": 4e9, "period_from": date(2031, 5, 31), "period_to": date(2031, 7, 31),
            "prev": {r["ticker"]: r["value_usd"] * (1.1 if i % 2 else 0.9) for i, r in enumerate(rows) if i != 5},
            "debts": {r["ticker"]: kinds[i % len(kinds)] for i, r in enumerate(rows)}} | more


def sample() -> dict:
    """What the two routes answer for these rows."""
    return {"report": v2.report_answer(report(), TODAY), "older": v2.report_answer(report(2), TODAY),
            "none": v2.report_answer(EMPTY, TODAY), "debts": v2.debts_answer(ai(), own())}


if __name__ == "__main__":
    SAMPLE.write_text(json.dumps(sample(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
