"""The Credit report board's page (#63): one weekly report's three sections as stored, and the weeks side by side.
A report with no values on the board says why under the head, and when it is tried again (#1834 N5).

The newest report is shown unless ``week`` (``?week=yyyy-mm-dd``) names another read one.

Read-only and rendered in memory on every load, like LEAPS and Watch lists: it reads ``credit_report_reports`` and
``credit_report_fields`` in ``boards/credit_report.duckdb`` and writes nothing. Every value is shown in its unit's
rule (#2412) with the token as printed in its title and its page; a rejected cell shows its reason instead of a value, so a reading that failed its check
is visible and never looks like an empty week.
"""
from __future__ import annotations

import re
from datetime import date

from revenuechaser.core import calendar, rawstore
from revenuechaser.core.html_safe import esc
from revenuechaser.core.reporting_common import THEME_CSS, THEME_JS, help_html
from revenuechaser.module_credit_report import ai_debt, extract, ingest, numbers, own_debt, reader

TITLE = "Credit Report"
# The page's own words are English (core/tests/test_board_text_is_english.py); the report's section numbers stay.
SUB = "The weekly US credit report, each value checked against the\nreport's own page."
SECTION_TITLES = {"credit_spreads": "Credit spreads (section 1)", "treasury_curve": "Treasury and curve (sections 2-3)",
                  "week_diff": "Changes from last week"}
STALE_DAYS = 8   # a weekly report older than this is overdue
SKIPPED = (ingest.WAITING, ingest.UNREADABLE, ingest.OTHER_LAYOUT)   # stored, with no value on the board
TREND_WEEKS = 12   # shortcut: the newest weeks that fit 1187 px; older ones stay in the picker

# What a row label is about, by general credit words: each report words its labels its own way.
_ABOUT = {k: re.compile(v, re.IGNORECASE) for k, v in {
    "hy": r"yüksek getirili|\bHY\b", "ig": r"yatırım yapılabilir|\bIG\b",
    "bbb": r"\bBBB\b", "bb": r"\bBB\b", "ccc": r"\bCCC\b",
    "3m": r"\b(3|üç) ay", "2y": r"\b(2|iki) yıl", "10y": r"\b(10|on) yıl", "30y": r"\b(30|otuz) yıl"}.items()}

# The weeks table: row name, unit, and what the row is about; a difference is about two things.
TREND = (
    ("High yield spread", "bp", {"hy"}),
    ("Investment grade spread", "bp", {"ig"}),
    ("BBB spread", "bp", {"bbb"}),
    ("CCC spread", "bp", {"ccc"}),
    ("High yield − investment grade", "bp", {"hy", "ig"}),
    ("CCC − high yield", "bp", {"ccc", "hy"}),
    ("3-month yield", "pct", {"3m"}),
    ("2-year yield", "pct", {"2y"}),
    ("10-year yield", "pct", {"10y"}),
    ("30-year yield", "pct", {"30y"}),
    ("10-year − 3-month", "bp", {"10y", "3m"}),
    ("10-year − 2-year", "bp", {"10y", "2y"}),
)


def _about(label: str) -> frozenset:
    return frozenset(k for k, word in _ABOUT.items() if word.search(label))


