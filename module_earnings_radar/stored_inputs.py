"""The Earnings board's stored reads that are not in ``store_reads``: the calendar, the liquidity rows, the rate
events and the bars.

``av_calendar_items`` reads the served calendar of ``fundamentals.earnings_event`` (Finnhub first, then Alpha Vantage;
#1860), ``liquidity_rows`` the nightly chain's sums (ThetaData, before 11 Dec 2026 Alpaca), ``earnings_tape`` the ``/earnings/{ticker}`` tape the
earnings set's evening fetch stored (#644), ``rate_events`` reads ``market.economic_event`` (R6) and ``ohlc_bars`` the
prices store's daily bars. The board asks no provider since 9 Dec 2026 (#1860): ``option_screener_daily`` is no
longer its calendar.

A missing file or a read error is "nothing stored": that input is missing, and the error is logged once per table.
Read only.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from revenuechaser.core import calendar
from revenuechaser.core.earnings_dates import AV_CALENDAR_SOURCE, FINNHUB_CALENDAR_SOURCE, calendar_rows, superseded_rows  # noqa: F401
from revenuechaser.core.reaction_anchor import timing_kind
from revenuechaser.rcdata import ops
from revenuechaser.rcdata import read as market_read

from . import report_day, results as stored_results, store_reads
from .store_reads import _sessions_after  # the same lag count, so the board measures one kind of lag

logger = logging.getLogger(__name__)

NY = ZoneInfo("America/New_York")


_OHLC_MAX_BARS = 270              # ``pipeline.REACTION_OHLC_SESSIONS``
_OHLC_LOOKBACK_DAYS = 400         # calendar days back from the latest complete session
_PAST_CLOSES_DAYS = 800           # the eight quarters the card's drawer shows, with a margin (#2819)

# The expected move is this share of the at-the-money call plus put, UW's written formula for ``implied_move`` (UW OpenAPI
# spec, 21 Nov 2026). The board's cuts (1.5 to 25 %, R4's 2 / 4 / 7 / 12 %) were set on UW's
# number, and the past expected moves in the stored tape are UW's own.
# Measured 23 Dec 2026: the full call plus put reads 1.185 times UW's calendar value (median of 450 reports).
EXPECTED_MOVE_STRADDLE_SHARE = 0.85

_LOGGED: set[str] = set()         # one note per table per process


def _note_once(table: str, exc: BaseException | None = None) -> None:
    if table in _LOGGED:
        return
    _LOGGED.add(table)
    logger.info("stored inputs: %s is not read (%s); the run goes on without it",
                table, f"{type(exc).__name__}: {exc}" if exc is not None else "no table")


def _as_date(value) -> date | None:
    """A stored DATE cell as a ``date`` (DuckDB serves ``date``, a legacy cell may be ISO text)."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _num(value) -> float | None:
    """A stored ``DOUBLE`` cell as a float (None for a NULL or an unreadable cell)."""
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


# The freshness the served sets share: the need ``options.screener``, one session (``rcdata/needs/catalog.py``). avo,
# 29 Oct 2026: a set older than the last session is not read at all.
_CALENDAR_NEED = "options.screener"


def calendar_max_lag() -> int:
    """Sessions a served set may lag the board's day by, read from the need catalog on every call."""
    from revenuechaser.rcdata import needs
    need = needs.catalog.NEEDS[_CALENDAR_NEED]
    if need.max_lag_unit != "sessions":
        raise ValueError(f"{_CALENDAR_NEED}: this reader counts sessions, the catalog says {need.max_lag_unit}")
    return need.max_lag


def _calendar_session(value) -> str | None:
    """A stored report time as the calendar session it belongs to, or None when it names none."""
    return {"bmo": "premarket", "amc": "afterhours"}.get(timing_kind(value))


# ── #1983 / #1860: the served calendar (Finnhub first, Alpha Vantage after) ─────────────────────────────────────

#: The calendars' names in a sentence, by the label an event carries.
SOURCE_NAMES = {"AV": "Alpha Vantage"}
#: The forms that carry a company's quarter or year: a US company's, and with a foreign company's year. A 6-K is not one of them:
#: the stored filing list names no item and no period for it, so one with results cannot be told from the others (27 Dec 2026).
US_FORMS = ("10-Q", "10-K", "10-QT", "10-KT")
PERIODIC_FORMS = (*US_FORMS, "20-F", "40-F")
#: What stands in ``filed_form`` where a stored result, and no filing, says that the awaited report is out.
RESULT = "result"
#: Where no calendar names the period, the filing's is the awaited one when it ended at most this many
#: days before the calendar's day: the quarter before the awaited one ended a further quarter back. It errs where a company
#: files a 10-K 82 to 99 days after its year and reports the next quarter within ten days of that quarter's end.
SAME_PERIOD_DAYS = 100
#: The forms a foreign company's report comes with, and how far from its day one is filed (a weekend lies between at most).
FOREIGN_FORMS, WITH_REPORT_DAYS = ("6-K", "20-F", "40-F"), 3
#: How far back a 10-Q or 10-K says that a company's report comes with one: a foreign company that once filed them has no 6-K rule.
US_FILER_DAYS = 3 * 365


def _with_periods(used: list[tuple[dict, str]], rows) -> list[tuple[dict, str]]:
    """``used`` with the period Alpha Vantage names for the same report on each row that names none: Finnhub's is not served. The same
    report is the company's nearest one of Alpha Vantage's within ``report_day.SAME_REPORT_DAYS``; of two as near, the one of the newer
    snapshot, because a calendar can correct the period of a day it keeps (PKE)."""
    named: dict[str, list[tuple[date, date, date]]] = {}
    for r in rows:
        if r.get("source") == AV_CALENDAR_SOURCE and r.get("cik") and (period := _as_date(r.get("fiscal_period_end"))):
            named.setdefault(str(r["cik"]), []).append(
                (_as_date(r["report_date"]), period, _as_date(r.get("source_as_of")) or date.min))
    out = []
    for r, label in used:
        day = _as_date(r["report_date"])
        near = [n for n in named.get(str(r.get("cik")), ()) if abs((n[0] - day).days) <= report_day.SAME_REPORT_DAYS and n[1] < day]
        if near and not _as_date(r.get("fiscal_period_end")):
            r = {**r, "fiscal_period_end": min(near, key=lambda n: (abs((n[0] - day).days), -n[2].toordinal()))[1]}
        out.append((r, label))
    return out


def _no_longer_listed(rows, used, today: date) -> list[tuple[dict, str]]:
    """The superseded calendar rows of companies that have no row in ``used`` for the same report: one on the day, or
    one near it that does not name another period. Both lists carry their periods (:func:`_with_periods`)."""
    from .shown import OWN_REPORT_DAYS
    held: dict[str, list[tuple[date, date | None]]] = {}
    for r, _ in used:
        held.setdefault(str(r["ticker"]).upper(), []).append((_as_date(r["report_date"]), _as_date(r.get("fiscal_period_end"))))

    def same(r: dict, day: date, period: date | None) -> bool:
        own, away = _as_date(r.get("fiscal_period_end")), abs((_as_date(r["report_date"]) - day).days)
        # a day the calendar keeps with another period is that day corrected (PKE), not a second report
        return away <= report_day.SAME_REPORT_DAYS and not (away and own and period and abs((own - period).days) > OWN_REPORT_DAYS)
    return [(r, label) for r, label in _with_periods(superseded_rows(rows, today), rows)
            if not any(same(r, *h) for h in held.get(str(r["ticker"]).upper(), ()))]


