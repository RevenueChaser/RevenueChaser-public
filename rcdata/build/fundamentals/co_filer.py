"""A company's own report that the SEC's facts file lists only under a co-filer (#2743).

A parent and its subsidiary may file one report together: one accession, several CIKs. The ``companyfacts`` answer of
the parent can then lack the report while the co-filer's answer holds it: NextEra's 10-Qs of July and October 2026 are
in the file of Florida Power & Light alone. ``companyfacts`` serves values with no dimension only, and in a joint
report those are the parent's (the subsidiary's stand on a legal-entity dimension). Nothing is taken on that alone: the
figures are held against the company's own (``refusal``). Measured on 23 Dec 2026: 52 of the 68 followed companies on
US forms that lacked their newest report, 85 reports in all. The rule assumes that the followed company is the parent: a
subsidiary's own SEC answer already holds the parent's figures for a joint report, with or without this module.

**What is looked for.** A 10-Q or 10-K that the company's own filing list (``sec/filings``) or the daily index shows,
filed in the last ``GAP_DAYS`` days, whose accession the company's own answer does not hold. The co-filers are the
other CIKs the daily index of the filing day lists for the same accession: a company is never named here by hand.

**What is taken.** Only the ``us-gaap`` facts of exactly that accession, and only when they are the company's own
(``refusal``). A report repeats earlier periods, so its figures can be held against what the company itself reported.
The company's value of a period is the newest it had filed by the report's filing day, because a later restatement says
nothing about an older report; only where it had filed none by then, the first it filed later (when that one restated
the period, the older report is refused, the safe side). What is asked:

- at least ``MIN_COMPARED`` values with the same concept, unit and dates, of which at least ``MIN_AGREE`` are equal.
  Equal is the same number. The one allowance is for a report rounded to a larger unit (``_step``) than the company's
  earlier ones (AEP reports in whole millions what it had reported to the hundred thousand): a found value that is a
  whole multiple of that unit equals an own value within half of it. Not in the other direction, and not for the
  owner and net income values below, which are compared number by number: a report in a larger unit is taken only when
  enough of those were whole in that unit already (AEP's were), and refused otherwise, the safe side. What the rule
  cannot tell apart: a near twin whose figures are the same numbers in the same unit (a trust and a partnership both
  in whole millions), and a company whose co-filer mirrored it until the new period, because only the periods a report
  repeats can be compared. A percentage would not do: a trust that owns 99.6 % of its partnership has almost the
  partnership's figures. A zero on both sides says nothing and is not counted;
- of the concepts that name an owner (``OWNER_CONCEPTS``: net income and equity attributable to the registrant, and
  the minority's share), at least one compared and more than half equal;
- of the net income values alone (``INCOME_CONCEPTS``), at least one compared and at least half equal. A company may
  change between the two tags (Entergy did in November 2026), so when none can be compared under the same tag, the
  company's values under the other one are used. At least one value of the newest period compared must be equal too:
  a match in an older period alone is not enough.

**Why net income has its own rule.** Measured on 27 Dec 2026 over 437 older reports that co-filers had filed for
themselves, each held against the parent's own answer cut at the report's newest period end: 81 pass the 60 %, so the
owner values decide. Equity and minority interest can be the parent's exactly (Vornado's partnership in 2012); net
income was the parent's in none of the 296 that had one to compare, under either tag. All 437 are refused. Held against
the parent's whole later answer, 9 of them are taken, through the values first filed later: NW Natural's reports of 2018
and Southwest Gas' of 2016 and 2017, filed before the holding company had a history of its own. What is taken there is
the group's history, which the holding company later filed as its own; the search does not reach them (``GAP_DAYS``).

Of the 85 reports found on 23 Dec 2026, 84 are taken, with 78 % or more of their values equal, and one is refused:
VMRK's, with 3 of 134. That one may be the company's own report after a merger in which the other party's history
became the reported one, which this rule cannot take. Two reports a co-filer (Williams' subsidiary) had filed for itself
alone agreed on 0 %. A report that also tags partners' capital is not refused for it: three trusts (UE, DLR, REG) do so
in their own reports. AEP's two reports are the only ones that use the allowance, and their owner values agree as
plain numbers (3 of 4 and 4 of 4). SL Green's own report of November has two of four net income values restated, which
is why neither rule asks for all.

**What is not looked for.** A report the company's own answer holds in part, and the rest of a report taken from one
co-filer under another: none of those 85 reports was split, and the one split that is known is of 2014. Nor a report
older than ``GAP_DAYS``: the oldest of the 52 companies' own answers stopped in April 2026.

**Who is left out.** The companies in ``LEFT_OUT``, until their issue is done. The report itself would be right, but one
figure derived from it would not: a fourth quarter is the year less the nine months, and the report restates one of
the two alone (Digital Realty's operating profit of October to December 2025: 112.6 million, then minus 840.1).

**What is kept.** ``raw/sec/companyfacts/<cik>/co_filer/<accession>.json.gz``: the facts taken, the co-filer's CIK,
the URL, and the six counts. A search that found nothing, or a refusal, writes ``<accession>.none.json`` with its
reason, and is made again after a day while the filing is young, then after ``RETRY_DAYS``. A search in which an index
or a co-filer's answer could not be read proves nothing: it writes no marker and is made again by the next run. A
report that the index of its day does not list at all gets the marker and an issue, because a stored index does not
change. The company's own raw answer is never changed: ``merged`` adds the facts when the rows are typed, each one only
while the company's own answer does not hold that fact of that accession. That answer wins fact by fact from the
company's next re-read on which it holds the report. For a report that the daily index lists under the company's own CIK
it is read again each day while the filing is inside the index lookback (``sec_index.LOOKBACK_DAYS``); after that, and
for a report the index lists under the co-filer alone, when the company files its next statement.

**What closes an issue.** A report's rows close when a later run takes it, finds it held, or brings its search to an end
without reporting it again; and, for a report on the stored filing list, when it grows older than ``GAP_DAYS``, for
``RETRY_DAYS`` more days. A row that no run closed by then (a builder that was down, a company no longer followed, a
report that only the daily index showed) is closed by hand.

**How it is undone.** For good: revert this code, delete the ``co_filer`` folders and type the companies again; with
the code in place a deleted report is taken again by the next run. One report taken wrongly is kept out by deleting its
``.json.gz`` and writing a ``<accession>.none.json`` whose ``as_of`` lies far in the future (``due`` then never asks
again). Deleting the file does not type the company again: its rows go at the company's next re-read, or with a
backfill. As long as the file is there, a wrong take can also get the company's own next report refused, because that
is compared with what was taken.

**Why not the SEC's quarterly data set** (``sec/fsds``): it names the parent and marks a co-filer's values, but comes
once a quarter, so in December 2026 it still ended at 30 September and held neither NextEra's October report nor any
other of that season. It is the independent check of what is taken here, not a second route.
"""
from __future__ import annotations

