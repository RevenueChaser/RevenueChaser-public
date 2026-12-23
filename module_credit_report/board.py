"""The Credit report board's page (#63): the newest weekly report's three Slice 1 sections, as stored.

Read-only and rendered in memory on every load, like LEAPS and Watch lists: it reads ``credit_report_reports`` and
``credit_report_fields`` in ``boards/credit_report.duckdb`` and writes nothing. Every value is shown in its unit's
rule (#2412) with the token as printed in its title and its page; a rejected cell shows its reason instead of a value, so a reading that failed its check
is visible and never looks like an empty week.
"""
from __future__ import annotations

from datetime import date

from revenuechaser.core import calendar, rawstore
from revenuechaser.core.html_safe import esc
from revenuechaser.core.reporting_common import THEME_CSS, THEME_JS, help_html
from revenuechaser.module_credit_report import ai_debt, extract, ingest, numbers, own_debt

TITLE = "Credit Report"
# The page's own words are English (core/tests/test_board_text_is_english.py); the report's section numbers stay.
SECTION_TITLES = {"credit_spreads": "Credit spreads (section 1)", "treasury_curve": "Treasury and curve (sections 2-3)",
                  "week_diff": "Changes from last week"}
STALE_DAYS = 8   # a weekly report older than this is overdue


def payload() -> dict:
    """The newest read report (by report date) and every report's status line, from the board file."""
    reports = rawstore.query(
        f"SELECT sha256, file_name, run, report_date, status, cells, rejected, reason FROM {ingest.REPORTS} "
        # two files of one report date: the one stored last is the newer reading (#2254 F7)
        "ORDER BY report_date DESC NULLS LAST, run_at DESC NULLS LAST, file_name DESC", db=ingest.DB)
    read = [r for r in reports if r["status"] in (ingest.OK, ingest.ISSUES)]
    cells = []
    if read:
        cells = rawstore.query(
            f"SELECT section, item, col, printed, value, text, unit, asof_date, page, status, reason "
            f"FROM {ingest.FIELDS} "
            "WHERE sha256 = ? ORDER BY seq", [read[0]["sha256"]], db=ingest.DB)
    return {"reports": reports, "latest": read[0] if read else None, "cells": cells, "ai_debt": ai_debt.payload(),
            "own_debt": own_debt.payload()}


def _cell(c: dict) -> str:
    if c["status"] != extract.OK:
        return f'<td class="cr-bad" colspan="2">not shown: {esc(c["reason"])}</td>'
    if c["printed"] is not None and c.get("value") is not None and c["unit"] in numbers.SHOW:
        asof = esc(c["asof_date"]) if c["asof_date"] else "—"
        return (f'<td title="as printed: {esc(c["printed"])}">{esc(numbers.show(c["value"], c["unit"], c["printed"]))}'
                f'</td><td><span class="k">{asof}</span></td>')
    shown = c["printed"] if c["printed"] is not None else c["text"]
    unit = f' <span class="k">{esc(c["unit"])}</span>' if c["printed"] is not None and c["unit"] else ""
    asof = f'<span class="k">{esc(c["asof_date"])}</span>' if c["asof_date"] else '<span class="k">—</span>'
    return f"<td>{esc(shown)}{unit}</td><td>{asof}</td>"


def _section(key: str, cells: list[dict]) -> str:
    rows = "".join(f'<tr><td>{esc(c["item"])}</td><td>{esc(c["col"])}</td>{_cell(c)}'
                   f'<td class="k">p. {esc(c["page"])}</td></tr>' for c in cells if c["section"] == key)
    body = (f'<table class="cr-t"><thead><tr><th>Item</th><th>Column</th><th>Value</th><th>As of</th>'
            f'<th>Page</th></tr></thead><tbody>{rows}</tbody></table>') if rows else \
        '<div class="cr-wait">This section is not in the reading.</div>'
    return f'<section><h2>{esc(SECTION_TITLES[key])}</h2>{body}</section>'