def _believable_results(ciks, since: date) -> dict[str, list[dict]]:
    """``{cik: rows}`` of ``earnings_reported`` that a card may show, reported from ``since`` on. A year more is read, because a
    company's own quarters say which of its results are believable."""
    series: dict[str, list[dict]] = {}
    for r in market_read.earnings_reported(since=since - timedelta(days=365)):
        if str(r.get("cik")) in ciks and r.get("eps_reported") is not None:
            series.setdefault(str(r["cik"]), []).append(r)
    return {cik: [r for r in stored_results.believable(rows) if (day := _as_date(r.get("report_date"))) and day >= since]
            for cik, rows in series.items()}


def _awaited_results(rows, filed: dict, today: date, dropped=frozenset()) -> dict[tuple[str, date], tuple[date, str, None]]:
    """``{(cik, calendar day): (result day, RESULT, None)}`` of the calendar ``rows`` whose awaited period has a stored result (#2830; avo,
    27 Dec 2026): a foreign company's 6-K cannot be read, its result is stored all the same. An earlier filing in ``filed`` goes before
    it; a 10-Q or 10-K, which can follow the release by weeks, also where it is the later one and no 8-K with results stands by the result:
    without that the card would leave the release's day when the 10-Q comes.

    The result is believable, came at least ``OWN_REPORT_DAYS`` after the period's end (a nearer one is the period before under a
    wrong label) and before the calendar's day, which is at most ``SAME_PERIOD_DAYS`` after that end (a later one can be the next
    report under an old label). It holds before the calendar's day and after it alike.

    The stored day of a result can be a guess or an older quarter's (27 Dec 2026: EH, ALAR and SJ), so a filing has to stand by it:
    for a company that files 10-Qs or 10-Ks the one of :func:`_report_filings` nearest to it, from before the calendar's day, and within
    ``WITH_REPORT_DAYS`` where that day is near too (an early estimate's 8-K can lie as near as the report's). A 10-Q or 10-K of
    another period stands by nothing: IPST's late 10-Q of June came on 23 October, and the store has a result of September for that
    day (#3330). For any
    other a 20-F or 40-F within ``WITH_REPORT_DAYS``, or a 6-K once the filing lists reach past as many sessions after the calendar's
    own day and hold none that lies nearer to that day. Any news comes with a 6-K, so until then it does not say that the report is out.

    ``dropped`` holds the keys of the rows the calendar no longer lists. Such a day speaks against nothing, and a result on the day
    itself counts too: ``av_calendar_items`` makes a card of the row only where the report is out."""
    from .shown import OWN_REPORT_DAYS
    span = timedelta(days=OWN_REPORT_DAYS)
    waits = {}
    for r in rows:
        day, awaited = _as_date(r["report_date"]), _as_date(r.get("fiscal_period_end"))
        until = filed.get((str(r.get("cik")), day), (day,))[0]
        if r.get("cik") and awaited and awaited + span <= today and (day - awaited).days <= SAME_PERIOD_DAYS:
            waits[str(r["cik"]), day] = (awaited, until)
    if not waits:
        return {}
    found = {}
    try:
        series = _believable_results({cik for cik, _ in waits}, min(awaited for awaited, _ in waits.values()))
        for (cik, day), (awaited, until) in waits.items():
            for r in series.get(cik, ()):
                period, reported = _as_date(r.get("period_end")), _as_date(r["report_date"])
                if (period and abs(period - awaited) <= span and awaited + span <= reported <= today
                        and (reported < until or reported == day == until and (cik, day) in dropped)):
                    found[cik, day] = reported
        if not found:
            return {}
        ciks, near = {cik for cik, _ in found}, timedelta(days=WITH_REPORT_DAYS)
        files = _report_filings(ciks, min(found.values()) - timedelta(days=US_FILER_DAYS))
        told = {(str(f["cik"]), _as_date(f.get("filing_date"))) for f in market_read.filing_items(ciks & files.keys(), "8-K", min(found.values()) - near)
                if f.get("item") == "2.02" and f.get("filing_date")}
        foreign: dict[tuple[str, bool], set[date]] = {}
        for form in FOREIGN_FORMS:
            for f in market_read.filing_items(ciks - files.keys(), form, min(found.values()) - near):
                if filing_day := _as_date(f.get("filing_date")):
                    foreign.setdefault((str(f["cik"]), form == "6-K"), set()).add(filing_day)
        reach = _filings_run_day() or date.min          # the lists are read in the morning, so they are whole up to the day before
    except Exception as exc:  # noqa: BLE001 - the calendar's own day stands then
        _note_once("the stored results of awaited reports", exc)
        return {}

    def stands(cik: str, day: date, reported: date) -> bool:
        gone = (cik, day) in dropped
        if cik in files:
            if filed.get((cik, day), ("", ""))[1] in US_FORMS and not any(c == cik and abs(f - reported) <= near for c, f in told):
                return False
            awaited = waits[cik, day][0]
            papers = [f for f, periods in files[cik].items() if _of_period(periods, awaited)]
            paper = min(papers, key=lambda f: (abs(f - reported), -f.toordinal()), default=None)
            return paper is not None and abs(paper - reported) <= (span if gone or day - reported > span else near) and (gone or paper < day)
        years, papers = foreign.get((cik, False), ()), foreign.get((cik, True), ())
        if any(abs(f - reported) <= near and (gone or f < day) for f in years):
            return True
        if not any(abs(f - reported) <= near for f in papers):
            return False
        last = day          # sessions here, not days: a company two sessions late reports four days after a Friday
        for _ in range(WITH_REPORT_DAYS):
            last = calendar.next_trading_day(last)
        return gone or last < min(today, reach) and not any(day - near <= f <= last and abs(f - day) <= abs(f - reported) for f in papers)
    return {(cik, day): (reported, RESULT, None) for (cik, day), reported in found.items() if stands(cik, day, reported)}


def _report_filings(ciks, since: date) -> dict[str, dict[date, set[date | None]]]:
    """``{cik: {day: the periods' ends}}`` from ``since`` on of the filings that come with a report, an 8-K with results (it names no
    period: None) or a ``US_FORMS`` one, of the companies that file one of the latter."""
    days: dict[str, dict[date, set[date | None]]] = {}
    files = set()
    for form in ("8-K", *US_FORMS):
        for f in market_read.filing_items(ciks, form, since):
            if (form != "8-K" or f.get("item") == "2.02") and (day := _as_date(f.get("filing_date"))):
                days.setdefault(str(f["cik"]), {}).setdefault(day, set()).add(None if form == "8-K" else _as_date(f.get("report_date")))
                if form != "8-K":
                    files.add(str(f["cik"]))
    return {cik: days[cik] for cik in files}


