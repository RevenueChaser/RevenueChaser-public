"""A company's own report that the SEC's facts file lists only under a co-filer (#2743).

A parent and its subsidiary may file one report together: one accession, several CIKs. The ``companyfacts`` answer of
the parent can then lack the report while the co-filer's answer holds it: NextEra's 10-Qs of July and October 2026 are
in the file of Florida Power & Light alone. ``companyfacts`` serves values with no dimension only, and in a joint
report those are usually the parent's (the subsidiary's stand on a legal-entity dimension): measured, in 84 of 85
reports. Not always: VMRK's are its operating partnership's own figures, which is why nothing is taken without the
comparison (``refusal``). Measured on 23 Dec 2026: 52 of the 68 followed companies on US forms that lacked their
newest report.

**What is looked for.** A 10-Q or 10-K that the company's own filing list (``sec/filings``) or the daily index shows,
filed in the last ``GAP_DAYS`` days, whose accession the company's own answer does not hold. The co-filers are the
other CIKs the daily index of the filing day lists for the same accession: a company is never named here by hand.

**What is taken.** Only the ``us-gaap`` facts of exactly that accession, and only when they are the company's own
(``refusal``). A report repeats earlier periods, so its figures can be held against what the company itself reported:

- at least ``MIN_COMPARED`` values with the same concept, unit and dates, of which at least ``MIN_AGREE`` are equal.
  Equal is the same number. The one allowance is for a report rounded to a larger unit (``_step``) than the company's
  earlier ones (AEP reports in whole millions what it had reported to the hundred thousand): a found value that is a
  whole multiple of that unit equals an own value within half of it. Not for the owner concepts below, which are
  compared number by number, and not in the other direction. What the rule cannot tell apart: a near twin whose
  figures are the same numbers in the same unit (a trust and a partnership both in whole millions), and a company
  whose co-filer mirrored it until the new period, because only the periods a report repeats can be compared. A
  percentage would not do: a trust that owns 99.6 % of its partnership has almost the partnership's figures. A zero on
  both sides says nothing and is not counted;
- and of the concepts that name an owner (``OWNER_CONCEPTS``: net income and equity attributable to the registrant,
  and the minority's share), at least one compared and more than half equal. A partnership and its general partner
  share most lines, not these.

On the 85 reports found on 23 Dec 2026 the share was 78 % or more for 84 of them and 2 % for one (VMRK), which is
refused; two reports a co-filer (Williams' subsidiary) had filed for itself alone agreed on 0 %. A report that also
tags partners' capital is not refused for it: three trusts (UE, DLR, REG) do so in their own reports. Measured again
on 27 Dec 2026 over the same files with the rule as it stands: the same 84 taken and 1 refused; AEP's two reports are
the only ones that use the allowance, and their owner values agree as plain numbers (3 of 4 and 4 of 4); SL Green's
own report of November has two of five owner values restated, which is why the owner rule asks for more than half and
not for all.

**What is not looked for.** A report the company's own answer holds in part, and the rest of a report taken from one
co-filer under another: none of those 85 reports was split, and the one split that is known is of 2014. Nor a report
older than ``GAP_DAYS``: the oldest of the 52 companies' own answers stopped in April 2026.

**What is kept.** ``raw/sec/companyfacts/<cik>/co_filer/<accession>.json.gz``: the facts taken, the co-filer's CIK,
the URL, and the four counts. A search that found nothing, or a refusal, writes ``<accession>.none.json`` with its
reason, and is made again after a day while the filing is young, then after ``RETRY_DAYS``. A search in which an index
or a co-filer's answer could not be read proves nothing: it writes no marker and is made again by the next run. A
report that the index of its day does not list at all gets the marker and an issue, because a stored index does not
change. The company's own raw answer is never changed: ``merged`` adds the facts when the rows are typed, each one only
while the company's own answer does not hold that fact of that accession. That answer is still asked each day while the
filing is inside the index lookback (``sec_index.LOOKBACK_DAYS``), and wins fact by fact once it holds the report.

**How it is undone.** For good: revert this code, delete the ``co_filer`` folders and type the companies again; with
the code in place a deleted report is taken again by the next run. One report taken wrongly is kept out by deleting its
``.json.gz`` and writing a ``<accession>.none.json`` whose ``as_of`` lies far in the future (``due`` then never asks
again); its rows go when the company is typed again.

**Why not the SEC's quarterly data set** (``sec/fsds``): it names the parent and marks a co-filer's values, but comes
once a quarter, so in December 2026 it still ended at 30 September and held neither NextEra's October report nor any
other of that season. It is the independent check of what is taken here, not a second route.
"""
from __future__ import annotations

