"""A company's own report that the SEC's facts file lists only under a co-filer (#2743).

A parent and its subsidiary may file one report together: one accession, several CIKs. The ``companyfacts`` answer of
the parent can then lack the report while the co-filer's answer holds it: NextEra's 10-Qs of July and October 2026 are
in the file of Florida Power & Light alone. ``companyfacts`` serves values with no dimension only, and in a joint
report those are the parent's (the subsidiary's stand on a legal-entity dimension), so what the co-filer's answer
holds of that accession are the parent's own figures. Measured on 23 Dec 2026: 52 of the 68 followed companies on US
forms that lacked their newest report.

**What is looked for.** A 10-Q or 10-K that the company's own filing list (``sec/filings``) or the daily index shows,
filed in the last ``GAP_DAYS`` days, whose accession the company's own answer does not hold. The co-filers are the
other CIKs the daily index of the filing day lists for the same accession: a company is never named here by hand.

**What is taken.** Only the ``us-gaap`` facts of exactly that accession, and only when they are the company's own
(``refusal``). A report repeats earlier periods, so its figures can be held against what the company itself reported:

- at least ``MIN_COMPARED`` values with the same concept, unit and dates, of which at least ``MIN_AGREE`` are equal
  within ``TOLERANCE`` (a filer may round to whole millions);
- and of the concepts that name an owner (``OWNER_CONCEPTS``: net income and equity attributable to the registrant),
  at least one compared and more than half equal. A partnership and its general partner share most lines, not these.

On the 85 reports found on 23 Dec 2026 the share was 82 % or more for 84 of them and 3 % for one (VMRK), which is
refused; four reports a co-filer had filed for itself alone agreed on 0 %.

**What is kept.** ``raw/sec/companyfacts/<cik>/co_filer/<accession>.json.gz``: the facts taken, the co-filer's CIK,
the URL, and the two counts. A search with no answer or a refusal writes ``<accession>.none.json`` with its reason,
and is made again after a day while the filing is young, then after ``RETRY_DAYS``. The company's own raw answer is
never changed: ``merged`` adds the facts when the rows are typed, and drops them again for an accession the
company's own answer holds by then. Deleting the ``co_filer`` folder and typing the company again undoes it.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

from .. import base
from . import common, sec_index

FORMS = ("10-Q", "10-K")
GAP_DAYS = 400
RETRY_DAYS = 30
MIN_COMPARED = 20
MIN_AGREE = 0.6
TOLERANCE = 0.005
OWNER_CONCEPTS = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "StockholdersEquity")
FOLDER = "co_filer"
TAXONOMY = "us-gaap"


# ── The files ─────────────────────────────────────────────────────────────────────────────────────────────────

def _taken(folder: Path) -> list[Path]:
    """The reports taken for the company whose raw folder is ``folder``."""
    return sorted((folder / FOLDER).glob("*.json.gz"))


def held(folder: Path) -> set[str]:
    """The accessions taken from a co-filer."""
    return {p.name.split(".", 1)[0] for p in _taken(folder)}


def newest_mtime(folder: Path) -> float:
    return max((p.stat().st_mtime for p in _taken(folder)), default=0.0)


def read_on(folder: Path) -> tuple[date, float] | None:
    """The newest ``(as-of day, fetch time)`` of the reports taken, None without one."""
    kept = [base.read_raw_json(p) for p in _taken(folder)]
    return max(((date.fromisoformat(k["as_of"]), float(k["fetched_at"])) for k in kept), default=None)


def due(folder: Path, accession: str, filed: date, as_of: date) -> bool:
    """Whether a report not found yet is looked for again on ``as_of``."""
    mark = folder / FOLDER / f"{accession}.none.json"
    if not mark.exists():
        return True
    wait = 1 if (as_of - filed).days <= sec_index.LOOKBACK_DAYS else RETRY_DAYS
    return (as_of - date.fromisoformat(base.read_raw_json(mark)["as_of"])).days >= wait


# ── The facts ─────────────────────────────────────────────────────────────────────────────────────────────────

def _facts(body: dict):
    """``(concept, unit, fact)`` of every us-gaap fact of a ``companyfacts`` body."""
    for concept, c in ((body.get("facts") or {}).get(TAXONOMY) or {}).items():
        for unit, items in ((c or {}).get("units") or {}).items():
            for f in items or []:
                yield concept, unit, f


def of_accession(body: dict, accession: str) -> dict:
    """``{concept: {unit: [facts]}}`` of one accession, empty when ``body`` has none."""
    out: dict[str, dict[str, list[dict]]] = {}
    for concept, unit, f in _facts(body):
        if f.get("accn") == accession:
            out.setdefault(concept, {}).setdefault(unit, []).append(f)
    return out


def refusal(own: dict, found: dict) -> tuple[str | None, dict]:
    """``(reason, counts)``: why ``found`` (``of_accession``) is not taken as the report of the company whose body is
    ``own``, or None when it is taken. ``counts``: ``compared``, ``equal``, ``owner_compared``, ``owner_equal``."""
    known: dict[tuple, tuple[str, float]] = {}
    for concept, unit, f in _facts(own):
        if concept in found and isinstance(f.get("val"), (int, float)):
            key, filed = (concept, unit, f.get("start"), f.get("end")), str(f.get("filed") or "")
            if key not in known or filed >= known[key][0]:
                known[key] = (filed, f["val"])
    n = {"compared": 0, "equal": 0, "owner_compared": 0, "owner_equal": 0}
    for concept, units in found.items():
        for unit, items in units.items():
            for f in items:
                was = known.get((concept, unit, f.get("start"), f.get("end")))
                if was is None or not isinstance(f.get("val"), (int, float)):
                    continue
                equal = abs(f["val"] - was[1]) <= TOLERANCE * max(abs(f["val"]), abs(was[1]))
                n["compared"] += 1
                n["equal"] += equal
                if concept in OWNER_CONCEPTS:
                    n["owner_compared"] += 1
                    n["owner_equal"] += equal
    if n["compared"] < MIN_COMPARED:
        return f"only {n['compared']} values can be compared with the company's own", n
    if n["equal"] < MIN_AGREE * n["compared"]:
        return f"{n['equal']} of {n['compared']} values equal the company's own", n
    if 2 * n["owner_equal"] <= n["owner_compared"] or not n["owner_compared"]:
        return f"{n['owner_equal']} of {n['owner_compared']} net income and equity values equal the company's own", n
    return None, n


def merged(folder: Path, body: dict) -> dict:
    """``body`` with the reports taken for this company added; ``body`` itself when there are none. An accession the
    body holds itself is the company's own and wins."""
    paths = _taken(folder)
    if not paths:
        return body
    own = {f.get("accn") for _, _, f in _facts(body)}
    branches = body.get("facts") or {}
    gaap = dict(branches.get(TAXONOMY) or {})
    for path in paths:
        kept = base.read_raw_json(path)
        if kept["accession"] in own:
            continue
        for concept, units in kept["facts"].items():
            c = gaap.get(concept) or {}
            have = dict(c.get("units") or {})
            for unit, items in units.items():
                have[unit] = list(have.get(unit) or []) + items
            gaap[concept] = {**c, "units": have}
    return {**body, "facts": {**branches, TAXONOMY: gaap}}


