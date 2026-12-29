"""The weekly credit report's reader (#2346): EVREN writes the reading the board checks.

avo, 17 Dec 2026 02:54 ("A: EVREN ile çıkar"): the job ``credit_report.reading`` on EVREN (the free writer) reads
each waiting weekly PDF and writes its ``<sha256>.extract.json`` beside it; a hand-written reading still works. This
module never writes the board file (``boards/credit_report.duckdb``): ``ingest.py`` checks the reading and stores it,
and the firewall in ``extract.py`` alone decides what is shown (a cell must stand on its page; nothing is trusted).

Call shape: one map call over the whole report names the date, layout and section page ranges (MAP_SYSTEM,
MAP_TOKENS); then one call per section of ``extract.SECTIONS`` inside the map's range returns its cells
(SECTION_SYSTEM, SECTION_TOKENS). A number cell whose item label is not in its snippet is dropped here
(``extract.check_cell`` does not test the label). A reply that names no layout, no section range, no cells list or
no cell at all writes no reading, so the report waits for the next pass. Limits: at most MAX_REPORTS reports a pass,
MAX_ERRORS failed reports stop the pass, a report that failed MAX_TRIES times under this PROMPT_VERSION is left
(``<sha256>.reader.json`` counts them) so it cannot starve the others, and a paid
main writer is refused outright; a backup writer chosen on Settings reads while EVREN is busy or down (:mod:`core.llm_backup`),
and the reading names the models that wrote it.
A reading this job wrote under an older PROMPT_VERSION whose report is stored ``issues``, ``unreadable`` or
``other_layout`` is read again and replaced (#2521: a map that wrongly said "other" is asked again after a prompt
bump); a hand reading is never replaced.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from revenuechaser.core import llm_backup, llm_jobs, llm_writers
from revenuechaser.module_credit_report import extract, ingest

JOB = "credit_report.reading"
PROMPT_VERSION = "credit-reading-v4"   # v2: the token without its unit word; v3: SECTION_TOKENS 32000 (deploy run); v4: usd_tn
MAX_REPORTS = 4           # reports read a pass
MAX_ERRORS = 2            # failed reports that stop the pass
MAX_TRIES = 2             # failed readings of one report under one PROMPT_VERSION before it is left
MAP_TOKENS = 8192          # EVREN thinks inside max_tokens; news reading truncated at 4096 (#1950)
SECTION_TOKENS = 32000     # EVREN thinks inside max_tokens; at 16000 two section replies were cut (deploy run)

_SECTION_MEANINGS = {
    "credit_spreads": "credit spreads (section 1, Kredi Risk Primleri)",
    "treasury_curve": "Treasury yields and the curve (sections 2 and 3: the Treasury yields and curve section and the "
                      "curve dynamics section)",
    "week_diff": "changes from last week (Geçen Haftadan Farklar)",
}

MAP_SYSTEM = (
    "You read a weekly US credit market report (Turkish, from a PDF turned into page text) and return only one JSON "
    "object describing its structure. The page blocks are marked \"=== page N ===\". Answer with exactly these keys:\n"
    "- \"layout\": \"numbered\" if the report has the numbered sections \"1 Kredi Risk Primleri\", "
    "\"2 ...\" (Treasury yields and the curve), \"3 ...\" (a numbered yield-curve dynamics section); otherwise a short word "
    "such as \"other\".\n"
    "- \"report_date\": the report's date as YYYY-MM-DD.\n"
    "- \"date_page\": the page number (1-based) where the date is printed.\n"
    "- \"date_printed\": the date exactly as printed on that page, e.g. \"3 Ocak 2026\".\n"
    "- \"run\": the issue label exactly as printed, e.g. \"X1\", or null when none is printed.\n"
    "- \"sections\": an object with three keys, each a [first_page, last_page] list of 1-based page numbers or null:\n"
    "  \"credit_spreads\": section 1 (Kredi Risk Primleri).\n"
    "  \"treasury_curve\": sections 2 and 3 (the Treasury yields and curve section, and the curve dynamics section).\n"
    "  \"week_diff\": \"Geçen Haftadan Farklar\".\n"
    "A section not in the report is null. Copy dates and labels as printed; never invent a value, a date or a page: "
    "null is the answer over a guess."
)

SECTION_SYSTEM = (
    "You read one section of a Turkish weekly US credit market report and return its printed cells as one JSON "
    "object {\"cells\": [...]}. For every number in the section's tables, one cell per row and column, each number "
    "cell is exactly: {\"section\": \"<the given section key>\", \"item\": \"<row label as printed>\", "
    "\"column\": \"<column header as printed>\", \"printed\": \"<number token exactly as printed, with its sign and "
    "percent sign but never its unit word, e.g. -%0,25, or +11 where the page prints +11 bp, or 1.234,5>\", \"unit\": \"<unit>\", \"asof_date\": \"YYYY-MM-DD\" or null, "
    "\"page\": N, \"snippet\": \"<a verbatim span of that page, at most 300 characters, that contains the item label "
    "and the token>\"}. For week_diff prose cells, return {\"section\": \"week_diff\", \"item\": ..., "
    "\"column\": ..., \"text\": \"<sentence exactly as printed>\", \"page\": N, "
    "\"snippet\": \"<verbatim span containing the text>\"} "
    "with no printed and no unit. Copy what is printed, never convert or round. The unit is \"pct\" if and only if "
    "the token has a % sign; use \"bp\" for basis points. Never write a dot thousands group in a pct or ratio token. "
    "A value that is not printed is left out, never guessed. Keep a Turkish decimal comma as printed. The unit is "
    "one of: " + ", ".join(extract.UNITS) + "."
)


# "+5 bp", "25 bp'lik", "25 baz puanlık": the unit word and its Turkish suffix after a token
_UNIT_WORD = re.compile(r"\s*(?:bps?|baz\s+puan)\w*(?:['’]\w+)?\.?\s*$", re.IGNORECASE)


def pages_text(pages: list[str], first: int = 1, last: int | None = None) -> str:
    """The pages ``first..last`` (1-based, inclusive) as page blocks, the same text the firewall checks."""
    if last is None:
        last = len(pages)
    return "".join(f"=== page {n} ===\n{pages[n - 1]}\n" for n in range(first, last + 1))


def _ask(client, model, system: str, user: str, max_tokens: int) -> dict:
    reply = client.complete(system, user, model=model, max_tokens=max_tokens, json_mode=True,
                            use_cache=False, prompt_version=PROMPT_VERSION)
    try:
        got = json.loads(reply)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"the reply is not JSON: {exc}") from exc
    if not isinstance(got, dict):
        raise ValueError("the reply is not a JSON object")
    return got


def _page_range(value, count: int) -> tuple[int, int] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    first, last = value
    if not (isinstance(first, int) and isinstance(last, int)
            and not isinstance(first, bool) and not isinstance(last, bool)):
        return None
    if 1 <= first <= last <= count:
        return first, last
    return None


def _flatten(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _meta(model: str, calls: int, dropped: int, at: float) -> dict:
    return {"job": JOB, "model": model, "prompt_version": PROMPT_VERSION, "calls": calls,
            "dropped": dropped, "at": at}


def read_report(pdf: Path, pages: list[str], client, model) -> dict:
    """The reading of one report: the map call, then one call per section of ``extract.SECTIONS``."""
    wrote: list[str] = []

    def by() -> str:                      # a writer with a backup may have changed models between two calls
        return ", ".join(dict.fromkeys(wrote))

    layout_map = _ask(client, model, MAP_SYSTEM, pages_text(pages), MAP_TOKENS)
    wrote.append(getattr(client, "last_model", "") or model)
    calls = 1
    layout = layout_map.get("layout")
    if not isinstance(layout, str) or not layout.strip():
        raise ValueError("the map names no layout")
    layout = layout.strip().lower()
    if layout != extract.LAYOUT:
        if layout in extract.LAYOUTS:   # a hand reading's word; from the map it is still a report this reader cannot read
            layout = f"other ({layout})"
        return {"schema": extract.SCHEMA, "report": {"layout": str(layout)}, "cells": [],
                "reader": _meta(by(), calls, 0, time.time())}
    sections = layout_map.get("sections")
    if not isinstance(sections, dict):
        sections = {}
    spans = {key: _page_range(sections.get(key), len(pages)) for key in extract.SECTIONS}
    if not any(spans.values()):
        raise ValueError("the map names no section page range")
    report = dict({key: layout_map.get(key) for key in ("report_date", "date_page", "date_printed", "run")},
                  layout=layout)
    extract.check({"schema": extract.SCHEMA, "report": report, "cells": []}, pages)   # the date before the calls
    cells: list[dict] = []
    dropped = 0
    for key, span in spans.items():
        if span is None:
            continue
        first, last = span
        user = (f"Section key: {key}\n"
                f"Pages: {first}-{last}\n"
                f"Meaning: {_SECTION_MEANINGS[key]}\n\n"
                f"{pages_text(pages, first, last)}")
        reply = _ask(client, model, SECTION_SYSTEM, user, SECTION_TOKENS)
        wrote.append(getattr(client, "last_model", "") or model)
        calls += 1
        got = reply.get("cells")
        if not isinstance(got, list):
            raise ValueError(f"the {key} reply has no cells list")
        for cell in got:
            if not isinstance(cell, dict):
                continue
            cell = dict(cell, section=key)
            if isinstance(cell.get("printed"), str):   # "+5 bp" is the token "+5"; the firewall still finds it
                cell["printed"] = _UNIT_WORD.sub("", cell["printed"].strip()).strip()
            if cell.get("printed") is not None:
                item = cell.get("item")
                snippet = cell.get("snippet")
                label = _flatten(item) if isinstance(item, str) else ""
                text = _flatten(snippet) if isinstance(snippet, str) else ""
                if not label or label not in text:
                    dropped += 1
                    continue
            cells.append(cell)
    if not cells:
        raise ValueError("the reading has no cells")
    result = {
        "schema": extract.SCHEMA,
        "report": report,
        "cells": cells,
        "reader": _meta(by(), calls, dropped, time.time()),
    }
    _, rows = extract.check(result, pages)
    if not any(r["status"] == extract.OK for r in rows):
        raise ValueError("the firewall rejected every cell")   # a counted try, never a reading that hides the last
    return result


def _waiting_left(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    waiting = set()
    for pdf in sorted(folder.glob("*.pdf")):
        try:
            sha = ingest._sha256(pdf)
        except OSError:
            continue
        if not (folder / f"{sha}.extract.json").exists():
            waiting.add(sha)              # two copies of one PDF are one report
    return len(waiting)


def _write_reading(path: Path, result: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _tried(path: Path) -> tuple[int, str | None]:
    """Failed readings of this report under this PROMPT_VERSION, and what the last one said."""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0, None
    ok = isinstance(got, dict) and got.get("prompt_version") == PROMPT_VERSION and isinstance(got.get("failures"), int)
    return (got["failures"], got.get("error")) if ok else (0, None)


def _stale(reading: Path, status: str | None) -> bool:
    """A machine reading of an older prompt whose report did not pass whole, or was read as another layout, is read
    again; a hand reading never."""
    if status not in (ingest.ISSUES, ingest.UNREADABLE, ingest.OTHER_LAYOUT):
        return False
    try:
        meta = json.loads(reading.read_text(encoding="utf-8")).get("reader")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(meta, dict) and meta.get("job") == JOB and meta.get("prompt_version") != PROMPT_VERSION


def _inbox_shas(folder: Path) -> set[str]:
    shas = set()
    for pdf in folder.glob("*.pdf"):
        try:
            shas.add(ingest._sha256(pdf))
        except OSError:                   # gone since the listing
            continue
    return shas


def next_tries(reports: list[dict], folder: Path | None = None) -> list[dict]:
    """What the next pass does with each stored report that shows no values, from the files :func:`run` and
    ``ingest.ingest`` decide on: ``does`` is ``read`` (a new reading), ``check`` (the reading beside it is checked),
    ``nothing`` (the same reading gives the same answer), ``left`` (its tries are used up) or ``gone`` (its PDF is not
    in the inbox; a PDF is its bytes and not its name, as for the pass); ``failures`` counts the tries used under this
    PROMPT_VERSION, ``error`` is the last one's."""
    folder = Path(folder) if folder is not None else ingest.inbox()
    here = _inbox_shas(folder) if reports else set()
    out = []
    for report in reports:
        sha = report["sha256"]
        reading = folder / f"{sha}.extract.json"
        failures, error = _tried(folder / f"{sha}.reader.json")
        if sha not in here:
            does = "gone"
        elif (not reading.is_file() or _stale(reading, report["status"])) and failures < MAX_TRIES:
            does = "read"
        elif not reading.is_file():
            does = "left"
        else:
            does = "nothing" if report["status"] == ingest.OTHER_LAYOUT else "check"
        out.append({"does": does, "failures": failures, "error": error})
    return out