def _trend(weeks: list[dict]) -> list[dict]:
    """Per ``TREND`` row its value in each of ``weeks``: the level of the newest observation day the report prints.

    A table prints a level and its change under one label. When the level fails its check nothing else of that label may
    stand in for it: the week's cell is then the rejected one, shown as "not shown".
    """
    if not weeks:
        return []
    marks = ",".join("?" * len(weeks))
    rows = rawstore.query(
        f"SELECT sha256, item, printed, value, unit, asof_date, status FROM {ingest.FIELDS} "
        f"WHERE sha256 IN ({marks}) AND (status <> ? OR value IS NOT NULL) "
        "AND section IN ('credit_spreads', 'treasury_curve') "
        # a table prints the level before its change, so of one day's cells the first is the level
        "ORDER BY asof_date DESC NULLS LAST, seq", [*(w["sha256"] for w in weeks), extract.OK], db=ingest.DB)
    day = {w["sha256"]: w["report_date"] for w in weeks}
    first: dict[tuple, dict] = {}
    rejected: dict[tuple, dict] = {}   # whatever its unit: a rejected cell's unit may be the wrong part
    for r in rows:
        if r["asof_date"] and (day[r["sha256"]] - r["asof_date"]).days >= 7:
            continue   # the previous report's column, printed beside this week's
        about = _about(r["item"])
        if len(about) == 1 and (r["printed"] or "").strip()[:1] in ("+", "-", "−"):
            continue   # a signed token is a change; only a difference of two levels has a sign
        if r["status"] != extract.OK:
            rejected.setdefault((r["sha256"], about), r)
        else:
            first.setdefault((r["sha256"], about, r["unit"]), r)
    return [{"name": name, "unit": unit,
             "cells": [rejected.get((w["sha256"], frozenset(about))) or first.get((w["sha256"], frozenset(about), unit))
                       for w in weeks]} for name, unit, about in TREND]


def report(week: str | None = None) -> dict:
    """The read report of ``week`` (the newest when absent or unknown), the weeks table and every report's status."""
    reports = rawstore.query(
        f"SELECT sha256, file_name, run, report_date, status, cells, rejected, reason FROM {ingest.REPORTS} "
        # two files of one report date: the one stored last is the newer reading (#2254 F7)
        "ORDER BY report_date DESC NULLS LAST, run_at DESC NULLS LAST, file_name DESC", db=ingest.DB)
    read = [r for r in reports if r["status"] in (ingest.OK, ingest.ISSUES)]
    weeks: dict = {}
    for r in read:
        weeks.setdefault(str(r["report_date"]), r)   # one report a date: the one stored last
    shown = weeks.get(week or "") or (read[0] if read else None)
    newest = list(weeks.values())[:TREND_WEEKS][::-1]   # oldest on the left
    cells = []
    if shown:
        cells = rawstore.query(
            f"SELECT section, item, col, printed, value, text, unit, asof_date, page, status, reason "
            f"FROM {ingest.FIELDS} "
            "WHERE sha256 = ? ORDER BY seq", [shown["sha256"]], db=ingest.DB)
    unread = [r for r in reports if r["status"] in SKIPPED]
    skipped = [{"report": r, **after} for r, after in zip(unread, reader.next_tries(unread))]
    return {"reports": reports, "skipped": skipped, "latest": read[0] if read else None, "shown": shown,
            "weeks": list(weeks.values()), "trend_weeks": newest, "trend": _trend(newest), "cells": cells}


def payload(week: str | None = None) -> dict:
    """What the page draws: :func:`report` of ``week`` and the two debt sections, which no week changes."""
    return {**report(week), "ai_debt": ai_debt.payload(), "own_debt": own_debt.payload()}


def cell_words(c: dict) -> dict:
    """One stored cell as words: ``value``, the ``unit`` printed after it, its hover text and its day; a rejected cell
    has its reason as the value and ``bad``."""
    if c["status"] != extract.OK:
        return {"value": f'not shown: {c["reason"] or ""}', "unit": "", "title": "", "asof": "", "bad": True}
    asof = str(c["asof_date"]) if c["asof_date"] else "—"
    if c["printed"] is not None and c.get("value") is not None and c["unit"] in numbers.SHOW:
        return {"value": numbers.show(c["value"], c["unit"], c["printed"]), "unit": "",
                "title": f'as printed: {c["printed"]}', "asof": asof, "bad": False}
    shown = c["printed"] if c["printed"] is not None else c["text"]
    return {"value": "" if shown is None else str(shown),
            "unit": c["unit"] if c["printed"] is not None and c["unit"] else "", "title": "", "asof": asof, "bad": False}