def _of_period(periods, end: date | None) -> bool:
    """Whether a day's filings can come with the report of the quarter to ``end``: one names no period, or one that ended at most half
    a quarter away (a company's 12 weeks end in mid-month, a calendar can name the month's end)."""
    return end is None or any(p is None or abs((p - end).days) <= report_day.SAME_REPORT_DAYS for p in periods)


def _filings_near_reports(ciks, since: date) -> dict[str, dict[date, set[date | None]]]:
    """:func:`_report_filings`, and the ``FOREIGN_FORMS`` of the same companies, because one can change from one kind to the other
    (SJ): what ``results.mark_unfiled`` asks for beside a stored result."""
    found = _report_filings(ciks, since)
    for form in FOREIGN_FORMS if found else ():
        for f in market_read.filing_items(set(found), form, since):
            if day := _as_date(f.get("filing_date")):
                found[str(f["cik"])].setdefault(day, set()).add(None)
    return found


def filing_days(reported: dict) -> dict[str, set[date]]:
    """``{ticker: days}`` of the filings that can come with a report, over the quarters a card shows of ``reported``
    (``store_reads.reported_quarters``): :func:`_filings_near_reports`. A failed read finds nobody. Shown only."""
    cik_of, oldest = {}, []
    for ticker, rows in (reported or {}).items():
        days = sorted((d for r in rows if (d := _as_date(r.get("report_date")))), reverse=True)[:store_reads.BEAT_QUARTERS]
        if days:
            cik_of[ticker] = str(rows[0]["cik"])
            oldest.append(days[-1])
    if not cik_of:
        return {}
    try:
        since = min(oldest) - timedelta(days=2 * stored_results.FILING_DAYS)
        found = _filings_near_reports(set(cik_of.values()), since)
    except Exception as exc:  # noqa: BLE001 - shown only; the cards stand without it
        _note_once("filing_item days", exc)
        return {}
    return {t: set(found[cik]) for t, cik in cik_of.items() if cik in found}


def reports_already_filed(rows, today: date) -> dict[tuple[str, date], tuple[date, str, datetime | None]]:
    """``{(cik, calendar day): (filing day, form, UTC time EDGAR accepted it)}`` of the calendar ``rows`` whose report is out
    (#2830; avo, 24 and 27 Dec 2026): the 10-Q, 10-K, 20-F or 40-F of the same period was filed in the ``OWN_REPORT_DAYS`` before the calendar's
    day, up to ``today``. Where the calendar names the period it awaits, the filing of that period counts at any distance
    (#2890), as long as the calendar's day is at most ``SAME_PERIOD_DAYS`` after the period's end: a later day can be the next
    quarter's report under an old label. An 8-K alone moves nothing, because it can be an early estimate. A failed read moves
    nothing."""
    from .shown import OWN_REPORT_DAYS
    span = timedelta(days=OWN_REPORT_DAYS)
    days = {(str(r["cik"]), _as_date(r["report_date"])): _as_date(r.get("fiscal_period_end")) for r in rows if r.get("cik")}
    since = {(cik, day): min(awaited, day - span) if awaited and (day - awaited).days <= SAME_PERIOD_DAYS else day - span
             for (cik, day), awaited in days.items()}
    days = {key: awaited for key, awaited in days.items() if since[key] <= today}
    if not days:
        return {}
    filed: dict[str, list[tuple[date, str, date, datetime | None]]] = {}
    try:
        for form in PERIODIC_FORMS:
            for f in market_read.filing_items({cik for cik, _ in days}, form, min(since[key] for key in days)):
                filing, period = _as_date(f.get("filing_date")), _as_date(f.get("report_date"))
                if filing is not None and period is not None and filing <= today:
                    filed.setdefault(str(f["cik"]), []).append((filing, form, period, f.get("accepted_at")))
    except Exception as exc:  # noqa: BLE001 - the calendar's own day stands then
        _note_once("filing_item", exc)
        return {}
    out = {}
    for (cik, day), awaited in days.items():
        own = [(filing, form, accepted) for filing, form, period, accepted in filed.get(cik, ()) if since[cik, day] <= filing < day
               and (abs(period - awaited) <= span if awaited else (day - period).days <= SAME_PERIOD_DAYS)]
        if own:
            out[cik, day] = max(own, key=lambda f: f[:2])
    return out


#: How far apart two sources may put the end of one quarter: a 52-week company's ends on a weekday near the month's end.
SAME_QUARTER_DAYS = 15
#: Up to this far apart the ends are two labels of one quarter where the store shows neither as reported (HOVR, NTRP and PKE, 16 to 31
#: days, #3314). The next quarter ends about 90 days away.
ONE_QUARTER_DAYS = 45
#: The answers of :func:`estimate_quarters` beside a sentence. ``UNDATED``: a day is missing. ``OPEN``: no source confirms the quarter,
#: and none speaks against it.
RIGHT, UNDATED, OPEN = "right", "undated", "not confirmed"
#: How the sentence begins where the store could not be asked: no fault of the estimate.
UNKNOWN = "no data: nothing says whether"
#: How far before a quarter's end the store is searched for any report of the company: its yearly one lies in it.
KNOWN_DAYS = 400


def _quarters_out(asked: dict) -> dict[str, bool | None]:
    """``{ticker: whether the store shows the quarter as reported}`` for ``{ticker: (cik, the ends it is known by)}``. True: a believable result of it that
    came at least ``OWN_REPORT_DAYS`` after its end (a nearer one is the quarter before under a wrong label) and not with a filing of
    another period (a 10-Q or 10-K: IPST's late 10-Q of June, stored as a result of September, #3330), or its 10-Q, 10-K, 20-F or 40-F. None where the
    store cannot tell: it holds no report of the company at all, or a company without 10-Qs and 10-Ks filed a 6-K since, which can be
    the report and names no period."""
    from .shown import OWN_REPORT_DAYS
    ciks = {cik for cik, _ in asked.values()}
    since = min(min(ends) for _, ends in asked.values()) - timedelta(days=KNOWN_DAYS)
    results = _believable_results(ciks, since)
    papers: dict[str, list[tuple[str, date | None, date | None]]] = {}
    for form in (*PERIODIC_FORMS, "6-K"):
        for f in market_read.filing_items(ciks, form, since):
            papers.setdefault(str(f["cik"]), []).append((form, _as_date(f.get("filing_date")), _as_date(f.get("report_date"))))
    out = {}
    for ticker, (cik, ends) in asked.items():
        first = min(ends) - timedelta(days=KNOWN_DAYS)          # each card's own, so that no answer hangs on the cards beside it
        own = [(day, _as_date(r.get("period_end"))) for r in results.get(cik, ()) if (day := _as_date(r["report_date"])) >= first]
        filed = [paper for paper in papers.get(cik, ()) if paper[1] and paper[1] >= first]
        named = [(form, day, period) for form, day, period in filed if form in PERIODIC_FORMS and period]
        reported = [(period, None) for _, _, period in named] + [          # a 20-F or 40-F can come beside the next quarter's own results
            (period, day) for day, period in own if period and not any(
                abs((f - day).days) <= WITH_REPORT_DAYS and not _of_period({p}, period) for form, f, p in named if form in US_FORMS)]
        periodic = {form for form, _, _ in filed} - {"6-K"}
        if any(abs((period - end).days) <= SAME_QUARTER_DAYS and (day is None or (day - end).days >= OWN_REPORT_DAYS)
               for period, day in reported for end in ends):          # each against the end it matches
            out[ticker] = True
        elif not own and not periodic or periodic.isdisjoint(US_FORMS) and any(form == "6-K" and day > min(ends) for form, day, _ in filed):
            out[ticker] = None
        else:
            out[ticker] = False
    return out


