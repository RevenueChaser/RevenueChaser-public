"""One pass over the inbox: each weekly PDF and its reading into ``boards/credit_report.duckdb`` (#63).

A file's identity is the sha256 of its bytes, so a PDF dropped twice (or renamed) is one row; the sha256 is the
stored key because a PDF waiting for its reading has no date yet. The report's key on the board is its date, which
``extract.check`` reads from the PDF's own page, and the board orders reports by it. A PDF with no
``<sha256>.extract.json`` beside it is stored as ``waiting``; one with a reading is checked cell by cell
(``extract.check``) and stored as ``ok`` (every cell passed) or ``issues``, or as ``other_layout`` or ``unreadable``
with the reason. A reading is read again when its own bytes change, or the firewall's checks do: ``extract_sha256``
holds the reading's sha256 and ``extract.FIREWALL`` (``<sha256>:fw<n>``, #2520). Its cells then replace the report's
earlier cells in one transaction; an ``unreadable`` report is read again on every pass. Within one pass the PDFs are
taken oldest first by mtime and each stored report gets a later ``run_at``, so of two files of one report date the
newer PDF is the one stored last (#2521). A file changed
in the last ``SETTLE_SECONDS`` is left for the next pass, so a PDF still being copied in is never hashed half-way (a
file that is gone or cannot be read is left too, as ``could_not_read`` in the job's note); a reading passed in
``fresh`` (just written by the reader) skips that wait.

Page text comes from ``pdftotext -layout`` (poppler), the reader step 0b measured on homesrv; no Python PDF library
is added. The job writes only this board's file and reads nothing else of the store.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

from revenuechaser.core import rawstore
from revenuechaser.module_credit_report import extract

DB = "credit_report"
REPORTS, FIELDS = "credit_report_reports", "credit_report_fields"
INBOX_PARTS = ("inbox", "credit_report", "01_kredi_haftalik")
WAITING, OK, ISSUES, UNREADABLE = "waiting", "ok", "issues", "unreadable"
SETTLE_SECONDS = 60   # a file changed this recently may still be copying in; the next pass takes it
OTHER_LAYOUT = "other_layout"   # read, but in a layout outside ``extract.LAYOUTS``: listed, never shown as values


def inbox() -> Path:
    """``<RC_STORE_DIR>/inbox/credit_report/01_kredi_haftalik`` (Brain, 6 Dec 2026: this folder only)."""
    return Path(rawstore.STORE_DIR).joinpath(*INBOX_PARTS)


def inbox_stamp() -> tuple:
    """The inbox's files by name and mtime: what the board says of a report's next try also reads the reader's files,
    and a failed try writes one of those and no row."""
    stamp = []
    for p in sorted(inbox().glob("*")):
        try:
            stamp.append((p.name, p.stat().st_mtime_ns))
        except OSError:                  # gone since the listing
            stamp.append((p.name, None))
    return tuple(stamp)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_texts(pdf: Path) -> list[str]:
    """The PDF's text, one string per page (``pdftotext`` ends every page with a form feed)."""
    out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"],
                         capture_output=True, check=True, timeout=120).stdout.decode("utf-8")
    pages = out.split("\f")
    return pages[:-1] if pages and not pages[-1].strip() else pages


def _known() -> dict[str, dict]:
    rows = rawstore.query(f"SELECT sha256, status, extract_sha256 FROM {REPORTS}", db=DB)
    return {r["sha256"]: r for r in rows}


def ingest(folder: Path | None = None, read_pages=page_texts, *,
           fresh: set[Path] | frozenset = frozenset()) -> dict:
    """Store every PDF of ``folder`` not yet stored as it is now; returns counts per status of this pass.

    A reading path in ``fresh`` (written by this pass's reader) is not held back by the SETTLE_SECONDS check.
    """
    folder = Path(folder) if folder is not None else inbox()
    counts = {WAITING: 0, OK: 0, ISSUES: 0, UNREADABLE: 0, OTHER_LAYOUT: 0, "unchanged": 0, "settling": 0,
              "could_not_read": 0}
    if not folder.is_dir():
        return counts
    known = _known()
    run_id, now = rawstore.writer_run_id(), time.time()
    stored = 0
    work: list[tuple[float, str, Path]] = []
    for pdf in folder.glob("*.pdf"):
        try:
            work.append((pdf.stat().st_mtime, pdf.name, pdf))
        except OSError:                  # gone since the listing: the next pass looks again
            counts["could_not_read"] += 1
    for mtime, _, pdf in sorted(work):
        if now - mtime < SETTLE_SECONDS:
            counts["settling"] += 1
            continue
        try:
            sha = _sha256(pdf)
            reading = folder / f"{sha}.extract.json"
            read_already = reading.is_file()
            if read_already and reading not in fresh and now - reading.stat().st_mtime < SETTLE_SECONDS:
                counts["settling"] += 1
                continue
            reading_sha = _sha256(reading) if read_already else None
        except OSError:                  # one file that cannot be read never stops the others (#2352 F11)
            counts["could_not_read"] += 1
            continue
        before = known.get(sha) or {}
        at = now + 0.001 * stored   # strictly later per stored report: the board breaks a date tie on it (#2521)
        report = {"sha256": sha, "file_name": pdf.name, "run": None, "report_date": None, "pages": None,
                  "status": WAITING, "cells": 0, "rejected": 0, "reason": None, "extract_sha256": None,
                  "run_id": run_id, "run_at": at}
        if reading_sha is None:
            if before:
                counts["unchanged"] += 1
            else:
                rawstore.write_rows(REPORTS, [report])
                known[sha] = report
                stored += 1
                counts[WAITING] += 1
            continue
        report["extract_sha256"] = f"{reading_sha}:fw{extract.FIREWALL}"
        # An unreadable report is read again on every pass: the cause (a missing pdftotext, a timeout) may be gone.
        if before.get("extract_sha256") == report["extract_sha256"] and before.get("status") != UNREADABLE:
            counts["unchanged"] += 1
            continue
        rows: list[dict] = []
        try:
            pages = read_pages(pdf)
            meta, rows = extract.check(json.loads(reading.read_text(encoding="utf-8")), pages)
            if not rows:   # an empty reading is no reading: never "read" over the last report with cells (#2254 F6)
                raise ValueError("the reading has no cells")
            report.update(meta, pages=len(pages), cells=len(rows),
                          rejected=sum(r["status"] != extract.OK for r in rows))
            report["status"] = ISSUES if report["rejected"] else OK
        except extract.OtherLayout as exc:
            report.update(status=OTHER_LAYOUT, reason=str(exc)[:500])
        except (ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError) as exc:
            report.update(status=UNREADABLE, reason=f"{type(exc).__name__}: {exc}"[:500])
        cells = [dict(r, sha256=sha, seq=i, run_id=run_id, run_at=at) for i, r in enumerate(rows)]

        def write(tx, report=report, cells=cells, sha=sha):
            tx.execute(f"DELETE FROM {FIELDS} WHERE sha256 = ?", [sha])
            if cells:
                tx.write_rows(FIELDS, cells)
            tx.write_rows(REPORTS, [report])

        rawstore.atomic(write, db=DB)
        known[sha] = report   # the same bytes under a second name are this report, not a new one
        stored += 1
        counts[report["status"]] += 1
    return counts