def _cell(c: dict) -> str:
    w = cell_words(c)
    if w["bad"]:
        return f'<td class="cr-bad" colspan="2">{esc(w["value"])}</td>'
    title = f' title="{esc(w["title"])}"' if w["title"] else ""
    unit = f' <span class="k">{esc(w["unit"])}</span>' if w["unit"] else ""
    return f'<td{title}>{esc(w["value"])}{unit}</td><td><span class="k">{esc(w["asof"])}</span></td>'


NO_SECTION = "This section is not in the reading."
NO_REPORT = "No report has been read yet."


def _section(key: str, cells: list[dict]) -> str:
    rows = "".join(f'<tr><td>{esc(c["item"])}</td><td>{esc(c["col"])}</td>{_cell(c)}'
                   f'<td class="k">p. {esc(c["page"])}</td></tr>' for c in cells if c["section"] == key)
    body = (f'<table class="cr-t"><thead><tr><th>Item</th><th>Column</th><th>Value</th><th>As of</th>'
            f'<th>Page</th></tr></thead><tbody>{rows}</tbody></table>') if rows else \
        f'<div class="cr-wait">{NO_SECTION}</div>'
    return f'<section><h2>{esc(SECTION_TITLES[key])}</h2>{body}</section>'


def age_words(latest: dict, today: date) -> tuple[str, bool]:
    """How old the newest report is, and whether a weekly report is overdue."""
    d = latest["report_date"]
    days = (today - d).days if isinstance(d, date) else None
    late = days is not None and days > STALE_DAYS
    run = f' ({latest["run"]})' if latest["run"] else ""   # the date is the key; the issue label only as printed
    said = f"{d}{run}, {days} days ago" if days is not None else "date not stated"
    return f'Last report: {said}{" — a weekly report is overdue" if late else ""}', late


def _age_line(latest: dict | None, today: date) -> str:
    if latest is None:
        return f'<div class="cr-wait">{NO_REPORT}</div>'
    said, late = age_words(latest, today)
    return f'<div class="{"cr-late" if late else "k"}">{esc(said)}</div>'


def week_label(w: dict) -> str:
    """A report in the picker: its date, and its issue label where it prints one."""
    return f'{w["report_date"] or ""}{" · " + w["run"] if w["run"] else ""}'


def _picker(weeks: list[dict], shown: dict | None) -> str:
    """The week picker; it reloads the page with ``?week=``, as Watch lists does with ``?list=``."""
    if not weeks:
        return ""
    options = "".join(
        f'<option value="{esc(w["report_date"])}"{" selected" if shown and w["sha256"] == shown["sha256"] else ""}>'
        f'{esc(week_label(w))}</option>' for w in weeks)
    return (f'<form class="cr-pick" method="get"><label for="cr-week">Report week</label>'
            f'<select id="cr-week" name="week" onchange="this.form.submit()">{options}</select><noscript><button>Show</button></noscript></form>')


TREND_TITLE = "Week by week"


def trend_words(c: dict | None) -> dict | None:
    """One cell of the weeks table as words, or None where the report has no such level."""
    if c is None:
        return None
    if c.get("status", extract.OK) != extract.OK:
        return {"value": "not shown", "title": "a cell of this row failed its check", "bad": True}
    shown_as = numbers.show(c["value"], c["unit"], c["printed"]).removesuffix(" bp").removesuffix("%")
    asof = f', as of {c["asof_date"]}' if c.get("asof_date") else ""
    # a level: some layouts print its plus, some do not
    return {"value": shown_as.removeprefix("+"), "title": f'as printed: {c["printed"] or ""}{asof}', "bad": False}