import time
from datetime import date, timedelta
from pathlib import Path

from ... import retried_issues
from .. import base
from . import common, sec_index

FORMS = ("10-Q", "10-K")
GAP_DAYS = 400
RETRY_DAYS = 30
MIN_COMPARED = 20
MIN_AGREE = 0.6
OWNER_CONCEPTS = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "StockholdersEquity",
                  "MinorityInterest")
MAX_FAILED = 5          # requests one run may see fail, each after ``sec_get``'s own retries, before the search stops
#: The kinds a later run closes when it searches the same report again or finds it held (``retried_issues``).
RETRIED_KINDS = ("co_filer_search_failed", "co_filer_refused")
FOLDER = "co_filer"
TAXONOMY = "us-gaap"
MONEY = "USD"


# ── The files ─────────────────────────────────────────────────────────────────────────────────────────────────

def _taken(folder: Path) -> list[Path]:
    """The reports taken for the company whose raw folder is ``folder``."""
    return sorted((folder / FOLDER).glob("*.json.gz"))


def held(folder: Path) -> set[str]:
    """The accessions taken from a co-filer."""
    return {p.name.split(".", 1)[0] for p in _taken(folder)}


def newest_mtime(folder: Path) -> float:
    return max((p.stat().st_mtime for p in _taken(folder)), default=0.0)


def stamps(folder: Path) -> dict[str, dict]:
    """``{accession: its row stamps}`` of the reports taken: the day and the run that read the co-filer's answer."""
    return {k["accession"]: {"source_as_of": date.fromisoformat(k["as_of"]), "fetched_at": float(k["fetched_at"]),
                             "run_id": k["run_id"]}
            for k in map(base.read_raw_json, _taken(folder))}


def due(folder: Path, accession: str, filed: date, as_of: date) -> bool:
    """Whether a report not found yet is looked for again on ``as_of``. A marker that cannot be read counts as due: the
    search writes it anew or removes it."""
    mark = folder / FOLDER / f"{accession}.none.json"
    if not mark.exists():
        return True
    try:
        asked = date.fromisoformat(base.read_raw_json(mark)["as_of"])
    except (OSError, ValueError, KeyError, TypeError):
        return True
    wait = 1 if (as_of - filed).days <= sec_index.LOOKBACK_DAYS else RETRY_DAYS
    return (as_of - asked).days >= wait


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


def _step(values: list[float]) -> int:
    """The unit a report's money is rounded to: the largest of a million, a hundred thousand and a thousand that nine
    in ten of its ``values`` are whole multiples of; 0 when none is."""
    return next((s for s in (1_000_000, 100_000, 1_000)
                 if values and sum(v % s == 0 for v in values) >= 0.9 * len(values)), 0)


def _rounded(new: float, old: float, step_new: int, step_old: int) -> bool:
    """Whether the found value ``new`` is the company's own ``old`` rounded: the found report has the larger unit
    (``_step``; 0, not rounded, is the smallest), ``new`` is a whole multiple of it and ``old`` lies within half of
    it."""
    return step_new > step_old and new % step_new == 0 and abs(new - old) <= step_new / 2


