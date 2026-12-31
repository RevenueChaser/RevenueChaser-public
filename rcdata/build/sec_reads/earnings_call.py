"""The question ``earnings.call`` (#1915): the scope and the inputs; the prompt, parse and check are
``rcdata/call_read.py``.

**Scope.** Every company with a stored earnings call (``earnings.transcript``). The transcripts are fetched for the
watch lists and My Universe only (``alphavantage/earnings_transcripts``), so the scope follows what is held and needs
no list of its own. A company is keyed by the CIK its ticker files under (``fundamental_company``); a ticker no filer
answers to is not asked.

**The input** is the company's newest stored call and, when it is stored, the same quarter's earnings release: the
served ``release`` row (the newest 8-K item 2.02 EX-99.1) is paired only when the call is of the newest quarter of
Alpha Vantage's fiscal calendar (``rcdata/call_quarter.py``: a transcript can carry the company's own name for it) and
the release was filed from the day before that report to ``call_quarter.RELEASE_DAYS`` after it. Anything else is read
from the call alone and says so (``Release: none``).

**Two context lists ride on the message, outside the staleness hash** (``Input.hash_text``, prompt
``earnings.call-2``): the promises of the company's previous read (its newest stored answer when that is a call of
the year before this one), for the model to mark kept / slipped / dropped, and the company's 8-K item 5.02 filings from
:data:`OFFICER_DAYS_BEFORE` before the report to :data:`OFFICER_DAYS_AFTER` after it, because an officer change is
filed there first and the call only confirms it. Neither moves the hash, so a call read once is not asked again when
its context changes.

**The order** is the watch lists first, then the rest, each by its next report day (:func:`ask_order`): a call read
after the company's next report is too late for Earnings Radar's R8 (#2719). Never by price or news.

**The accession** is ``<ticker>:<quarter>``, plus ``+<release accession>`` when one is paired, so a new call and a
release that arrives after its call are each a new filing, asked by the run itself (``reads.stale_reason``). The
question's first pass waits for ``reread`` like every question.

**Registered by ``rcdata.build``** (:func:`register_all`, after ``debt.note``). The writer is this question's own
choice on the Settings page (``core.llm_jobs``, ``sec_reads.earnings.call``); EVREN by default, no fee and no cap. A
DeepSeek run is capped at :data:`MAX_CALLS` a run, on top of the day cap.

**Not shown before the audit** (#1915): the answers are stored, no board shows them until 30 seeded calls are checked.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from ....core.identity.sources import norm_ticker
from ... import call_quarter, call_read, read
from .. import base
from ..fundamentals import common, transcripts
from .questions import Input, Question, register, writer_for

logger = logging.getLogger(__name__)

ID = "earnings.call"
OWNER = "module_news"
MAX_CALLS = 200
TRANSCRIPTS = "alphavantage/earnings_transcripts"
OFFICER_DAYS_BEFORE, OFFICER_DAYS_AFTER = 120, 30
OFFICER_ITEM = "5.02"
#: How far back the previous read may be: a promise of an older call (a backfilled one, #2618) is not followed up.
PROMISE_QUARTERS = 4
#: Companies whose rows are read together: few store opens, and the raw rows of 200 calls in memory, not of every call.
BATCH = 200
#: Why a company has no input.
NO_CALL = "no stored call"
TOO_LONG = "call too long"


def _ready() -> None:
    why = read.missing("fundamentals", TRANSCRIPTS)
    if why is not None:
        raise base.SourceError(f"{ID}: {why}; nothing is asked")


def _day(v) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _tickers_by_cik(tickers) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in read.fundamental_companies(tickers):
        cik, ticker = str(row.get("cik") or "").strip(), str(row.get("ticker") or "").strip().upper()
        if cik and ticker:
            out.setdefault(common.norm_cik(cik), []).append(ticker)
    return out


def scope() -> list[str]:
    _ready()
    tickers = sorted({str(r.get("ticker") or "").strip().upper() for r in read.earnings_transcript_calls()} - {""})
    return sorted(_tickers_by_cik(tickers)) if tickers else []


def ask_order(ciks: list[str]) -> list[str]:
    """``ciks`` with the watch lists' companies first, then the rest, each part by its next report day, soonest first; a
    company with no coming report on the calendar goes last in its part. The calendar cannot be read: a log line, and
    the companies keep the order they came in, because an order is no reason to ask nothing."""
    try:
        tickers = {str(r.get("ticker") or "").strip().upper() for r in read.earnings_transcript_calls()} - {""}
        today = datetime.now(timezone.utc).date()
        coming = {}
        for e in read.earnings_events(start=today, end=today + timedelta(days=transcripts.CALENDAR_DAYS)):
            coming.setdefault(common.norm_cik(e.get("cik")), e["report_date"])          # the rows come by date
        listed = transcripts.watch_tickers()
        if not listed:
            logger.warning("%s: no watch list read, the next report day alone orders the companies", ID)
        watched = {cik for cik, ts in _tickers_by_cik(tickers).items()
                   if any(norm_ticker(t) in listed for t in ts)}
    except Exception as e:  # noqa: BLE001 - see above
        logger.warning("%s: no order, the companies are asked by CIK: %s", ID, e)
        return list(ciks)
    return sorted(ciks, key=lambda c: (c not in watched, coming.get(c, date.max)))


def pair_release(quarter: str | None, calendar: dict | None, release: dict | None) -> dict | None:
    """``release`` when it is of the call's own quarter, ``quarter`` in the calendar's label, else None (see the module text)."""
    if str((calendar or {}).get("latest_label") or "").strip().upper() != str(quarter or "").strip().upper():
        return None
    return call_quarter.newest_release(calendar, release)


def previous_promises(quarter: str, stored: dict | None) -> list[dict]:
    """The promises of ``stored`` (the company's newest ``earnings.call`` row) when it read a call one to
    :data:`PROMISE_QUARTERS` quarters before ``quarter``, else []."""
    now = call_quarter.number(quarter)
    then = call_quarter.number(str((stored or {}).get("accession") or "").split("+")[0].rpartition(":")[2])
    if now is None or then is None or not 1 <= now - then <= PROMISE_QUARTERS:
        return []
    answer = stored.get("answer") if isinstance(stored.get("answer"), dict) else {}
    return [p for p in (answer.get("promises") or []) if isinstance(p, dict) and p.get("promise")]


def officer_filings(rows: list[dict], report: date | None) -> list[dict]:
    """The 8-K item 5.02 rows filed in the window around ``report`` (none without a report day)."""
    if report is None:
        return []
    lo, hi = report - timedelta(days=OFFICER_DAYS_BEFORE), report + timedelta(days=OFFICER_DAYS_AFTER)
    return [r for r in rows if str(r.get("item") or "").strip() == OFFICER_ITEM
            and (d := _day(r.get("filing_date"))) is not None and lo <= d <= hi]


def _input(ticker: str, turns: list[dict], calendar: dict | None, release: dict | None,
           previous: list[dict] | None = None, filings: list[dict] | None = None) -> Input | str:
    quarter = str(turns[0].get("quarter") or "").strip().upper()
    paired = pair_release(call_quarter.calendar_label(quarter, calendar, turns, release), calendar, release)
    message = call_read.build_user(ticker, quarter, turns, paired, previous, filings)
    if len(message) > call_read.MAX_CHARS:
        return TOO_LONG
    accession = f"{ticker}:{quarter}" + (f"+{paired.get('accession')}" if paired else "")
    return Input(accession=accession, document=str((paired or {}).get("document") or ""),
                 filing_date=_day((paired or {}).get("filing_date")), text=message, messages=(message,),
                 hash_text=call_read.build_user(ticker, quarter, turns, paired),
                 kind="call+release" if paired else "call", form="transcript",
                 report_date=_day((calendar or {}).get("latest_report_date")) if paired else None)


def same_context(answer: dict, message: str) -> bool:
    """Whether the lines the hash leaves out are the ones ``answer`` was checked against.

    Once a call is read it is the company's newest answer, so its message built again lists no previous promises: an
    answer that marked any is left alone. An officer change carries the 8-K lines its message had (``item_502``).
    """
    if answer.get("promise_status") or any(d.get("field") == "promise_status" for d in answer.get("dropped") or []):
        return False
    filings = [text for _sid, (kind, text) in sorted(call_read.sources(message).items()) if kind == "filing"]
    return all((m.get("item_502") or []) == filings for m in answer.get("management_change") or [])


def _first(rows: list[dict], column: str, key) -> dict[str, dict]:
    """The first row of each company or ticker: ``{key(row[column]): row}``."""
    out: dict[str, dict] = {}
    for row in rows:
        out.setdefault(key(row[column]), row)
    return out


def _grouped(rows: list[dict], column: str, key) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(key(row[column]), []).append(row)
    return out


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    """``(each company's one message, why a company has none)``. :data:`BATCH` companies' rows are read at a time: one
    store open a company and table made the plan of 3,399 companies about 17,000 opens (#2761)."""
    _ready()
    wanted = {common.norm_cik(c) for c in ciks}
    calls = sorted({str(r.get("ticker") or "").strip().upper() for r in read.earnings_transcript_calls()} - {""})
    by_cik = {c: t for c, t in _tickers_by_cik(calls).items() if c in wanted}
    out: dict[str, Input] = {}
    whys: dict[str, str] = {c: NO_CALL for c in wanted if c not in by_cik}
    held = sorted(by_cik)
    for at in range(0, len(held), BATCH):
        batch = held[at:at + BATCH]
        tickers = [t for c in batch for t in by_cik[c]]
        turns_of = _grouped(read.earnings_transcript(tickers), "ticker", str)
        calendars = _first(read.fiscal_calendar(tickers), "ticker", str)
        releases = _first(read.form_release(batch), "cik", common.norm_cik)
        answers = _first(read.sec_reads(batch, ID), "cik", common.norm_cik)
        filings_of = _grouped(read.filing_items(batch, "8-K"), "cik", common.norm_cik)
        for cik in batch:
            ticker = next((t for t in by_cik[cik] if t in turns_of), None)
            if ticker is None:
                whys[cik] = NO_CALL
                continue
            turns, calendar = turns_of[ticker], calendars.get(ticker)
            quarter = str(turns[0].get("quarter") or "").strip().upper()
            newest = call_quarter.calendar_label(quarter, calendar, turns, releases.get(cik)) == (calendar or {}).get("latest_label")
            report = _day((calendar or {}).get("latest_report_date")) if newest else None
            got = _input(ticker, turns, calendar, releases.get(cik), previous_promises(quarter, answers.get(cik)),
                         officer_filings(filings_of.get(cik, []), report))
            if isinstance(got, str):
                whys[cik] = got
            else:
                out[cik] = got
    return out, whys


EARNINGS_CALL = Question(
    id=ID, owner=OWNER, system=call_read.system_prompt(), prompt_version=call_read.PROMPT_VERSION, scope=scope,
    inputs=inputs, parse=call_read.parse, check=call_read.check, provider=writer_for(ID)[0], model=writer_for(ID)[1],
    max_calls=MAX_CALLS if writer_for(ID)[0] == "deepseek" else None,
    backup_calls=MAX_CALLS, chunk_chars=call_read.MAX_CHARS,
    # #2364: at 6,000 three of five calls were cut on 22 Dec 2026; finished at more room, the longest took 7,614.
    max_tokens=8_000, order=ask_order, stamp_reading=True, recheck_ok=True, same_context=same_context)


def register_all() -> None:
    """Register ``earnings.call``. ``rcdata.build`` calls it at import, after ``debt_note.register_all``."""
    register(EARNINGS_CALL)