def _trend_html(trend: list[dict], weeks: list[dict], shown: dict | None) -> str:
    if not trend:
        return ""
    on = [bool(shown) and w["sha256"] == shown["sha256"] for w in weeks]
    head = "".join(f'<th scope="col"{" class=on aria-current=true" if o else ""} title="{esc(w["report_date"])}">{w["report_date"]:%d %b}</th>'
                   for w, o in zip(weeks, on))

    def cell(c: dict | None, o: bool) -> str:
        mark = " class=on" if o else ""
        w = trend_words(c)
        if w is None:
            return f'<td{mark}>—</td>'
        said = f'<span class="cr-bad">{w["value"]}</span>' if w["bad"] else esc(w["value"])
        return f'<td{mark} title="{esc(w["title"])}">{said}</td>'

    rows = "".join(f'<tr><th scope="row">{esc(t["name"])} <span class="k">{"%" if t["unit"] == "pct" else "bp"}</span></th>'
                   f'{"".join(cell(c, o) for c, o in zip(t["cells"], on))}</tr>' for t in trend)
    return (f'<section><h2>{TREND_TITLE}</h2><div class="cr-scroll"><table class="cr-w"><thead><tr><th scope="col">By report date</th>'
            f'{head}</tr></thead><tbody>{rows}</tbody></table></div></section>')


def status_words(reports: list[dict]) -> list[str]:
    """Every report file with its reading's state, and why where it says so."""
    words = {ingest.WAITING: "waiting for its reading", ingest.OK: "read, every cell checked",
             ingest.ISSUES: "read, some cells rejected", ingest.UNREADABLE: "reading could not be checked",
             ingest.OTHER_LAYOUT: "unreadable: a layout that is not read"}
    items = []
    for r in reports:
        line = f'{r["file_name"]}: {words.get(r["status"], r["status"])}'
        if r["status"] == ingest.ISSUES:
            line += " ({} of {} cells rejected)".format(*("" if r[k] is None else r[k] for k in ("rejected", "cells")))
        if r["reason"]:
            line += f' — {r["reason"]}'
        items.append(line)
    return items


#: What the next reading pass does with a skipped report (``reader.next_tries``).
_NEXT = {"read": "next try: the next reading pass", "check": "next try: the next reading pass checks its stored reading",
         "nothing": "no next try while its reading stays the same",
         "left": "no next try: it waits for a reading by hand or a new version of the reader",
         "gone": "no next try: its PDF is not in the inbox"}


def skipped_words(skipped: list[dict]) -> dict:
    """The reports that show no values (#1834 N5): a ``head``, and a line each with the reason and the next try. Both are
    empty when every report is read. No day is named, because no timer starts the pass."""
    if not skipped:
        return {"head": "", "lines": []}
    lines = []
    for s in skipped:
        line = status_words([s["report"]])[0]
        if s["failures"]:
            line += f' ({s["failures"]} of {reader.MAX_TRIES} tries failed, the last: {s["error"] or "no reason stored"})'
        lines.append(f'{line} · {_NEXT[s["does"]]}')
    count = f'{len(lines)} report{"" if len(lines) == 1 else "s"} not shown'
    return {"head": f"{count}. A reading pass is started by hand and reads up to {reader.MAX_REPORTS} reports.", "lines": lines}


def _skipped_html(skipped: list[dict]) -> str:
    w = skipped_words(skipped)
    if not w["lines"]:
        return ""
    return f'<div class="cr-wait">{esc(w["head"])}<ul>{"".join(f"<li>{esc(line)}</li>" for line in w["lines"])}</ul></div>'


def _status_list(reports: list[dict]) -> str:
    if not reports:
        return ""
    items = "".join(f"<li>{esc(line)}</li>" for line in status_words(reports))
    return f'<details class="cr-files"><summary>{len(reports)} report files</summary><ul>{items}</ul></details>'