def refusal(own: dict, found: dict) -> tuple[str | None, dict]:
    """``(reason, counts)``: why ``found`` (``of_accession``) is not taken as the report of the company whose body is
    ``own``, or None when it is taken. ``counts``: ``compared``, ``equal``, ``owner_compared``, ``owner_equal``."""
    known: dict[tuple, tuple[str, float]] = {}
    for concept, unit, f in _facts(own):
        if concept in found and isinstance(f.get("val"), (int, float)):
            key, filed = (concept, unit, f.get("start"), f.get("end")), str(f.get("filed") or "")
            if key not in known or filed >= known[key][0]:
                known[key] = (filed, f["val"])
    pairs = [(concept, unit, f["val"], was[1]) for concept, units in found.items() for unit, items in units.items()
             for f in items if isinstance(f.get("val"), (int, float))
             and (was := known.get((concept, unit, f.get("start"), f.get("end")))) and (f["val"] or was[1])]
    money = [(new, old) for _, unit, new, old in pairs if unit == MONEY]
    step_new, step_old = _step([new for new, _ in money]), _step([old for _, old in money])
    n = {"compared": 0, "equal": 0, "owner_compared": 0, "owner_equal": 0}
    for concept, unit, new, old in pairs:
        owner = concept in OWNER_CONCEPTS
        equal = new == old or (unit == MONEY and not owner and _rounded(new, old, step_new, step_old))
        n["compared"] += 1
        n["equal"] += equal
        if owner:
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
    """``body`` with the reports taken for this company added; ``body`` itself when there are none. A fact the body
    holds itself, of the same accession, is the company's own and wins. Per fact and not per accession: the SEC can
    list a part of one report under each CIK (0000753308-14-000075: 369 facts under NextEra, 136 under its
    subsidiary), and a part must not hide the rest."""
    paths = _taken(folder)
    if not paths:
        return body
    kept_reports = [base.read_raw_json(p) for p in paths]
    taken = {k["accession"] for k in kept_reports}
    own = {(concept, unit, f.get("start"), f.get("end"), f["accn"])
           for concept, unit, f in _facts(body) if f.get("accn") in taken}
    branches = body.get("facts") or {}
    gaap = dict(branches.get(TAXONOMY) or {})
    for kept in kept_reports:
        for concept, units in kept["facts"].items():
            c = gaap.get(concept) or {}
            have = dict(c.get("units") or {})
            for unit, items in units.items():
                have[unit] = list(have.get(unit) or []) + [
                    f for f in items if (concept, unit, f.get("start"), f.get("end"), f.get("accn")) not in own]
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


class _Unreadable(base.SourceError):
    """A daily index or a facts answer that came and cannot be read, or a day whose index is not there."""


