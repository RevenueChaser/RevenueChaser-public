"""The SEC's daily company index as a stand-in for its daily master index (#2075).

Kept out of ``base.py`` on purpose: that file is part of the shared build fingerprint (``dirty.SHARED_FILES``), and a
change to it rebuilds every kind whole.
"""
from __future__ import annotations

import re

from .base import SourceError

# Since 7 Dec 2026 the daily ``master.<day>.idx`` answers the bucket's 403 for every open day, while
# ``company.<day>.idx`` of the same day answers 200 (#2075, measured 11 Dec 2026). The company index lists the same
# filings: on 4 Dec, when both answered, 3,637 rows each, row for row the same CIK, form, date filed and file name.
# It is sorted by company name in fixed-width columns and cuts a name at 60 characters. A reader asks ``master``
# first and, when the bucket holds no such object, the day's company index, rewritten into the master's lines so
# every parser and raw file keep one shape.
MASTER_HEADER = "CIK|Company Name|Form Type|Date Filed|File Name"
_COMPANY_ROW = re.compile(r"^(?P<head>.*\S)\s+(?P<cik>\d+)\s+(?P<filed>\d{8})\s+(?P<file>edgar/\S+)\s*$")


def company_index_url(master_url: str) -> str:
    """The daily company index of the same day as a daily master index URL."""
    return master_url.replace("/master.", "/company.")


def company_as_master(body: bytes) -> bytes:
    """A daily ``company.<day>.idx`` rewritten as a ``master.<day>.idx``: ``CIK|Company Name|Form Type|Date
    Filed|File Name`` per filing under the master's header. The form starts at the header's ``Form Type`` column; the
    CIK, date and file name are read from the line's end, because a long form (``SCHEDULE 13G/A``) pushes them right.
    ``SourceError`` when the body is not the company index."""
    col, rows = None, []
    for line in body.decode("latin-1").splitlines():
        if col is None:
            if line.startswith("Company Name") and "Form Type" in line:
                col = line.index("Form Type")
            continue
        m = _COMPANY_ROW.match(line)
        if m is None:
            continue
        head = m["head"]
        rows.append(f"{m['cik']}|{head[:col].strip()}|{head[col:].strip()}|{m['filed']}|{m['file']}")
    if col is None:
        raise SourceError(f"sec: not the EDGAR daily company index ({body[:60]!r})")
    head = ["Description:           Daily Index of EDGAR Dissemination Feed (rewritten from company.idx, #2075)",
            "", MASTER_HEADER, "-" * 80]
    return ("\n".join(head + rows) + "\n").encode("latin-1")