def estimate_quarters(cards: dict) -> dict[str, str]:
    """``{ticker: RIGHT, UNDATED, OPEN or the sentence why not}``: whether the stored current-quarter estimate is about the report of the card
    (#3183, #3314). ``cards`` is ``{ticker: (cik, report day, awaited period's end, estimate's quarter end)}``, each None where unknown.

    The period the calendar names decides alone where it is the estimate's within ``SAME_QUARTER_DAYS`` and the report comes at most
    ``SAME_PERIOD_DAYS`` after it. Otherwise the store is asked too, because both labels can be old, two labels up to ``ONE_QUARTER_DAYS``
    apart can be one quarter, and a calendar can name none: a quarter it shows as reported, under either label, is not the card's. Without a named
    period the quarter is ``OPEN`` at best, and beyond ``SAME_PERIOD_DAYS`` it is another one."""
    out, ask = {}, {}
    for ticker, (cik, day, awaited, end) in cards.items():
        if day is None or end is None:
            out[ticker] = UNDATED
            continue
        late, apart = (day - end).days > SAME_PERIOD_DAYS, None if awaited is None else abs((awaited - end).days)
        if end >= day or (late if apart is None else apart > ONE_QUARTER_DAYS):
            out[ticker] = f"no data: the stored estimate is of the quarter to {end}, not of this report"
        elif apart is not None and apart <= SAME_QUARTER_DAYS and not late:
            out[ticker] = RIGHT
        else:           # what stands where the store cannot be asked: no score, but where nothing is against the quarter
            out[ticker] = OPEN if apart is None else f"{UNKNOWN} the quarter to {end}, which the estimate is of, is already reported"
            if cik:
                ask[ticker] = (str(cik), (end, awaited) if apart is not None and apart > SAME_QUARTER_DAYS else (end,))
    try:
        answers = _quarters_out(ask) if ask else {}
    except Exception as exc:  # noqa: BLE001 - the answers above stand then; R1 has no weight
        _note_once("the reports of an estimate's quarter", exc)
        answers = {}
    for ticker, reported in answers.items():
        if reported:
            out[ticker] = "no data: the estimates are of a quarter that is already reported"
        else:
            out[ticker] = RIGHT if reported is False and cards[ticker][2] is not None else OPEN
    return out


def results_before_filing(rows, filed: dict) -> dict[tuple[str, date], date]:
    """``{(cik, calendar day): 8-K day}`` where a company's 8-K with results (item 2.02) came more than ``OWN_REPORT_DAYS``
    before the filing that moved its report (``filed``, of :func:`reports_already_filed`) and after the awaited period's end
    (#2890). It is said, and no move is measured from the filing day; it is not the report's day, because it can be an early
    estimate. A failed read finds none."""
    from .shown import OWN_REPORT_DAYS
    ends = {(str(r["cik"]), _as_date(r["report_date"])): _as_date(r.get("fiscal_period_end")) for r in rows if r.get("cik")}
    ends = {key: ends[key] for key in filed if ends.get(key)}
    if not ends:
        return {}
    out: dict[tuple[str, date], date] = {}
    try:
        for r in market_read.earnings_events(start=min(ends.values()), end=max(filed[key][0] for key in ends)):
            day = _as_date(r.get("report_date"))
            for key, end in ends.items() if r.get("confirmed") and day else ():
                if key[0] == str(r.get("cik")) and end < day < filed[key][0] - timedelta(days=OWN_REPORT_DAYS):
                    out[key] = max(day, out.get(key, day))
    except Exception as exc:  # noqa: BLE001 - said on the card only; the filing day stands without it
        _note_once("earnings_event 8-K", exc)
        return {}
    return out


#: How far back a company's 8-Ks with results are read: over a year, so a company that reports twice a year shows that it files them.
FILES_RESULTS_DAYS = 460


def _filings_run_day() -> date | None:
    """The newest filing list of the last good ``sec/filings`` run; None when the run log cannot be read."""
    try:
        return _as_date((ops.latest_good_check("sec/filings") or {}).get("source_as_of"))
    except Exception as exc:  # noqa: BLE001 - each company's own list day stands then
        _note_once("the day of the filing lists", exc)
        return None


def report_evidence(rows, later: dict, today: date) -> dict[tuple[str, date], report_day.Evidence]:
    """``{(cik, calendar day): what the store holds about it}`` of the calendar ``rows`` whose day has come, for
    ``report_day.decide`` (#2990). ``later`` holds the day and session a second calendar names, by the same key. A company one of
    whose 8-Ks has no stored time is absent, and a failed read finds nobody: the calendar's day stands then.

    A stored result more than ``OWN_REPORT_DAYS`` before the calendar's day is no sign of its report where no filing stands near it
    (``results.mark_unfiled``, up to where the company's list is complete): its day can be a forecast that nothing corrected
    (IPST, #3330), and a 10-Q of another quarter says nothing about it (CELU, SEGG). A nearer one is, because the
    calendar speaks for it: a release can come without an 8-K for results, weeks before the 10-Q."""
    from .shown import OWN_REPORT_DAYS
    past = {(str(r["cik"]), day): r for r in rows if r.get("cik") and (day := _as_date(r["report_date"])) <= today}
    if not past:
        return {}
    ciks, first = {cik for cik, _ in past}, min(day for _, day in past)
    older = timedelta(days=report_day.SAME_REPORT_DAYS + OWN_REPORT_DAYS)
    accepted: dict[str, list] = {}
    periodic: dict[str, list[tuple[date, str, date, datetime | None]]] = {}
    try:
        for f in market_read.filing_items(ciks, "8-K", first - timedelta(days=FILES_RESULTS_DAYS)):
            if f.get("item") == "2.02":
                accepted.setdefault(str(f["cik"]), []).append(f.get("accepted_at"))
        for form in PERIODIC_FORMS:
            for f in market_read.filing_items(ciks, form, first - older):
                filing, period = _as_date(f.get("filing_date")), _as_date(f.get("report_date"))
                if filing is not None and period is not None and filing <= today:
                    periodic.setdefault(str(f["cik"]), []).append((filing, form, period, f.get("accepted_at")))
        # A list is read again only when the company files, so a quiet one is as fresh as the newest list of the last good run
        # (``module_fundamentals.events``): CAG's was of 3 December, and nothing filed since is what the card has to say.
        run = _filings_run_day()
        listed = {str(c["cik"]): max(own_list, run or own_list)
                  for c in market_read.fundamental_companies({str(r["ticker"]) for r in past.values()})
                  if c.get("cik") and (own_list := _as_date(c.get("submissions_as_of")))}
        reported = {cik: [(_as_date(r["report_date"]), _as_date(r.get("period_end"))) for r in own]
                    for cik, own in _believable_results(ciks, first - timedelta(days=report_day.SAME_REPORT_DAYS)).items()}
        filed = _filings_near_reports(reported.keys() & listed.keys(), first - timedelta(days=US_FILER_DAYS))
        bare = {(cik, d) for cik, days in filed.items() for d, end in reported[cik] if stored_results.mark_unfiled(
            [{"report_date": d}], {f for f, periods in days.items() if abs((f - d).days) > stored_results.FILING_DAYS or _of_period(periods, end)},
            min(listed[cik], today))[0].get("unfiled")}
        out = {}
        for (cik, day), row in past.items():
            if None in accepted.get(cik, ()):
                continue
            awaited = _as_date(row.get("fiscal_period_end"))
            own = [(filing, form, at) for filing, form, period, at in sorted(periodic.get(cik, ()), key=lambda f: f[:3]) if filing >= day
                   and (abs(period - awaited).days <= OWN_REPORT_DAYS if awaited
                        else (day - period).days <= SAME_PERIOD_DAYS and (filing - day).days <= OWN_REPORT_DAYS)]
            papers = tuple((filing, _of_period((period,), awaited)) for filing, _, period, _ in periodic.get(cik, ()) if day - older <= filing < day)
            times = sorted(a.replace(tzinfo=timezone.utc).astimezone(NY) for a in accepted.get(cik, ()))
            out[cik, day] = report_day.Evidence(tuple(a for a in times if a.date() <= today), tuple(own),
                                                tuple(d for d, _ in reported.get(cik, ()) if d <= today and (
                                                    (cik, d) not in bare or d >= day - timedelta(days=OWN_REPORT_DAYS))),
                                                listed.get(cik), later.get((cik, day)), papers)
    except Exception as exc:  # noqa: BLE001 - the calendar's own day stands then
        _note_once("the signs of a report", exc)
        return {}
    return out