class Search:
    """One run's search in co-filers' facts. ``facts_url`` gives the address of a CIK's facts."""

    def __init__(self, ctx: base.RunContext, as_of: date, facts_url) -> None:
        self.ctx, self.as_of, self.facts_url = ctx, as_of, facts_url
        self.index: dict[date, dict[str, set[str]]] = {}        # each day read once, for every company
        self.failed = 0

    def _skipped(self, key: str, e: base.SourceError) -> None:
        """Record ``e`` for the report ``key`` (``<cik>:<accession>``), and go on when it is about one object: an answer
        that cannot be read, or a request that failed for one address (a 5xx, a timeout, a 410; #1123: one EDGAR
        document answering 504 must not stop the rest, every day). Raise it when it is a refusal of us: a 401, a 403, a
        429 (the SEC asks us to slow down, and the request was already sent again with a pause), or no request sent at
        all (the day cap). Raise the ``MAX_FAILED``-th failed request too."""
        retried_issues.issue(self.ctx, "co_filer_search_failed", key, str(e)[:400])
        if not isinstance(e, _Unreadable):
            self.failed += 1
            refused = e.status in (401, 403, 429) or (e.status is None and not e.transport)
            if refused or self.failed >= MAX_FAILED:
                raise e

    def _answer(self, cik: str) -> dict:
        """The facts body of a co-filer, ``{}`` when the SEC has none."""
        r = common.sec_get(self.ctx, self.facts_url(cik), missing=(404,))
        if r is None:
            return {}
        try:
            body = r.json()
        except ValueError as e:
            raise _Unreadable(f"sec companyfacts {cik}: the answer is not JSON") from e
        if not isinstance(body, dict) or not isinstance(body.get("facts"), dict):
            raise _Unreadable(f"sec companyfacts {cik}: not the documented shape")
        return body

    def _co_filers(self, accession: str, cik: str, filed: date) -> list[str] | None:
        """The other CIKs the daily index of ``filed`` lists for ``accession``; None when it does not list it at all."""
        if filed not in self.index:
            try:
                raw = sec_index.fetch_day(self.ctx, filed, self.as_of)
            except base.SourceError as e:
                if type(e) is base.SourceError and e.status is None and not e.transport:   # it came, in another shape
                    self.index[filed] = {}                       # the other reports of the day cost no further request
                    raise _Unreadable(str(e)) from e
                raise
            days: dict[str, set[str]] = {}
            for row in sec_index.parse(base.read_raw(raw).decode("latin-1")) if raw is not None else ():
                if row["form"] in FORMS:
                    days.setdefault(row["accession"], set()).add(row["cik"])
            self.index[filed] = days
        if not self.index[filed]:
            raise _Unreadable(f"no daily index of {filed}, the day {accession} was filed")
        filers = self.index[filed].get(accession)
        return None if filers is None else sorted(filers - {cik}, key=int)

    def _write_off(self, cik: str, folder: Path, accession: str, why: str) -> None:
        """The marker of a report that was looked for and not found (``due``)."""
        base.write_raw_json(folder / FOLDER / f"{accession}.none.json", {
            "cik": cik, "accession": accession, "as_of": self.as_of.isoformat(), "run_id": self.ctx.run_id, "why": why})

    def fill(self, cik: str, folder: Path, own: dict, missing: dict[str, date]):
        """Look for the ``missing`` reports (``{accession: filed}``) of ``cik`` under their co-filers, and yield each
        accession as it is taken. ``own`` is the company's body. The oldest report goes first: what it adds is what
        the next one is compared with. What stops the search is raised (``_skipped``)."""
        answers: dict[str, dict[str, dict]] = {}          # co-filer -> {accession: its facts}, never a whole body
        failed: dict[str, str] = {}                       # co-filer -> why its answer could not be had
        for accession, filed in sorted(missing.items(), key=lambda kv: (kv[1], kv[0])):
            key = f"{cik}:{accession}"
            retried_issues.tried(self.ctx, key)
            try:
                others = self._co_filers(accession, cik, filed)
            except base.SourceError as e:
                self._skipped(key, e)
                continue
            if others is None:
                why = f"not in the daily index of {filed}"
                retried_issues.issue(self.ctx, "co_filer_search_failed", key, why)
                self._write_off(cik, folder, accession, why)
                continue
            why, refused = "in no co-filer's facts" if others else "no co-filer in the daily index", False
            for other in others:
                if other in failed:                       # asked for an older report: this one's search failed too
                    retried_issues.issue(self.ctx, "co_filer_search_failed", key, failed[other])
                elif other not in answers:
                    try:
                        body = self._answer(other)
                        answers[other] = {a: of_accession(body, a) for a in missing}
                    except base.SourceError as e:
                        failed[other] = str(e)[:400]
                        self._skipped(key, e)
                found = answers.get(other, {}).get(accession)
                if not found:
                    continue
                no, counts = refusal(merged(folder, own), found)
                if no is None:
                    base.write_raw_json(folder / FOLDER / f"{accession}.json.gz", {
                        "cik": cik, "accession": accession, "filed": filed.isoformat(), "co_filer": other,
                        "url": self.facts_url(other), "as_of": self.as_of.isoformat(), "fetched_at": time.time(),
                        "run_id": self.ctx.run_id, **counts, "facts": found})
                    (folder / FOLDER / f"{accession}.none.json").unlink(missing_ok=True)
                    yield accession
                    break
                why, refused = f"CIK {other}: {no}", True
            else:
                if refused:
                    retried_issues.issue(self.ctx, "co_filer_refused", key, f"{accession} is in the facts of {why}")
                if not failed.keys() & set(others):
                    self._write_off(cik, folder, accession, why)