import time
import zlib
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
INCOME_CONCEPTS = ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic")
OWNER_CONCEPTS = (*INCOME_CONCEPTS, "StockholdersEquity", "MinorityInterest")
MAX_FAILED = 5          # requests one run may see fail, each after ``sec_get``'s own retries, before the search stops
#: Companies whose reports wait, and why (measured 28 Dec 2026 on the 84 reports: a fourth quarter moves by over 25 %
#: only because it mixes two bases). Digital Realty, Aimco, Southwest Gas, Spire. Off the list, the next run takes them.
#: shortcut: a list, not a rule; #2973 empties it, with no higher ``EXTRACT_VERSION`` (a new file types its company).
LEFT_OUT = dict.fromkeys(("1297996", "922864", "1692115", "1126956"), "mixed quarters (#2973)")
#: The kinds a later run closes (``retried_issues``): "What closes an issue" above.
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


def refusal(own: dict, found: dict, on: date | None = None) -> tuple[str | None, dict]:
    """``(reason, counts)``: why ``found`` (``of_accession``) is not taken as the report of the company whose body is
    ``own``, or None when it is taken. ``counts``: ``compared``, ``equal``, ``owner_compared``, ``owner_equal``,
    ``income_compared``, ``income_equal``. ``on`` is the day the report was filed; without it the day is the one its
    facts carry, and when they carry none every own value counts as filed by then."""
    said = (str(f.get("filed") or "") for units in found.values() for items in units.values() for f in items)
    day = on.isoformat() if on else max(said, default="") or "9999"
    known: dict[tuple, tuple[str, float]] = {}
    for concept, unit, f in _facts(own):
        if (concept in found or concept in INCOME_CONCEPTS) and isinstance(f.get("val"), (int, float)):
            key, filed = (concept, unit, f.get("start"), f.get("end")), str(f.get("filed") or "")
            was = known[key][0] if key in known else None
            # The newest filed by ``day``, or else the first after it.
            if was is None or (filed < was if was > day else was <= filed <= day):
                known[key] = (filed, f["val"])

    def paired(tags: dict[str, str]) -> list[tuple]:
        """``(concept, unit, end, found value, own value)`` of the concepts in ``tags`` (``{found: own}``)."""
        return [(concept, unit, f.get("end"), f["val"], was[1]) for concept, own_tag in tags.items()
                for unit, items in found.get(concept, {}).items() for f in items
                if isinstance(f.get("val"), (int, float))
                and (was := known.get((own_tag, unit, f.get("start"), f.get("end")))) and (f["val"] or was[1])]

    pairs = paired({concept: concept for concept in found})
    income = ([p for p in pairs if p[0] in INCOME_CONCEPTS]
              or paired(dict(zip(INCOME_CONCEPTS, reversed(INCOME_CONCEPTS)))))        # the other of the two tags
    money = [(new, old) for _, unit, _, new, old in pairs if unit == MONEY]
    step_new, step_old = _step([new for new, _ in money]), _step([old for _, old in money])
    n = {"compared": 0, "equal": 0, "owner_compared": 0, "owner_equal": 0,
         "income_compared": len(income), "income_equal": sum(new == old for *_, new, old in income)}
    for concept, unit, _, new, old in pairs:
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
    if 2 * n["owner_equal"] <= n["owner_compared"]:                       # none compared is refused too
        return f"{n['owner_equal']} of {n['owner_compared']} net income and equity values equal the company's own", n
    if not n["income_compared"] or 2 * n["income_equal"] < n["income_compared"]:
        return f"{n['income_equal']} of {n['income_compared']} net income values equal the company's own", n
    end = max((str(p[2]) for p in income if p[2]), default=None)       # a value without an end is not the newest
    newest = [new == old for _, _, e, new, old in income if end is None or str(e) == end]
    if not any(newest):
        return f"none of the {len(newest)} net income values of the newest period ({end}) equals the company's own", n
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
    in the last ``GAP_DAYS`` + ``RETRY_DAYS`` days. Those older than ``GAP_DAYS`` are not searched: the caller closes
    their issues."""
    folder = common.parquet_dir("sec/filings")
    if not (folder.is_dir() and next(folder.glob("cik=*/filings.parquet"), None)):
        return {}
    con = base.scratch_con()
    try:
        rows = con.execute(
            f"SELECT DISTINCT cik, accession, filing_date FROM read_parquet({base.sql_path(folder / 'cik=*' / 'filings.parquet')}, "
            "union_by_name = true) WHERE form IN (SELECT unnest(?)) AND filing_date BETWEEN ? AND ?",
            [list(FORMS), as_of - timedelta(days=GAP_DAYS + RETRY_DAYS), as_of]).fetchall()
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
        # Each day read once, for every company; None: a day that has no index, or one that cannot be read.
        self.index: dict[date, dict[str, set[str]] | None] = {}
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
            self.index[filed] = None        # until it is read: a day that failed is not asked for its other reports
            try:
                raw = sec_index.fetch_day(self.ctx, filed, self.as_of)
            except base.SourceError as e:
                if type(e) is base.SourceError and e.status is None and not e.transport:   # it came, in another shape
                    raise _Unreadable(str(e)) from e
                raise
            if raw is not None:
                self.index[filed] = self._listed_on(filed, raw)
        day = self.index[filed]
        if day is None:
            raise _Unreadable(f"no daily index of {filed} to read, the day {accession} was filed")
        filers = day.get(accession)
        return None if filers is None else sorted(filers - {cik}, key=int)

    @staticmethod
    def _listed_on(filed: date, raw: Path) -> dict[str, set[str]]:
        """``{accession: its CIKs}`` of the 10-Q and 10-K reports in a stored index."""
        try:
            text = base.read_raw(raw).decode("latin-1")
        except (OSError, EOFError, zlib.error) as e:
            raise _Unreadable(f"the stored daily index of {filed} cannot be read: {type(e).__name__}: {e}") from e
        rows = sec_index.parse(text)
        if not rows:                                                 # a report was filed that day, so it has filings
            raise _Unreadable(f"the stored daily index of {filed} holds no filing")
        out: dict[str, set[str]] = {}
        for row in rows:
            if row["form"] in FORMS:
                out.setdefault(row["accession"], set()).add(row["cik"])
        return out

    def _write_off(self, cik: str, folder: Path, accession: str, why: str) -> None:
        """The marker of a report that was looked for and not found (``due``)."""
        base.write_raw_json(folder / FOLDER / f"{accession}.none.json", {
            "cik": cik, "accession": accession, "as_of": self.as_of.isoformat(), "run_id": self.ctx.run_id, "why": why})

    def fill(self, cik: str, folder: Path, own: dict, missing: dict[str, date]):
        """Look for the ``missing`` reports (``{accession: filed}``) of ``cik`` under their co-filers, and yield each
        accession as it is taken. ``own`` is the company's body. The oldest report goes first: what it adds is what
        the next one is compared with. What stops the search is raised (``_skipped``). A report counts as tried, which
        closes its older issues, only where its search came to an end: not when an index or an answer failed."""
        answers: dict[str, dict[str, dict]] = {}          # co-filer -> {accession: its facts}, never a whole body
        failed: dict[str, str] = {}                       # co-filer -> why its answer could not be had
        for accession, filed in sorted(missing.items(), key=lambda kv: (kv[1], kv[0])):
            key = f"{cik}:{accession}"
            try:
                others = self._co_filers(accession, cik, filed)
            except base.SourceError as e:
                self._skipped(key, e)
                continue
            if others is None:
                why = f"not in the daily index of {filed}"
                retried_issues.tried(self.ctx, key)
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
                no, counts = refusal(merged(folder, own), found, filed)
                if no is None:
                    base.write_raw_json(folder / FOLDER / f"{accession}.json.gz", {
                        "cik": cik, "accession": accession, "filed": filed.isoformat(), "co_filer": other,
                        "url": self.facts_url(other), "as_of": self.as_of.isoformat(), "fetched_at": time.time(),
                        "run_id": self.ctx.run_id, **counts, "facts": found})
                    (folder / FOLDER / f"{accession}.none.json").unlink(missing_ok=True)
                    retried_issues.tried(self.ctx, key)
                    yield accession
                    break
                why, refused = f"CIK {other}: {no}", True
            else:
                if refused:
                    retried_issues.issue(self.ctx, "co_filer_refused", key, f"{accession} is in the facts of {why}")
                if not failed.keys() & set(others):
                    retried_issues.tried(self.ctx, key)
                    self._write_off(cik, folder, accession, why)