def _second_calendar(rows, used, today: date) -> dict[tuple[str, date], tuple[date, str | None]]:
    """``{(cik, calendar day): (day, session)}``: the first later day Alpha Vantage's fresh calendar names for a company whose
    row in ``used`` is another calendar's (``calendar_rows`` leaves that day out)."""
    named: dict[str, list[tuple[date, str | None]]] = {}
    for r, _ in calendar_rows([r for r in rows if r.get("source") == AV_CALENDAR_SOURCE], today)[0]:
        named.setdefault(str(r.get("cik")), []).append((_as_date(r["report_date"]), _calendar_session(r.get("report_time"))))
    out = {}
    for r, _ in used:
        cik, day = str(r.get("cik")), _as_date(r["report_date"])
        if after := [n for n in named.get(cik, ()) if n[0] > day]:
            out[cik, day] = min(after, key=lambda n: n[0])
    return out


def av_calendar_items(days, today=None) -> tuple[dict, date | None]:
    """``({(report day, session): [calendar item, ...]}, snapshot day)`` from the served calendars of
    ``fundamentals.earnings_event``: Finnhub's (``finnhub/earnings_calendar``, the served day since #1860, avo 9 Dec
    2026), then Alpha Vantage's for a name Finnhub does not list. UW calls are off since 7 Dec 2026.

    Each item carries ``source`` ("Finnhub" or "AV"). One entry per weekday pair up to the last report day a used
    snapshot holds, empty list included. A report with no time of day (or Finnhub's ``dmh``) goes under
    ``afterhours`` with ``earnings_time`` "Other", as the watchlist augmentation does. Which rows stand, and how old
    a snapshot may be, is ``core.earnings_dates.calendar_rows``. Read only.

    A report the calendar still waits for although its 10-Q or 10-K is out (``reports_already_filed``) carries the filing day
    as its ``report_day``, without a session; its ``calendar_date``, ``filed_form`` and ``filed_at`` keep what moved it
    (#2830; the card's hour can come from the last, ``shown.release_time``), and its ``results_date`` an 8-K with results long
    before that filing (``results_before_filing``, #2890). It stands under the filing day, and under the calendar's day when only
    that one was asked for: the page of today must not lose a company because its report came out earlier.

    A report whose day has come takes the day ``report_day.decide`` finds, with its ``day_state`` and ``day_note`` (#2990), and
    stands under it by the same rule. So a report that came up to ``OWN_REPORT_DAYS`` late is found although its calendar day was not
    asked for.

    ``cik`` and ``awaited_period`` (the end of the period a calendar names, or None) say which report it is (#3183).

    A row a later snapshot of its calendar no longer lists is no report day (``core.earnings_dates.superseded_rows``). It gives a
    card only where the store shows that its report is out, under that report's day.
    """
    wanted = [d for d in days or () if isinstance(d, date) and d.weekday() < 5]
    if not wanted:
        return {}, None
    today = _as_date(today) or calendar.today_ny()
    try:
        from .shown import OWN_REPORT_DAYS
        rows = market_read.earnings_events(start=min(wanted) - timedelta(days=OWN_REPORT_DAYS))
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("earnings_event", exc)
        return {}, None
    gone = {id(r) for r, _ in superseded_rows(rows, today)}          # over all rows: the days asked for must not decide it
    asked = [r for r in rows if id(r) not in gone and _as_date(r.get("report_date")) is not None and _as_date(r["report_date"]) >= min(wanted)]
    used, as_of = calendar_rows(asked, today)
    if not used:
        _note_once("earnings_event")
        return {}, None
    last = max(_as_date(r["report_date"]) for r, _ in used)
    out = {(d, s): [] for d in wanted if d <= last for s in ("premarket", "afterhours")}
    used += [(r, label) for r, label in calendar_rows(rows, today)[0]      # its day was not asked for, its report's may be
             if _as_date(r["report_date"]) < min(wanted)]
    listed = len(used)
    used = _with_periods(used, rows)
    used += _no_longer_listed(rows, used, today)
    keys = [(str(r.get("cik")), _as_date(r["report_date"])) for r, _ in used]
    # Two rows of one company on one day share a key: the first one alone says which period is awaited, so never a row the calendar
    # dropped of another share class (Gemini on #3307).
    waiting = list(dict(zip(reversed(keys), (r for r, _ in reversed(used)))).values())
    filed = reports_already_filed(waiting, today)
    filed |= _awaited_results(waiting, filed, today, set(keys[listed:]) - set(keys[:listed]))      # another share class can still be listed
    results = results_before_filing(waiting, filed)
    seen = report_evidence(waiting, _second_calendar(rows, used, today), today)
    placed: set[tuple[str, date]] = set()
    named: dict[tuple, set] = {}      # one calendar can list a day twice with two estimates: nothing says which is right (MSS)
    for r, _ in used:
        if (estimate := _num(r.get("eps_estimate"))) is not None:
            named.setdefault((r.get("source"), str(r["ticker"]).upper(), _as_date(r["report_date"])), set()).add(estimate)
    for n, (r, label) in enumerate(used):
        day = _as_date(r["report_date"])
        moved = filed.get((str(r.get("cik")), day))
        is_out = moved[0] if moved else None
        if is_out == day:           # a dropped day that was the report's day after all: nothing moves
            moved = None
        session = None if moved else _calendar_session(r.get("report_time"))
        found = seen.get((str(r.get("cik")), day))
        own = report_day.decide(day, session, found, today, f"{SOURCE_NAMES.get(label, label)}'s calendar") if found and not moved else None
        if own:
            session = own.session
        key = (day, session or "afterhours")
        if (stands := moved[0] if moved else own.day if own else None) and (stands, session or "afterhours") in out:
            key = (stands, session or "afterhours")
        ticker = str(r["ticker"]).upper()
        if n >= listed and key[0] != (is_out or (own.day if own and own.state == report_day.OUT else None)):
            continue
        if key not in out or (ticker, stands or day) in placed:
            continue
        placed.add((ticker, stands or day))
        estimates = named.get((r.get("source"), ticker, day), ())
        item = {"symbol": ticker, "street_mean_est": min(estimates) if len(estimates) == 1 else None,
                "report_time": "" if moved else r.get("report_time") or "", "source": label,
                "cik": r.get("cik"), "awaited_period": _as_date(r.get("fiscal_period_end"))}
        if own:
            item |= {"day_state": own.state, "day_note": own.note}
            if own.day != day:
                item |= {"report_day": own.day, "calendar_date": day.isoformat(), "report_time": own.session or "",
                         "filed_at": own.filed_at}
        if moved:
            item |= {"report_day": moved[0], "calendar_date": day.isoformat(), "filed_form": moved[1], "filed_at": moved[2]}
            if early := results.get((str(r.get("cik")), day)):
                item["results_date"] = early.isoformat()
        if session is None:
            item["earnings_time"] = "Other"
        out[key].append(item)
    return out, as_of