def _passed(reading: dict, pages: list[str]) -> int:
    """Cells of a reading the firewall lets through; 0 for a reading it refuses whole or another layout."""
    try:
        return sum(r["status"] == extract.OK for r in extract.check(reading, pages)[1])
    except ValueError:
        return 0


def run(folder: Path | None = None, read_pages=None, max_reports: int | None = None) -> dict:
    """Read the waiting weekly PDFs of ``folder`` and write their readings; never raises for a writer or file error."""
    folder = Path(folder) if folder is not None else ingest.inbox()
    pages_of = ingest.page_texts if read_pages is None else read_pages
    limit = MAX_REPORTS if max_reports is None else int(max_reports)
    provider, model = llm_jobs.pair(JOB)
    out = {"written": 0, "failed": 0, "waiting_left": 0, "stopped": None, "error": None,
           "provider": provider, "model": model, "calls": 0, "dropped": 0, "left": 0, "written_files": []}
    if llm_writers.get(provider).paid:
        out["stopped"] = "credit_report.reading runs on EVREN only"
        out["waiting_left"] = _waiting_left(folder)
        return out
    client = llm_backup.Writer(JOB)
    if not folder.is_dir():
        return out
    try:
        known = ingest._known()
    except Exception:  # noqa: BLE001 -- no board file yet: nothing stored to read again
        known = {}
    attempts = 0
    seen: set[str] = set()
    for pdf in sorted(folder.glob("*.pdf")):
        if attempts >= limit:
            break
        try:
            if time.time() - pdf.stat().st_mtime < ingest.SETTLE_SECONDS:
                continue
            sha = ingest._sha256(pdf)
        except OSError as exc:
            attempts += 1
            out["failed"] += 1
            out["error"] = str(exc)
            if out["failed"] >= MAX_ERRORS:
                out["stopped"] = f"{out['failed']} reports failed, the last: {exc}"
                break
            continue
        if sha in seen:                   # a copy of a PDF already tried this pass
            continue
        seen.add(sha)
        reading = folder / f"{sha}.extract.json"
        tries = folder / f"{sha}.reader.json"
        status = (known.get(sha) or {}).get("status")
        stale = reading.exists() and _stale(reading, status)
        if reading.exists() and not stale:
            continue
        if _tried(tries)[0] >= MAX_TRIES:
            out["left"] += 1
            continue
        attempts += 1
        try:
            pages = pages_of(pdf)
            result = read_report(pdf, pages, client, model)
            if reading.exists() and not _stale(reading, status):   # a hand reading arrived during the calls: it wins
                continue
            if stale and _passed(result, pages) < _passed(json.loads(reading.read_text(encoding="utf-8")), pages):
                raise ValueError("the new reading passes fewer cells than the one it would replace")
            _write_reading(reading, result)
        except (llm_jobs.AuthError, llm_jobs.PeakHours, llm_jobs.BudgetSpent, llm_jobs.TransientError,
                OSError) as exc:
            # the writer or the box, not this report: no try is counted, the next pass reads it again
            out["stopped"] = str(exc)
            break
        except (llm_jobs.Error, ValueError, subprocess.SubprocessError) as exc:   # this report's own fault
            out["failed"] += 1
            out["error"] = str(exc)
            try:
                _write_reading(tries, {"prompt_version": PROMPT_VERSION, "failures": _tried(tries)[0] + 1,
                                       "error": str(exc)[:300]})
            except OSError:
                pass
            if out["failed"] >= MAX_ERRORS:
                out["stopped"] = f"{out['failed']} reports failed, the last: {exc}"
                break
            continue
        out["written"] += 1
        out["written_files"].append(reading)
        meta = result.get("reader") if isinstance(result.get("reader"), dict) else {}
        out["calls"] += int(meta.get("calls") or 0)
        out["dropped"] += int(meta.get("dropped") or 0)
    out["provider"], out["model"] = client.pair
    out["waiting_left"] = _waiting_left(folder)
    return out