# ── The search ────────────────────────────────────────────────────────────────────────────────────────────────

def listed(companies: list[str], as_of: date) -> dict[str, dict[str, date]]:
    """``{cik: {accession: filed}}``: the 10-Q and 10-K reports of ``companies`` on their stored filing lists, filed
    in the last ``GAP_DAYS`` days."""
    folder = common.parquet_dir("sec/filings")
    if not (folder.is_dir() and next(folder.glob("cik=*/filings.parquet"), None)):
        return {}
    con = base.scratch_con()
    try:
        rows = con.execute(
            f"SELECT DISTINCT cik, accession, filing_date FROM read_parquet({base.sql_path(folder / 'cik=*' / 'filings.parquet')}, "
            "union_by_name = true) WHERE form IN (SELECT unnest(?)) AND filing_date BETWEEN ? AND ?",
            [list(FORMS), as_of - timedelta(days=GAP_DAYS), as_of]).fetchall()
    finally:
        con.close()
    wanted, out = set(companies), {}
    for cik, accession, filed in rows:
        if str(cik) in wanted:
            out.setdefault(str(cik), {})[accession] = filed
    return out


def _co_filers(ctx: base.RunContext, accession: str, cik: str, filed: date, as_of: date, index: dict) -> list[str]:
    """The other CIKs the daily index of ``filed`` lists for ``accession``; ``index`` keeps each day read once."""
    if filed not in index:
        raw = sec_index.fetch_day(ctx, filed, as_of)
        days: dict[str, set[str]] = {}
        for row in sec_index.parse(base.read_raw(raw).decode("latin-1")) if raw is not None else ():
            if row["form"] in FORMS:
                days.setdefault(row["accession"], set()).add(row["cik"])
        index[filed] = days
    return sorted(index[filed].get(accession, set()) - {cik}, key=int)


def fill(ctx: base.RunContext, cik: str, folder: Path, own: dict, missing: dict[str, date], as_of: date, index: dict,
         facts_url) -> list[str]:
    """Look for the ``missing`` reports (``{accession: filed}``) of ``cik`` under their co-filers; the accessions
    taken. ``own`` is the company's body, ``facts_url`` the address of a CIK's facts. The oldest report goes first:
    what it adds is what the next one is compared with."""
    taken: list[str] = []
    answers: dict[str, dict[str, dict]] = {}            # co-filer -> {accession: its facts}, never a whole body kept
    for accession, filed in sorted(missing.items(), key=lambda kv: (kv[1], kv[0])):
        why = "no co-filer in the daily index"
        for other in _co_filers(ctx, accession, cik, filed, as_of, index):
            if other not in answers:
                r = common.sec_get(ctx, facts_url(other), missing=(404,))
                try:
                    body = r.json() if r is not None else {}
                except ValueError as e:
                    raise base.SourceError(f"sec companyfacts {other}: the answer is not JSON") from e
                answers[other] = {a: of_accession(body, a) for a in missing}
            found = answers[other][accession]
            if not found:
                why = "in no co-filer's facts" if why.startswith("no co-filer") else why
                continue
            why, counts = refusal(merged(folder, own), found)
            if why is None:
                base.write_raw_json(folder / FOLDER / f"{accession}.json.gz", {
                    "cik": cik, "accession": accession, "filed": filed.isoformat(), "co_filer": other,
                    "url": facts_url(other), "as_of": as_of.isoformat(), "fetched_at": time.time(),
                    "run_id": ctx.run_id, **counts, "facts": found})
                taken.append(accession)
                break
            why = f"CIK {other}: {why}"
        mark = folder / FOLDER / f"{accession}.none.json"
        if why is None:
            mark.unlink(missing_ok=True)
        else:
            if why.startswith("CIK "):
                ctx.issue("co_filer_refused", cik, f"{accession} is in the facts of {why}")
            base.write_raw_json(mark, {"cik": cik, "accession": accession, "as_of": as_of.isoformat(),
                                       "run_id": ctx.run_id, "why": why})
    return taken