# ── The liquidity gate without UW: the nightly Alpaca chain's per-expiry sums (options 4) ────────────────────────

def _straddle_move(rows: list[dict], report: date, report_time) -> float | None:
    """The expected move (a ratio) off one evening's per-expiry ``rows``: ``EXPECTED_MOVE_STRADDLE_SHARE`` x the at-the-money
    call plus put mid over the spot, of the first expiry that holds the report; None when that expiry lacks a part."""
    from revenuechaser.rcdata.build.options.ibkr_earnings_straddle import first_expiry
    exp = {_as_date(r.get("expiry")).strftime("%Y%m%d"): r for r in rows if _as_date(r.get("expiry"))}
    row = exp.get(first_expiry(report, report_time, exp)) or {}
    call, put, spot = (_num(row.get(k)) for k in ("atm_call_mid", "atm_put_mid", "spot"))
    return EXPECTED_MOVE_STRADDLE_SHARE * (call + put) / spot if call is not None and put is not None and spot else None


def _moves_before(reports: dict[str, tuple[date, object]], results: dict[str, str]) -> dict[str, float]:
    """``{ticker: expected move}`` of the reports that are out, from the last stored evening before each one (#2822; avo,
    25 Dec 2026). ``reports`` holds the calendar's day and time, ``results`` the ISO day of an 8-K with results long before
    that day. The evening is before the day the card takes for the report (``shown.own_report``), because the calendar's day
    can be a guess. That day can also be a preliminary result's, so the expiry holds the latest of the three days (#3159)."""
    from .shown import own_report
    known = {t: _as_date(results.get(t)) or day for t, (day, _) in reports.items()}
    filed = confirmed_reports(known)
    own = {t: _as_date(own_report(day.isoformat(), [], filed.get(t, ()))[0]) or day for t, day in known.items()}
    by: dict[str, list[dict]] = {}
    try:
        for r in market_read.straddles_before(own, store_reads.EVENING_BEFORE_DAYS):
            by.setdefault(r["ticker"], []).append(r)
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("option_quote", exc)
    moves = {t: _straddle_move(rows, max(own[t], known[t], reports[t][0]), reports[t][1]) for t, rows in by.items()}
    return {t: m for t, m in moves.items() if m is not None}


def liquidity_rows(tickers, cal_meta: dict | None = None, today=None) -> dict[str, dict]:
    """``{ticker: screener answer}`` from the served ``option_expiry_liquidity`` (UW off since 7 Dec 2026).

    The answer carries the fields the gates and the liquidity label read off a UW screener row, under UW's names:
    ``call_volume``, ``put_volume``, ``total_open_interest`` (call plus put, every expiry; None when none of them has one,
    #3211), ``call_premium`` and ``put_premium``; and ``expected_move_perc`` (a ratio, as UW's; :func:`_straddle_move`),
    when ``cal_meta`` gives the report day and the expiry has both mids. The sums are the newest session's. So is the move of a coming report; a report
    on or before that session's day is out, ``report_out`` says so, and its move is that of the evening before it
    (:func:`_moves_before`), or absent when no such evening is stored. A
    name is not covered when the table is empty or unreadable, or its newest session lags ``calendar_max_lag()``
    sessions behind ``today``. Read only; a store error is "nothing stored".
    """
    wanted = {str(t).strip().upper() for t in (tickers or ()) if str(t or "").strip()}
    if not wanted:
        return {}
    try:
        today = _as_date(today) or calendar.today_ny()
        rows = market_read.expiry_liquidity(sorted(wanted))
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("option_expiry_liquidity", exc)
        return {}
    sessions = [s for s in (_as_date(r.get("session_date")) for r in rows or ()) if s is not None]
    lag = _sessions_after(max(sessions), today) if sessions else None
    if lag is None or lag > calendar_max_lag():
        _note_once("option_expiry_liquidity")
        return {}
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(str(r.get("ticker") or "").upper(), []).append(r)
    out: dict[str, dict] = {}
    past: dict[str, tuple[date, object]] = {}
    results: dict[str, str] = {}
    for ticker, group in by.items():
        if ticker not in wanted:
            continue
        ans = {k: sum(int(r.get(k) or 0) for r in group) for k in ("call_volume", "put_volume")}
        oi = [int(r[k]) for r in group for k in ("call_open_interest", "put_open_interest") if r.get(k) is not None]
        ans["total_open_interest"] = sum(oi) if oi else None
        for k in ("call_premium", "put_premium"):
            ans[k] = sum(_num(r.get(k)) or 0.0 for r in group)
        ans["source"] = "thetadata" if str(group[0].get("source") or "").startswith("thetadata") else "alpaca"
        cal = (cal_meta or {}).get(ticker) or {}
        report = _as_date(cal.get("earnings_date") or cal.get("report_date"))
        when = cal.get("report_time") or cal.get("earnings_time")
        if report is not None and report <= max(sessions):
            ans["report_out"], past[ticker] = True, (report, when)
            results[ticker] = cal.get("results_date") or ""
        elif report is not None and (move := _straddle_move(group, report, when)) is not None:
            ans["expected_move_perc"] = move
        out[ticker] = ans
    for ticker, move in (_moves_before(past, results) if past else {}).items():
        out[ticker]["expected_move_perc"] = move
    return out