def render_html(data: dict, today: date | None = None) -> str:
    today = today or calendar.today_ny()
    sections = "".join(_section(k, data["cells"]) for k in extract.SECTIONS) if data["latest"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{TITLE}</title><script>{THEME_JS}</script><style>{THEME_CSS}{_CSS}{ai_debt.CSS}</style></head>
<body><main class="cr">
<header><h1>{TITLE}</h1><span class="sub">{SUB}</span>{_age_line(data["latest"], today)}</header>
{_skipped_html(data.get("skipped") or [])}
{_HELP}
{_trend_html(data.get("trend") or [], data.get("trend_weeks") or [], data.get("shown"))}
{_picker(data.get("weeks") or [], data.get("shown"))}
{sections}
{_status_list(data["reports"])}
{ai_debt.render(data.get("ai_debt"))}
{own_debt.render(data.get("own_debt"))}
</main></body></html>"""


#: The help in three parts; v2 has its own words for the middle one, which speaks of v1's two buttons.
HELP_REPORT = (
    "A weekly US credit market report arrives as a PDF. A reading of it is stored cell by cell, and every value is "
    "checked against the text of the page it came from; a value that is not on its page is not shown, and the reason "
    "is. The weeks table shows each report's newest level, a dash where it finds none, \"not shown\" where "
    "a cell of that row failed its check, and the picker opens another week. Three sections for now: credit spreads, Treasury yields and the curve, and the week-over-week differences. ")
_HELP_JOBS = (
    "<b>Fetch</b> has EVREN read up to four waiting reports (#2346), then stores the reports and readings "
    "that arrived since the last pass; <b>Refresh</b> re-reads the "
    "stored rows. ")
HELP_DEBT = (
    "Below it, the AI infrastructure debt that US registered funds hold, from TickerInside's N-PORT file "
    "(CC BY 4.0, fetched by the builder), beside the high-yield and investment-grade spreads of the market store (#1753). "
    "Under it, our own count of the debt registered funds hold per listed company of the list, from SEC N-PORT "
    "(#1753, #1925), beside the company's total debt from its own filings. Nothing here is a forecast or advice. Issue #63.")
_HELP = help_html(HELP_REPORT + _HELP_JOBS + HELP_DEBT)

_CSS = """
body{margin:0;background:var(--bg);color:var(--fg);font-family:var(--font-sans);font-variant-numeric:tabular-nums}
.cr{max-width:960px;margin:0 auto;padding:16px}
.cr h1{margin:0 0 4px}.cr .sub{color:var(--muted);font-size:13px;display:block;margin-bottom:8px}
.cr h2{font-size:15px;margin:20px 0 8px}
.cr .k{color:var(--muted);font-size:12px}
.cr-late,.cr-wait,.cr-bad{color:var(--amber);font-size:13px}
.cr-t{width:100%;border-collapse:collapse;font-size:13px}
.cr-t th,.cr-t td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--border);vertical-align:top}
.cr-w{width:100%;border-collapse:collapse;table-layout:fixed;font-size:12.5px;font-variant-numeric:tabular-nums}
.cr-w th,.cr-w td{padding:6px 2px;text-align:center;white-space:nowrap;border-bottom:1px solid var(--border)}
.cr-w th{color:var(--muted);font-weight:600}.cr-w tbody th{color:var(--fg);font-weight:400}
.cr-w .cr-bad{white-space:normal;font-size:12px}
.cr-w tr>:first-child{width:216px;text-align:left}.cr-w tr>:last-child{text-align:right;padding-right:6px}
.cr-w .on{background:var(--accent-soft);color:var(--bright)}
.cr-scroll{overflow-x:auto}.cr-scroll .cr-w{min-width:860px}
.cr-pick{display:flex;align-items:center;gap:8px;margin-top:24px;font-size:13px}
.cr-pick select{height:32px;padding:0 8px;border:1px solid var(--input-border);border-radius:var(--r-sm);
background:var(--input-bg);color:var(--fg);font:inherit}
.cr-files{margin-top:20px;font-size:13px}.cr-files summary{min-height:44px;display:flex;align-items:center;cursor:pointer}
@media (max-width:640px){.cr-t thead{display:none}.cr-t tr{display:block;padding:8px 0;border-bottom:1px solid var(--border)}
.cr-t td{display:block;border:0;padding:2px 0}}
"""