def _age_line(latest: dict | None, today: date) -> str:
    if latest is None:
        return '<div class="cr-wait">No report has been read yet.</div>'
    d = latest["report_date"]
    days = (today - d).days if isinstance(d, date) else None
    late = days is not None and days > STALE_DAYS
    run = f' ({latest["run"]})' if latest["run"] else ""   # the date is the key; the issue label only as printed
    said = f"{d}{run}, {days} days ago" if days is not None else "date not stated"
    return (f'<div class="{"cr-late" if late else "k"}">Last report: {esc(said)}'
            f'{" — a weekly report is overdue" if late else ""}</div>')


def _status_list(reports: list[dict]) -> str:
    if not reports:
        return ""
    words = {ingest.WAITING: "waiting for its reading", ingest.OK: "read, every cell checked",
             ingest.ISSUES: "read, some cells rejected", ingest.UNREADABLE: "reading could not be checked",
             ingest.OTHER_LAYOUT: "unreadable: a different layout, not read in this slice"}
    items = []
    for r in reports:
        line = f'{esc(r["file_name"])}: {esc(words.get(r["status"], r["status"]))}'
        if r["status"] == ingest.ISSUES:
            line += f' ({esc(r["rejected"])} of {esc(r["cells"])} cells rejected)'
        if r["reason"]:
            line += f' — {esc(r["reason"])}'
        items.append(f"<li>{line}</li>")
    items = "".join(items)
    return f'<details class="cr-files"><summary>{len(reports)} report files</summary><ul>{items}</ul></details>'


def render_html(data: dict, today: date | None = None) -> str:
    today = today or calendar.today_ny()
    sections = "".join(_section(k, data["cells"]) for k in extract.SECTIONS) if data["latest"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{TITLE}</title><script>{THEME_JS}</script><style>{THEME_CSS}{_CSS}{ai_debt.CSS}</style></head>
<body><main class="cr">
<header><h1>{TITLE}</h1><span class="sub">The weekly US credit report, each value checked against the
report's own page.</span>{_age_line(data["latest"], today)}</header>
{_HELP}
{sections}
{_status_list(data["reports"])}
{ai_debt.render(data.get("ai_debt"))}
{own_debt.render(data.get("own_debt"))}
</main></body></html>"""


_HELP = help_html(
    "A weekly US credit market report arrives as a PDF. A reading of it is stored cell by cell, and every value is "
    "checked against the text of the page it came from; a value that is not on its page is not shown, and the reason "
    "is. Three sections for now: credit spreads, Treasury yields and the curve, and the week-over-week differences. "
    "<b>Fetch</b> has EVREN read up to four waiting reports (#2346), then stores the reports and readings "
    "that arrived since the last pass; <b>Refresh</b> re-reads the "
    "stored rows. Below it, the AI infrastructure debt that US registered funds hold, from TickerInside's N-PORT file "
    "(CC BY 4.0, fetched by the builder), beside the high-yield and investment-grade spreads of the market store (#1753). "
    "Under it, our own count of the debt registered funds hold per listed company of the list, from SEC N-PORT "
    "(#1753, #1925), beside the company's total debt from its own filings. Nothing here is a forecast or advice. Issue #63.")

_CSS = """
.cr{max-width:960px;margin:0 auto;padding:16px}
.cr h1{margin:0 0 4px}.cr .sub{color:var(--muted);font-size:13px;display:block;margin-bottom:8px}
.cr h2{font-size:15px;margin:20px 0 8px}
.cr .k{color:var(--muted);font-size:12px}
.cr-late,.cr-wait,.cr-bad{color:var(--amber);font-size:13px}
.cr-t{width:100%;border-collapse:collapse;font-size:13px}
.cr-t th,.cr-t td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--border);vertical-align:top}
.cr-files{margin-top:20px;font-size:13px}.cr-files summary{min-height:44px;display:flex;align-items:center;cursor:pointer}
@media (max-width:640px){.cr-t thead{display:none}.cr-t tr{display:block;padding:8px 0;border-bottom:1px solid var(--border)}
.cr-t td{display:block;border:0;padding:2px 0}}
"""