# ── D37: the economic calendar (rate events) ─────────────────────────────────────────────────────────────────────

def _event_day(ts) -> date | None:
    """The New York date of a UW economic event (``event_ts`` is UTC epoch seconds)."""
    try:
        return datetime.fromtimestamp(float(ts), NY).date()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _is_rate_event(row: dict) -> bool:
    """FOMC, or a report whose text names CPI — the two releases that move the whole yield curve.

    Payrolls, GDP and the fed-speaker slots are not rate events (a bad print there is a growth story). The match is
    on the served text, so 'CPI', 'CPI, Y/Y%' and 'Core CPI, M/M%' all count while 'PPI' and
    'Ex-Food & Energy PPI' do not.
    """
    kind = str(row.get("type") or "").strip().lower()
    if kind == "fomc":
        return True
    if kind != "report":
        return False
    text = str(row.get("event") or "").lower()
    if text in ("interest rate", "fed interest rate decision"):   # the FOMC decision row served as a report
        return True
    return "cpi" in text or "consumer price" in text or "inflation rate" in text   # TradingView: "Inflation Rate YoY"


def rate_events() -> list[dict]:
    """Every served ``market.economic_event`` row (``session_date``, ``event_ts``, ``event``, ``type``): one read per
    run, handed to :func:`rate_event_overlap` for each card. ``session_date`` is the row's snapshot day, the sweep a
    row came from. A missing file or a read error is an empty list."""
    try:
        rows = market_read.economic_events()
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("economic_event", exc)
        return []
    return [{"session_date": r["snapshot_date"], "event_ts": r["event_ts"], "event": r["event"], "type": r["type"]}
            for r in rows]


def rate_event_window(report_date) -> tuple[date, date] | None:
    """``(start, end)``: the trading day before ``report_date`` and the trading day after it (±1 trading day).

    ``next_trading_day(d)`` is already the first trading day after ``d``, so a Monday report ends on Tuesday and a
    Friday one on Monday. None for a date outside the holiday table.
    """
    d = _as_date(report_date)
    if d is None:
        return None
    try:
        return calendar.previous_trading_day(d - timedelta(days=1)), calendar.next_trading_day(d)
    except ValueError:
        return None


def rate_event_overlap(report_date, events: list[dict] | None = None) -> bool | None:
    """Is an FOMC/CPI event inside ``report_date`` ± 1 trading day (:func:`rate_event_window`)?

    ``True``/``False`` when the stored ``economic_calendar`` spans the window, ``None`` when it does not — the
    store holds the current and next week, so a report three months out has no answer and R6 must not turn a
    missing calendar into a rate event. The event's day is its New York date, never its UTC one (a 23:30 ET release is
    the same session in New York, the next day in UTC).

    The writer keeps every session's sweep, so a release that was moved keeps its old date in the older sweeps
    (review D-1). The answer comes from one sweep only: the newest ``session_date`` whose own rows span the window.

    ``events`` is the run's one :func:`rate_events` read; without it the table is read here.
    """
    window = rate_event_window(report_date)
    if window is None:
        return None
    start, end = window
    rows = rate_events() if events is None else events
    sweeps: dict[date | None, list[tuple[date, dict]]] = {}
    for r in rows:
        day = _event_day(r.get("event_ts"))
        if day is not None:
            sweeps.setdefault(_as_date(r.get("session_date")), []).append((day, r))
    for session in sorted(sweeps, key=lambda s: s or date.min, reverse=True):
        dated = sweeps[session]
        if min(d for d, _ in dated) > start or max(d for d, _ in dated) < end:
            continue
        return any(start <= d <= end and _is_rate_event(r) for d, r in dated)
    return None


# ── D01: the daily price bars (the reaction window) ──────────────────────────────────────────────────────────────

# The keys the pipeline and ``history.packet_ohlc`` read from an ``ohlc_year`` bar — nothing else is mapped.
_OHLC_KEYS = ("open", "high", "low", "close", "volume")


def _bar(values: dict) -> dict:
    """One stored bar in the shape the provider serves (``date`` first, then the five numbers)."""
    out = {"date": values["date"]}
    for k in _OHLC_KEYS:
        v = values.get(k)
        try:
            out[k] = None if v is None else float(v)
        except (TypeError, ValueError):
            out[k] = None
    return out


def ohlc_bars(tickers) -> dict[str, list[dict]]:
    """``{ticker: live-shaped bars}`` from the stored D01 daily bars, oldest first, the last 270 per ticker.

    One ``prices.daily_bars`` read for the lot (K8a window: from ``latest_complete_session() - 400d`` on), nominal
    basis — the bars as served, with the splits and dividends in ``price_actions`` applied on read. A ticker with no
    bar is absent from the map: the name has no bars (and the pipeline only uses a series whose last bar is
    the latest complete session, which is what the reaction columns anchor on).
    """
    names = sorted({str(t).upper() for t in (tickers or []) if t})
    if not names:
        return {}
    from revenuechaser.core import prices
    start = calendar.latest_complete_session() - timedelta(days=_OHLC_LOOKBACK_DAYS)
    try:
        frame = prices.daily_bars(names, basis="nominal", start=start)
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("price_bars_daily", exc)
        return {}
    out: dict[str, list[dict]] = {}
    for rec in frame.to_dict("records"):
        ticker = str(rec.get("ticker") or "").upper()
        d = _as_date(rec.get("session_date"))
        if not ticker or d is None:
            continue
        out.setdefault(ticker, []).append(_bar({**rec, "date": d.isoformat()}))
    for ticker, bars in out.items():
        bars.sort(key=lambda b: b["date"])
        out[ticker] = bars[-_OHLC_MAX_BARS:]
    return out


def confirmed_reports(report_days: dict) -> dict[str, list[str]]:
    """``{ticker: ISO days}`` of the results that happened: the filing days of the served 8-Ks with item 2.02 around each name's
    report day, up to today. Such a row has a CIK and no ticker, so the names are matched by company. Shown only (#2819);
    a failed read leaves every name without one."""
    from .shown import OWN_REPORT_DAYS
    span, today = timedelta(days=OWN_REPORT_DAYS), calendar.today_ny()
    past = {str(t).upper(): d for t, d in report_days.items() if d is not None and d - span <= today}
    if not past:
        return {}
    try:
        cik_of = {str(c["ticker"]).upper(): str(c["cik"]) for c in market_read.fundamental_companies(past) if c.get("cik")}
        filed: dict[str, set[date]] = {}
        for r in market_read.earnings_events(start=min(past.values()) - span, end=today):
            if r.get("confirmed") and (day := _as_date(r.get("report_date"))) is not None:
                filed.setdefault(str(r.get("cik")), set()).add(day)
    except Exception as exc:  # noqa: BLE001 - shown only; the cards stand without it
        _note_once("earnings_event 8-K", exc)
        return {}
    near = {t: sorted(d.isoformat() for d in filed.get(cik_of.get(t), ()) if abs(d - past[t]) <= span) for t in past}
    return {t: days for t, days in near.items() if days}


