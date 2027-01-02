"""``sec/companyfacts``: each Tier A company's XBRL facts, re-read on the day it files a statement (#43 C14).

The old store read a company's facts once and never again (``edgar_financials`` has no expiry, the root of the
Fundamentals review's F3). Here the trigger is the SEC daily index (``sec_index.py``): a run reads the indexes of the
last ``sec_index.LOOKBACK_DAYS`` days, or back to the day after its last whole run when that is longer ago (a builder
that was down still reads what was filed meanwhile: ``sec_index.lookback``), and re-reads
``GET <RC_SEC_DATA_BASE>/api/xbrl/companyfacts/CIK<10 digits>.json`` for every Tier A company that filed a statement
form (``facts.STATEMENT_FORMS``) whose accession its newest stored facts do not hold yet. The SEC's XBRL API can lag a
filing by hours: an accession still missing after the re-read is ``pending`` (the run's note) and asked again by the
next day's run, while the filing is inside the last ``sec_index.LOOKBACK_DAYS`` days. A Tier A company with no stored
facts at all is read too, up to ``NEW_PER_RUN`` a run (a new name; the first fill is the backfill). Requests are
through the shared SEC bucket (``common.SEC_INTERVAL_S`` apart if it falls back) and counted under ``sec``.

A foreign company files its quarters on a 6-K, the form of its press releases too. One that carries tagged figures, by
the stored filing list, makes its company due as a statement form does (#3435, ``_quarter_reports``).

A report filed jointly with a subsidiary can be missing from the company's own answer and stand in the co-filer's
(#2743). After the re-reads, a run looks there for each 10-Q and 10-K of the last ``co_filer.GAP_DAYS`` days that the
company's filing list or the daily index shows and its facts do not hold; ``co_filer.py`` has the rule and the files.
The company's own answer is still asked each day for such a report while the filing is inside the index lookback, if
the index lists it under the company's own CIK.

Backfill (``backfill sec/companyfacts``, no ``--from``): every Tier A company with no stored facts, resumable (a
company read is not read again).

Raw: ``raw/sec/companyfacts/<cik>/<as-of>.json.gz`` with a ``.meta.json`` sidecar (as-of, fetch time, run, URL, the
accessions the facts hold, the ones the run wanted and the ones still missing); one re-read per company and as-of day
(the raw file is the resume marker). A 404 (no XBRL facts at the SEC) writes ``<as-of>.absent.json`` instead, and
the company is not asked again for ``ABSENT_DAYS`` unless it files a statement. Parquet:
``parquet/sec/companyfacts/cik=<cik>/part-0.parquet`` (the fact rows of the newest re-read, replaced whole: the
facts answer holds the whole history), ``.../part-1.parquet`` for a company with periods of an accounting standard it
left (``facts.OLD_ANNUAL``, #3141: a file of their own, because the code before it reads ``part-0`` alone and its table
refuses their type, so it can come back without a retype) and ``.../company.parquet`` (name, filer kind, the newest read), with
``.../extract_version`` holding the ``sec_edgar.EXTRACT_VERSION`` they were typed under: a bump now retypes every
company from its held raw at the next fetch, with no SEC request.

A 20-F or 40-F the SEC's answer has no balance sheet of (#3473), and a 10-Q or 10-K that no co-filer's answer holds either (#3364), is read
from the report's own XBRL while a company is typed (#2174, ``own_xbrl.py``); ``.../own_xbrl.json`` says which report, and a company with a new one is typed again with no request.
The SEC is asked for such a company again every ``ABSENT_DAYS``: the daily index names a filing for a week only.
A company the SEC has no answer of at all (404) is typed from its own 20-F or 40-F alone (#3473, MAKO): each row then
carries the stamps of the report's file, the run's note names the company, and the SEC's answer takes over once it comes.

Staging: ``stg_sec_facts``, ``stg_sec_company``.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar
from ....core.providers import sec_edgar
from ... import retried_issues
from .. import base, cik_history
from .. import dirty as dirty_set
from . import KIND, co_filer, common, facts, filings, fx_rates, own_xbrl, sec_index

NAME = "sec/companyfacts"
NEW_PER_RUN = 9000
ABSENT_DAYS = 30
STALE_DAYS = 120
QUARTER_6K = ("6-K", "6-K/A")
FILING_LISTS = "filing lists"        # the issue key of the stored filing lists, which belong to no one company
STAGING = {"facts": "stg_sec_facts", "company": "stg_sec_company"}


def url(cik: str) -> str:
    return f"{common.sec_data()}/api/xbrl/companyfacts/CIK{common.cik10(cik)}.json"


def cik_dir(cik: str) -> Path:
    return common.raw_dir(NAME) / str(cik)


def _raws(cik: str) -> list[Path]:
    folder = cik_dir(cik)
    return sorted(folder.glob("*.json.gz")) if folder.is_dir() else []


def _newest_read(cik: str) -> date | None:
    raws = _raws(cik)
    return date.fromisoformat(raws[-1].name.split(".", 1)[0]) if raws else None


def _untyped(cik: str) -> Path | None:
    """The newest raw of ``cik`` when its Parquet was not typed from it: missing, written before the raw, or typed
    under a missing, unreadable or other ``extract_version`` sidecar, or before a 20-F or 40-F on disk now (#2174)."""
    raws = _raws(cik)
    if not raws:
        return _untyped_alone(cik)
    folder = common.parquet_dir(NAME) / f"cik={cik}"
    part = folder / "company.parquet"
    # shortcut: mtime order, not the as-of in company.parquet; a restore that bumps mtimes only retypes (no request).
    if not part.exists() or part.stat().st_mtime < max(raws[-1].stat().st_mtime, co_filer.newest_mtime(cik_dir(cik)),
                                                       own_xbrl.newest_mtime(cik)):
        return raws[-1]
    return None if _typed_as_now(cik, folder) else raws[-1]


def _typed_as_now(cik: str, folder: Path) -> bool:
    """Whether the sidecars of ``folder`` name this code's version and the reports of ``cik`` on disk now."""
    try:
        version = int((folder / "extract_version").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    # a newer version is another one too: the code went back (#3141)
    return version == sec_edgar.EXTRACT_VERSION and (
        sorted(own_xbrl.reports(cik)) == own_xbrl.read_sidecar(folder).get("reports", []))


def _untyped_alone(cik: str) -> Path | None:
    """The newest 404 mark of a company the SEC never had an answer of, where its own 20-F or 40-F is on disk and was not
    typed yet (#3473: MAKO, NICM). The mark stands for an empty answer (:func:`_answer`)."""
    marks = _marks(cik)
    if not marks or not own_xbrl.reports(cik):
        return None
    folder = common.parquet_dir(NAME) / f"cik={cik}"
    typed = folder / own_xbrl.SIDECAR           # no company.parquet where its report held nothing to read
    if typed.exists() and typed.stat().st_mtime >= own_xbrl.newest_mtime(cik) and _typed_as_now(cik, folder):
        return None
    return marks[-1]


def _ask_again(cik: str, as_of: date) -> bool:
    """True when the SEC's answer lacked a report of ``cik`` and the SEC was last asked ``ABSENT_DAYS`` ago (#2174).
    Without an answer the company is a new one each time, which ``fetch`` asks as often."""
    if not _raws(cik):
        return False
    report = own_xbrl.read_sidecar(common.parquet_dir(NAME) / f"cik={cik}")
    if not report.get("merged") and not report.get("skipped"):
        return False
    asked = max(filter(None, (_newest_read(cik), _absent_since(cik))), default=None)
    return asked is None or as_of - asked >= timedelta(days=ABSENT_DAYS)


def _quarter_reports(ctx: base.RunContext, companies: list[str], as_of: date) -> dict[str, set[str]]:
    """``{cik: accessions}`` of the 6-Ks with tagged figures the newest own answer lacks (#3435). Each is asked for
    until an answer read more than ``LOOKBACK_DAYS`` after its filing lacks it too: some the SEC never loads. An
    unreadable filing list is noted, and stops neither the other companies nor the yearly reports."""
    out, unread = {}, []
    try:
        listed = co_filer.listed(companies, as_of, QUARTER_6K)
    except Exception as e:  # noqa: BLE001
        ctx.notes.append(f"the stored filing lists cannot be read, no 6-K looked for: {type(e).__name__}: {e}")
        return out
    for cik, reports in listed.items():
        read = _newest_read(cik)
        late = {a for a, day in reports.items() if read and (read - day).days <= sec_index.LOOKBACK_DAYS}
        if not late or CompanyFacts._recently_absent(cik, as_of):
            continue
        try:
            tagged = {f["accession"] for f in filings.parse(cik, base.read_raw_json(filings._subs_raws(cik)[-1]))
                      if f["xbrl"]}
            if lacking := (late & tagged) - _own_held(cik):
                out[cik] = lacking
        except Exception:  # noqa: BLE001
            unread.append(cik)
    if unread:
        ctx.notes.append(f"{len(unread)} companies not looked at for a 6-K, unreadable files: {', '.join(unread[:5])}")
    return out


def _marks(cik: str) -> list[Path]:
    """The marks of the days the SEC had no answer of ``cik`` (a 404), oldest first."""
    folder = cik_dir(cik)
    return sorted(folder.glob("*.absent.json")) if folder.is_dir() else []


def _absent_since(cik: str) -> date | None:
    marks = _marks(cik)
    return date.fromisoformat(marks[-1].name.split(".", 1)[0]) if marks else None


def _own_held(cik: str) -> set[str]:
    """The accessions the newest own answer of ``cik`` holds: what decides whether the SEC is asked for it again."""
    raws = _raws(cik)
    return set(base.read_raw_json(common.meta_path(raws[-1])).get("accessions") or []) if raws else set()


def _held(cik: str) -> set[str]:
    """``_own_held`` and the accessions taken from a co-filer (#2743): what is not looked for under a co-filer."""
    return _own_held(cik) | co_filer.held(cik_dir(cik))


def _held_by_facts(cik: str) -> set[str]:
    """As :func:`_own_held`, read from the facts: a raw's own list from before 14 Dec 2026 names a filing held by its
    cover, and any list a yearly report held by a note (:func:`_with_statements`)."""
    raws = _raws(cik)
    return _with_statements(base.read_raw_json(raws[-1])) if raws else set()


# The taxonomies a statement's figures are tagged in. A filing counts as held only when one of them carries it: the
# SEC answer can hold a 20-F's `dei` cover facts and none of its `ifrs-full` figures (#2174: every IFRS filing after
# 3 Apr 2026), and a cover fact alone must not stop the re-read that would pick up a later load.
STATEMENT_TAXONOMIES = ("us-gaap", "ifrs-full")


def _accessions(body: dict) -> set[str]:
    out = set()
    facts_by_taxonomy = body.get("facts") or {}
    for taxonomy in (facts_by_taxonomy.get(t) for t in STATEMENT_TAXONOMIES):
        for concept in (taxonomy or {}).values():
            for units in ((concept or {}).get("units") or {}).values():
                out.update(f["accn"] for f in units or [] if f.get("accn"))
    return out


def _with_statements(body: dict) -> set[str]:
    """``_accessions`` but for each 20-F and 40-F ``body`` has no balance sheet of: one tag of its notes is not the
    report (DAVI's 20-F for 2025 stands there with the number of its segments alone, #3473)."""
    branches = body.get("facts") or {}
    held, yearly, sheet = set(), set(), set()
    for taxonomy in STATEMENT_TAXONOMIES:
        for tag, concept in (branches.get(taxonomy) or {}).items():
            for units in ((concept or {}).get("units") or {}).values():
                for f in units or []:
                    if accn := f.get("accn"):
                        held.add(accn)
                        if str(f.get("form")).startswith((own_xbrl.FORM, own_xbrl.EXHIBIT_FORM)):
                            yearly.add(accn)
                        if tag in own_xbrl.SHEET:
                            sheet.add(accn)
    return held - (yearly - sheet)


def _answer(cik: str, raw: Path) -> tuple[dict, dict]:
    """``(body, meta)`` of a stored answer; of a 404 mark an empty body with the name from the filing list, and no stamps:
    its rows take those of the reports they are read from."""
    if raw.name.endswith(".json.gz"):
        return co_filer.merged(raw.parent, base.read_raw_json(raw)), base.read_raw_json(common.meta_path(raw))
    lists = filings._subs_raws(cik)
    return {"cik": int(cik), "entityName": base.read_raw_json(lists[-1]).get("name") if lists else None, "facts": {}}, {}


def read_company(ctx: base.RunContext, cik: str, as_of: date, wanted: set[str] = frozenset()) -> Path | None:
    """Re-read one company's facts for ``as_of`` (resumable); the raw file, or None when the SEC has none (404)."""
    raw = cik_dir(cik) / f"{as_of.isoformat()}.json.gz"
    if raw.exists():
        return raw
    r = common.sec_get(ctx, url(cik), missing=(404,))
    if r is None:
        base.write_raw_json(cik_dir(cik) / f"{as_of.isoformat()}.absent.json",
                            {"cik": cik, "as_of": as_of.isoformat(), "fetched_at": time.time(), "run_id": ctx.run_id})
        return None
    try:
        body = r.json()
    except ValueError as e:
        raise base.SourceError(f"sec companyfacts {cik}: the answer is not JSON") from e
    if not isinstance(body, dict) or not isinstance(body.get("facts"), dict):
        raise base.SourceError(f"sec companyfacts {cik}: not the documented shape")
    held = _accessions(body)
    meta = {"cik": cik, "as_of": as_of.isoformat(), "fetched_at": time.time(), "run_id": ctx.run_id, "url": url(cik),
            "accessions": sorted(held), "wanted": sorted(wanted), "missing": sorted(set(wanted) - held)}
    base.write_raw_json(common.meta_path(raw), meta)
    return base.write_raw_json(raw, body)


def sic(cik: str) -> str | None:
    """The company's SIC code as ``sec/filings`` last read it, or None; it says who is a bank (``bank_revenue``)."""
    # shortcut: a new company's facts can be typed before its filing list is read, and a lender without deposits is then
    # no bank until its next report; type again when the header comes, if one is ever added that way.
    header = common.parquet_dir(filings.NAME) / f"cik={cik}" / "header.parquet"
    if not header.exists():
        return None
    con = base.scratch_con()
    try:
        return con.execute(f"SELECT max(sic) FROM read_parquet({base.sql_path(header)})").fetchone()[0]
    finally:
        con.close()


def _stamp(meta: dict) -> dict:
    return {"source_as_of": date.fromisoformat(meta["as_of"]), "fetched_at": float(meta["fetched_at"]),
            "run_id": meta["run_id"]}


class CompanyFacts:
    #: #812: a run reached 6.4-6.8 GB resident on homesrv (12 Nov 2026) and two global OOM kills hit the pass
    #: that ran it beside another heavy dataset. One heavy dataset per batch and per builder process.
    heavy = True
    name = NAME
    kind = KIND
    providers = (common.SEC,)
    tables: tuple[str, ...] = ()
    # The facts and the company rows, and what is built over them: the peers (revenue rank), the customer
    # shares (the revenue a share is of), and the two earnings tables, which are cut to the companies.
    feeds = ("fundamental_fact", "fundamental_company", "peer_group", "customer_share", "earnings_event",
             "earnings_reported", "earnings_report_history", "audit_flag", "source_difference")
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        rows = common.universe()
        companies = common.ciks(rows)
        if not companies:
            ctx.notes.append("no Tier A companies yet (no spine file)")
            return []
        companies = common.with_predecessors(ctx, rows, companies)
        tier_a = set(companies)
        wanted: dict[str, set[str]] = {}
        filed: dict[str, dict[str, date]] = {}
        days = sec_index.lookback(ctx, NAME, as_of, lambda: min(filter(None, map(_newest_read, companies)),
                                                                default=None))
        for f in sec_index.filings(ctx, as_of, forms=set(facts.STATEMENT_FORMS), ciks=tier_a, lookback=days):
            wanted.setdefault(f["cik"], set()).add(f["accession"])
            if f["form"] in co_filer.FORMS:
                try:
                    day = date.fromisoformat(f["filed"])
                except ValueError:                      # no filing day, no index to look for a co-filer in
                    continue
                filed.setdefault(f["cik"], {})[f["accession"]] = day
        # The own answer alone: a report taken from a co-filer is asked for again until the company's answer holds it.
        due = {cik: accs - _own_held(cik) for cik, accs in wanted.items()}
        due = {cik: accs for cik, accs in due.items() if accs}
        quarters = _quarter_reports(ctx, companies, as_of)
        for cik, accs in quarters.items():
            due.setdefault(cik, set()).update(accs)
        new = [c for c in companies if c not in due and not _raws(c) and not self._recently_absent(c, as_of)]
        out, pending = [], []
        for cik in sorted(due, key=int):
            raw = read_company(ctx, cik, as_of, due[cik])
            if raw is not None:
                out.append(raw)
                missing = base.read_raw_json(common.meta_path(raw)).get("missing") or []
                pending += [f"{cik}:{a}" for a in missing if a not in co_filer.held(cik_dir(cik))]
        for cik in new[:NEW_PER_RUN]:
            raw = read_company(ctx, cik, as_of)
            if raw is not None:
                out.append(raw)
        again = [c for c in companies if c not in due and _ask_again(c, as_of)]
        out += [raw for cik in again if (raw := read_company(ctx, cik, as_of)) is not None]
        instances, unread, in_a_row = 0, [], 0
        for cik in companies:
            try:
                fetched = own_xbrl.read_instances(ctx, cik, lambda: _held_by_facts(cik), as_of)
            except base.CapReached:
                raise
            except Exception:  # noqa: BLE001 - one report's file must not keep the facts read above untyped
                unread.append(cik)
                in_a_row += 1
                if in_a_row >= base.MISSING_RUN:       # the host refuses: ask for no other file in this run
                    break
                continue
            instances += fetched
            in_a_row = 0 if fetched else in_a_row
        # After every read of an own answer: a report is looked for under a co-filer only while the newest one lacks it.
        taken = self._from_co_filers(ctx, companies, filed, as_of)
        pending = [p for p in pending if p not in taken]
        # A raw file is the resume marker, so a re-read a stopped or raw-only run left untyped is neither due nor
        # new again: type it here, with no request (#659). The same for a company whose own answer is gone today (404)
        # and whose report a co-filer's facts held (#2743), and for a company that is no stock of ours any more: its rows
        # are still served, and stayed as an older rule wrote them (#3186: 104 rows of five companies).
        held = (p.name[4:] for p in sorted(common.parquet_dir(NAME).glob("cik=*")))
        untyped = [r for c in dict.fromkeys([*companies, *held]) if (r := _untyped(c)) and r not in out]
        out += untyped
        ctx.notes.append(f"{len(due)} companies filed a statement"
                         + (f" ({len(quarters)} on a 6-K)" if quarters else "")
                         + f", {min(len(new), NEW_PER_RUN)} new companies read"
                         + (f", {len(new) - NEW_PER_RUN} new left for the next run" if len(new) > NEW_PER_RUN else "")
                         + (f", {len(again)} asked again for a report the SEC lacks" if again else "")
                         + (f", {instances} XBRL files of reports the SEC lacks fetched" if instances else "")
                         + (f", {len(unread)} not served (asked again): {', '.join(unread[:5])}" if unread else "")
                         + (f", {len(untyped)} read earlier typed now" if untyped else ""))
        if pending:
            ctx.notes.append(f"{len(pending)} accession(s) not in the XBRL API yet, asked again next run: "
                             + ", ".join(pending[:5]))
        sec_index.mark_scanned(ctx, NAME, as_of)
        return out

    @staticmethod
    def _from_co_filers(ctx: base.RunContext, companies: list[str], filed: dict[str, dict[str, date]],
                        as_of: date) -> set[str]:
        """The reports taken from a co-filer's facts (#2743), as ``<cik>:<accession>``. Nothing that goes wrong here
        ends the run, because the company's own answers are read by then: a refusal by the SEC, the day cap or the
        ``co_filer.MAX_FAILED``-th failed request ends the search with a note and an issue, a file of one company that
        cannot be read is an issue, and the next company goes on. The open issue of a report (``<cik>:<accession>``)
        closes when this run took it, found it held, or brought its search to an end and did not report it again, and,
        for a report on the stored filing list, in the ``co_filer.RETRY_DAYS`` days after it grew older than
        ``co_filer.GAP_DAYS``; any other row is closed by hand. The one of a company's file (``<cik>``) closes when a
        later run that has a report of the company to look at gets through without an error, the one of the filing
        lists (``filing lists``) when they read again. An error of the ops store ends the search with a note."""
        taken: set[str] = set()
        try:
            CompanyFacts._search_co_filers(ctx, companies, filed, as_of, taken)
        except Exception as e:  # noqa: BLE001 - what was taken stands; the next run searches for the rest
            ctx.notes.append(f"the search in co-filers' facts was cut short: {type(e).__name__}: {e}")
        if taken:
            ctx.notes.append(f"{len(taken)} report(s) of {len({t.split(':', 1)[0] for t in taken})} companies read "
                             "from a co-filer's facts: " + ", ".join(sorted(taken)[:5]))
        return taken

    @staticmethod
    def _search_co_filers(ctx: base.RunContext, companies: list[str], filed: dict[str, dict[str, date]], as_of: date,
                          taken: set[str]) -> None:
        """The search of ``_from_co_filers``, which adds each report to ``taken`` as it is taken."""
        retried_issues.tried(ctx, FILING_LISTS)
        try:
            lists = co_filer.listed(companies, as_of)
        except Exception as e:  # noqa: BLE001 - the daily index still names the reports of the last days
            retried_issues.issue(ctx, "co_filer_search_failed", FILING_LISTS,
                                 f"the stored filing lists: {type(e).__name__}: {e}"[:400])
            ctx.notes.append("the stored filing lists cannot be read: co-filers searched for the newest reports only")
            lists = {}
        since = as_of - timedelta(days=co_filer.GAP_DAYS)
        for cik, reports in lists.items():                 # before the search, which can stop at any company
            for a in [a for a, day in reports.items() if day < since]:
                del reports[a]                             # too old to be looked for
                retried_issues.tried(ctx, f"{cik}:{a}")
        search = co_filer.Search(ctx, as_of, url)
        left_out = []
        for cik in companies:
            raws = _raws(cik)
            reports = {**lists.get(cik, {}), **filed.get(cik, {})}
            if not raws or not reports:
                continue
            try:
                have = _held(cik)
                for a in have & set(reports):
                    retried_issues.tried(ctx, f"{cik}:{a}")
                missing = {a: day for a, day in reports.items()
                           if a not in have and co_filer.due(cik_dir(cik), a, day, as_of)}
                if missing and cik in co_filer.LEFT_OUT:
                    left_out.append(f"{cik} {co_filer.LEFT_OUT[cik]}")
                elif missing:
                    for a in search.fill(cik, cik_dir(cik), base.read_raw_json(raws[-1]), missing):
                        taken.add(f"{cik}:{a}")
            except base.SourceError as e:                   # its issue is recorded (``Search._skipped``)
                ctx.notes.append(f"the search in co-filers' facts stopped at {cik}: {e}")
                break
            except Exception as e:  # noqa: BLE001 - one company's unreadable file must not stop the others
                retried_issues.issue(ctx, "co_filer_search_failed", cik, f"{type(e).__name__}: {e}"[:400])
            else:
                retried_issues.tried(ctx, cik)
        if left_out:
            ctx.notes.append("left out, not searched for under a co-filer: " + ", ".join(left_out))
        retried_issues.resolve(ctx, NAME, co_filer.RETRIED_KINDS)

    @staticmethod
    def _recently_absent(cik: str, as_of: date) -> bool:
        since = _absent_since(cik)
        return since is not None and as_of - since < timedelta(days=ABSENT_DAYS)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The facts answer holds a company's whole history: a backfill reads every company not read yet.
        rows = common.universe()
        out, read = [], 0
        for cik in common.with_predecessors(ctx, rows, common.ciks(rows)):
            held = _raws(cik)
            if held:
                # Typed again from raw, with no request: a change of the extraction rules (#271) reaches a company
                # already on disk only this way, as sec/filings does.
                out.append(held[-1])
                continue
            raw = None if self._recently_absent(cik, end) else read_company(ctx, cik, end)
            if raw is not None:
                out.append(raw)
                read += 1
            elif raw := _untyped_alone(cik):
                out.append(raw)
        ctx.notes.append(f"backfill: {read} companies read, {len(out) - read} retyped from raw")
        self.to_parquet_all(ctx, out)

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        newest: dict[str, Path] = {}
        for raw in raws:
            cik = raw.parent.name
            if cik not in newest or raw.name > newest[cik].name:
                newest[cik] = raw
        out = []
        dropped = rescaled = 0
        failed = []
        own: dict[str, list[str]] = {}
        fx = fx_rates.held_rates() if newest else {}
        for cik, raw in sorted(newest.items()):
            try:
                counts = self._type_company(cik, raw, out, fx, own)
                dropped += counts.get("no_provenance", 0)
                rescaled += counts.get("share_units", 0)
            except Exception as e:  # noqa: BLE001 - one company's unreadable raw must not stop the others
                # A raw the typing cannot read (a truncated or half-written file, a shape the rules refuse) is
                # returned by ``_untyped`` every run: without this guard that one company would stop every later
                # cik of every run. It is counted, recorded and the run goes on.
                failed.append(cik)
                ctx.issue("type_failed", cik, f"{raw.name}: {type(e).__name__}: {e}"[:400])
        if dropped:
            ctx.notes.append(f"{dropped} value(s) without an accession left out")
        if rescaled:
            ctx.notes.append(f"{rescaled} share count(s) filed in the wrong unit put right")
        if own:
            ctx.notes.append("reports the SEC lacks, read from the report itself: "
                             + "; ".join(f"{why} {len(c)} ({', '.join(c[:5])})" for why, c in sorted(own.items())))
        if failed:
            ctx.notes.append(f"{len(failed)} company(ies) not typed from their raw: " + ", ".join(failed[:5]))
        return out

    @staticmethod
    def _type_company(cik: str, raw: Path, out: list[Path], fx: dict | None = None,
                      own: dict[str, list[str]] | None = None) -> dict:
        """Write one company's Parquet files from ``raw``; ``facts.fact_rows``' counts. ``own``
        collects the companies with a report the SEC lacks, by what was done with it (``own_xbrl.merge``)."""
        body, meta = _answer(cik, raw)
        # From the facts, not the raw's own list: one read before 14 Dec 2026 names a filing held by its cover facts.
        report = own_xbrl.merge(body, cik, _with_statements(body))
        folder = common.parquet_dir(NAME) / f"cik={cik}"
        merged = "merged" if meta else "merged without any answer of the SEC"
        for why in ([merged] if report["merged"] else []) + sorted(set(report["skipped"].values())):
            if own is not None:
                own.setdefault(why, []).append(cik)
        if not meta and not report["merged"] and not (folder / "company.parquet").exists():
            CompanyFacts._note_typing(folder, report)       # nothing to serve; read again once a file or a rule changes
            return {}
        rows, company, counts = facts.fact_rows(body, cik, fx, sic(cik))
        own_read = _stamp(meta or base.read_raw_json(raw))
        # A row of a report read from a co-filer's facts (#2743) carries that read's stamps, any other row its own. Once
        # the own answer holds the report, all its rows carry the own read's stamps: that read is the later one, because
        # a report is looked for under a co-filer only while the newest own answer lacks it. As for every other row of a
        # company, the stamp is the read the row was typed from and moves with each re-read; the filing day (``filed``)
        # is the point-in-time key.
        held = set(meta.get("accessions") or [])
        read = {a: s for a, s in co_filer.stamps(raw.parent).items() if a not in held}
        # Without an answer (#3473) a row carries the stamps of its report's own file: none says the SEC answered that day.
        if not meta and report["merged"]:
            files = own_xbrl.reports(cik)
            read = {a: _stamp(base.read_raw_json(common.meta_path(files[a]))) for a in report["merged"]}
            own_read = max(read.values(), key=lambda s: (s["source_as_of"], s["fetched_at"]))
        fixed = {"preliminary": False, "source": facts.SOURCE}
        last = max([own_read, *read.values()], key=lambda s: (s["source_as_of"], s["fetched_at"]))
        old = folder / "part-1.parquet"
        con = base.scratch_con()
        try:
            base.rows_table(con, "rows", facts.FACT, [{**r, **fixed, **read.get(r["accn"], own_read)} for r in rows])
            of_old = f"period_type IN {(facts.OLD_ANNUAL, facts.OLD_QUARTERLY)}"
            by = "ORDER BY field, period_type, period_end"
            written = [base.write_parquet(con, f"SELECT * FROM rows WHERE NOT {of_old} {by}", folder / "part-0.parquet")]
            if old.exists() or any(r["period_type"] in (facts.OLD_ANNUAL, facts.OLD_QUARTERLY) for r in rows):
                written.append(base.write_parquet(con, f"SELECT * FROM rows WHERE {of_old} {by}", old))
            base.rows_table(con, "company", facts.COMPANY, [{
                **company, "facts_as_of": last["source_as_of"], "fetched_at": last["fetched_at"],
                "run_id": last["run_id"]}])
            written.append(base.write_parquet(con, "SELECT * FROM company", folder / "company.parquet"))
        finally:
            con.close()
        CompanyFacts._note_typing(folder, report)
        out.extend(written)
        return counts

    @staticmethod
    def _note_typing(folder: Path, report: dict) -> None:
        if not base.raw_only():
            folder.mkdir(parents=True, exist_ok=True)
            (folder / own_xbrl.SIDECAR).write_text(json.dumps(report), encoding="utf-8")
            (folder / "extract_version").write_text(str(sec_edgar.EXTRACT_VERSION), encoding="utf-8")

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        folder = common.parquet_dir(NAME)
        ciks = common.dirty_ciks(ctx, con)
        common.stage_glob(con, STAGING["facts"], facts.FACT, folder, "cik=*/part-*.parquet", ciks=ciks)
        common.stage_glob(con, STAGING["company"], facts.COMPANY, folder, "cik=*/company.parquet", ciks=ciks)
        return {}

    dirty_keyed = True

    def rules_state(self) -> str:
        """The predecessor pairs the served facts are joined by: a pair added for a company whose files did not change
        reloads the companies on the next build (#2950: SYY lost its years when its CIK changed)."""
        return cik_history.seed_state()

    def dirty(self, ctx: base.RunContext):
        """The companies whose ``cik=<cik>`` partitions changed since the live file was built (#446)."""
        return dirty_set.keyed(ctx, self)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        cols = ["cik", "field", "period_type", "period_end", "value", "accn"]
        added, removed = common.compare_live(con, f"SELECT {', '.join(cols)} FROM fundamental_fact "
                                                  f"WHERE source = '{facts.SOURCE}'", "fundamental_fact", cols,
                                             where=f"source = '{facts.SOURCE}'",
                                             dirty_only=common.dirty_ciks(ctx, con) is not None)
        folder = common.parquet_dir(NAME)
        as_of = common.staged_value(ctx, con, STAGING["company"], folder, "cik=*/company.parquet", "max(facts_as_of)")
        fresh = freshness(con, ctx.as_of or self.default_as_of())
        ctx.notes.append(f"statements <= {STALE_DAYS} days: {fresh['fresh']} of {fresh['quarterly']} quarterly "
                         f"filers; annual-only filers {fresh['annual_fresh']} of {fresh['annual']} within "
                         f"{ANNUAL_STALE_DAYS} days; {fresh['no_facts']} Tier A companies with no statement")
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": (as_of or ctx.as_of or self.default_as_of()).isoformat(),
                "rows": int(common.staged_value(ctx, con, STAGING["facts"], folder, "cik=*/part-*.parquet",
                                                "count(*)")), "added": added, "removed": removed,
                "coverage": fresh["coverage"]}


ANNUAL_STALE_DAYS = 400


def freshness(con: duckdb.DuckDBPyConnection, as_of: date) -> dict:
    """The "statement older than 120 days" measure over the served companies (``fundamental_company``).

    A company's statement age is the days from its newest statement filing (the newest ``filed`` of a non-
    preliminary fact) to ``as_of``. A quarterly filer (one with a quarterly fact) is fresh within ``STALE_DAYS``;
    an annual-only filer (a 20-F or 40-F filer, which files no quarterly statement) is counted on its own, within
    ``ANNUAL_STALE_DAYS``. ``coverage`` is the fresh share of the quarterly filers (the plan's target: >= 95%).
    """
    row = con.execute(f"""
        WITH per AS (
            SELECT c.cik, max(f.filed) AS newest,
                   bool_or(f.period_type = 'quarterly') AS quarterly
            FROM (SELECT DISTINCT cik FROM fundamental_company) c
            LEFT JOIN fundamental_fact f ON f.cik = c.cik AND NOT f.preliminary
            GROUP BY c.cik)
        SELECT count(*) FILTER (WHERE quarterly),
               count(*) FILTER (WHERE quarterly AND newest >= DATE '{as_of.isoformat()}' - {STALE_DAYS}),
               count(*) FILTER (WHERE NOT quarterly),
               count(*) FILTER (WHERE NOT quarterly AND newest >= DATE '{as_of.isoformat()}' - {ANNUAL_STALE_DAYS}),
               count(*) FILTER (WHERE newest IS NULL)
        FROM per""").fetchone()
    quarterly, fresh, annual, annual_fresh, no_facts = (int(x or 0) for x in row)
    return {"quarterly": quarterly, "fresh": fresh, "annual": annual, "annual_fresh": annual_fresh,
            "no_facts": no_facts, "coverage": round(fresh / quarterly, 4) if quarterly else None}


DATASET = CompanyFacts()