def release_times(reported: dict) -> dict[str, list[datetime]]:
    """``{ticker: UTC times}``, oldest first: when EDGAR accepted each 8-K with results (item 2.02) of the companies of
    ``reported`` (``store_reads.reported_quarters``), back to the reports Edge reads (#2825). A company that filed none in that
    time is absent; one whose 8-Ks carry no stored time has an empty list. Shown, and R6's beta leaves the reaction days
    out by it. A failed read, or one that finds no 8-K of anybody, gives every name an empty list, so no card calls a company foreign
    because of it, and R6 drops no day; ``input_sources["release_times"]`` then counts none."""
    from .shown import EDGE_REPORTS, OWN_REPORT_DAYS
    today, cik_of, days = calendar.today_ny(), {}, []
    for ticker, rows in (reported or {}).items():
        past = sorted((d for r in rows if (d := _as_date(r.get("report_date"))) is not None and d <= today), reverse=True)
        if past:
            cik_of[ticker] = str(rows[0]["cik"])
            days.append(past[:EDGE_REPORTS + 1][-1])             # one more: the card's own report can be stored already
    if not days:
        return {}
    filed: dict[str, list[datetime]] = {}
    try:
        for r in market_read.filing_items(set(cik_of.values()), "8-K", min(days) - timedelta(days=OWN_REPORT_DAYS)):
            if r.get("item") == "2.02":
                filed.setdefault(str(r["cik"]), []).append(r.get("accepted_at"))
    except Exception as exc:  # noqa: BLE001 - the cards stand without it
        _note_once("filing_item 8-K times", exc)
        filed = {}
    if not filed:
        return {t: [] for t in cik_of}
    return {t: sorted(a for a in filed[cik] if a is not None) for t, cik in cik_of.items() if cik in filed}


def past_closes(tickers) -> dict[str, list[dict]]:
    """``{ticker: [{"date", "close"}, ...]}``, oldest first: the stored daily closes the past reports' moves and the shown
    price are read from (#2819). The nominal basis of :func:`ohlc_bars`, over a longer window; no rule reads these."""
    names = sorted({str(t).upper() for t in (tickers or []) if t})
    if not names:
        return {}
    from revenuechaser.core import prices
    start = calendar.latest_complete_session() - timedelta(days=_PAST_CLOSES_DAYS)
    try:
        frame = prices.daily_bars(names, basis="nominal", start=start)
    except Exception as exc:  # noqa: BLE001 - shown only; the cards stand without it
        _note_once("price_bars_daily", exc)
        return {}
    out: dict[str, list[dict]] = {}
    for rec in frame.to_dict("records"):
        day, close = _as_date(rec.get("session_date")), _num(rec.get("close"))
        if rec.get("ticker") and day is not None and close is not None and close > 0:
            out.setdefault(str(rec["ticker"]).upper(), []).append({"date": day.isoformat(), "close": close})
    for bars in out.values():
        bars.sort(key=lambda b: b["date"])
    return out


# ── #644: the /earnings/{ticker} tape the earnings set stores ────────────────────────────────────────────────────

#: The tape columns the scoring reads, under UW's own names (the build stores them under the same names, so a
#: stored row and the old live one could not drift apart).
#: ``report_source`` is the build's name for UW's ``source``; the scoring does not read it.
_TAPE_DOUBLES = ("actual_eps", "street_mean_est", "price", "expected_move", "expected_move_perc",
                 "pre_earnings_move_1d", "pre_earnings_move_3d", "pre_earnings_move_1w", "pre_earnings_move_2w",
                 "post_earnings_move_1d", "post_earnings_move_3d", "post_earnings_move_1w", "post_earnings_move_2w",
                 "long_straddle_1d", "long_straddle_1w", "short_straddle_1d", "short_straddle_1w")


def _tape_item(row: dict) -> dict:
    """One served ``earnings_tape`` row as a row of UW's ``/earnings/{ticker}`` answer.

    The dates come back as ISO text, the shape the scoring reads (``str(h["report_date"])[:10]`` on a live row);
    a NULL double stays None, which every rule treats as "no signal", never as a zero.
    """
    out: dict = {"ticker": str(row.get("ticker") or "").strip().upper(),
                 "report_time": row.get("report_time") or None,
                 "source": row.get("report_source") or None}
    for name in ("report_date", "ending_fiscal_quarter"):
        day = _as_date(row.get(name))
        out[name] = day.isoformat() if day is not None else None
    for name in _TAPE_DOUBLES:
        out[name] = _num(row.get(name))
    return out


def earnings_tape(tickers, today=None) -> dict[str, list[dict]]:
    """``{ticker: tape rows, newest report first}`` from the stored earnings set's tape (#644).

    One row per report of the ``/earnings/{ticker}`` answer: the completed prints the reaction columns, the edge
    median and the straddle median read, and the upcoming event (``rows[0]``) the card's report time, expected
    move and estimate come from. The board made one request per scored name for this.

    A name's rows are the **newest session the tape holds for that name**, because a name is only in the earnings
    set on the two evenings before its report: one ``max(session_date)`` over the table would serve the names that
    report next and drop every other. A name is **not** covered when

    * the table is empty or unreadable;
    * its newest session lags ``calendar_max_lag()`` sessions behind ``today`` (default New York's today) — the
      same freshness gate :func:`liquidity_rows` applies;
    * its upcoming event is today or the next trading day — UW moved the expected move, the estimate and the
      report time during the day for a name about to report, so the stored evening is not used for it.

    A name that is absent has no tape (no provider is asked since #1860). Read only: never a provider call, and a store error is
    "nothing stored".
    """
    wanted = {str(t).strip().upper() for t in (tickers or ()) if str(t or "").strip()}
    if not wanted:
        return {}
    try:
        today = _as_date(today) or calendar.today_ny()
    except ValueError:
        today = calendar.today_ny()
    live_always = {today.isoformat()}
    try:
        live_always.add(calendar.next_trading_day(today).isoformat())
    except ValueError:
        pass
    try:
        rows = market_read.earnings_tape(sorted(wanted))
    except Exception as exc:  # noqa: BLE001 - a Fetch must never fail on the store
        _note_once("earnings_tape", exc)
        return {}
    if not rows:
        _note_once("earnings_tape")
        return {}
    newest: dict[str, date] = {}
    for row in rows:
        ticker = str(row.get("ticker") or "").strip().upper()
        session = _as_date(row.get("session_date"))
        if ticker in wanted and session is not None and session > newest.get(ticker, date.min):
            newest[ticker] = session
    out: dict[str, list[dict]] = {}
    for ticker, session in newest.items():
        lag = _sessions_after(session, today)
        if lag is None or lag > calendar_max_lag():
            continue
        tape = [_tape_item(r) for r in rows
                if str(r.get("ticker") or "").strip().upper() == ticker
                and _as_date(r.get("session_date")) == session]
        # ``read.earnings_tape`` orders by report date descending, the order UW's own answer has.
        if any(r["report_date"] in live_always for r in tape):
            continue
        if tape:
            out[ticker] = tape
    if not out:
        _note_once("earnings_tape")
    return out
