"""``alphavantage/earnings_transcripts``: the words spoken on each company's last reported earnings call.

``GET <RC_ALPHAVANTAGE_BASE>/query?function=EARNINGS_CALL_TRANSCRIPT&symbol=<t>&quarter=<YYYYQn>&apikey=...``
answers JSON: top-level ``symbol``, ``quarter`` and ``transcript``, a list of turns each with exactly ``speaker``,
``title``, ``content`` and ``sentiment``. Measured on the live key 21 Nov 2026 (#1214): 48 turns and ~48 KB of text
for one call, titles ``Analyst``, ``CEO``, ``CFO``, ``Operator`` and ``Vice President of Investor Relations``, and
**the free tier serves it** (no ``Note`` / ``Information`` / ``Error Message`` key on an answer that carries a call).

**The quarter is Alpha Vantage's own label, read off its own ``EARNINGS`` answer** (avo, 7 Dec 2026 11:07 Amsterdam:
"direk AV nin verdigine gore yapalim"). The label is the company's fiscal quarter, named by the calendar year the
fiscal year ends in (measured: MSFT ``2025Q1`` is the quarter that ended September 2024; NVDA ``2027Q3`` is "the
third quarter of fiscal 2027", the Nov 2026 call). Compustat's ``fyearq`` is one year lower for a January-May year
end, which is why asking with it fetched a year-old call for 20 of the first 56 (#1870). So before a company's call
is asked, ``alphavantage/earnings`` must hold an answer of it newer than its last report
(``av_earnings.fiscal_of``: the fiscal year end month and the newest reported quarter); the run asks ``EARNINGS``
first when it does not, through the same keys. ``earnings_report_history`` only says which companies have reported
in the last ``HISTORY_DAYS`` and when; no label is taken from it.

**One request per (ticker, fiscal quarter), and a raw file is the resume marker.** A past quarter's call does not
change, so a quarter already on disk is never fetched again; each key's 25 requests a day
(``caps.DAY_CAPS``, ``av_keys``) buy new transcripts, and coverage climbs day by day instead of costing anything
per run. The run stops cleanly at the cap (``base.CapReached`` from
``ctx.check_cap``) and the names it did not reach are the next day's work. That shape is the owner's decision of
21 Nov 2026 (the free tier, not a paid plan).

``Information`` is **a refusal, not an empty call.** The same measurement asked ``NVDA`` ``2025Q4`` and got
``{"Information": ...}`` with no ``transcript``: that is the provider declining (a limit, or an endpoint it will
not serve), and treating it as "this company has no transcript" would write a false absence and never retry. So
``parse`` raises ``SourceError`` for it and no raw file is kept.

Raw: ``raw/alphavantage/earnings_transcripts/<ticker>/<quarter>.json.gz`` with a ``.meta.json`` (the URL without
its query -- the key travels in the query string and is never logged or stored). Parquet:
``parquet/alphavantage/earnings_transcripts/ticker=<t>/quarter=<q>/part-0.parquet``, one row per turn. Staging:
``stg_av_transcript``; ``fundamentals/tables`` builds ``earnings_transcript`` from it.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from ....core import calendar, credentials
from ....core.identity.sources import norm_ticker
from ... import retried_issues
from .. import base
from .. import dirty as dirty_set
from . import KIND, av_estimates, av_keys, common

NAME = "alphavantage/earnings_transcripts"
PROVIDER = "alphavantage"
KEY = "alphavantage"
STAGING = "stg_av_transcript"
FUNCTION = "EARNINGS_CALL_TRANSCRIPT"
#: The provider's own refusal keys. An answer carrying one is a refusal, never a call with no turns.
REFUSALS = ("Note", "Information", "Error Message")
#: A turn's own fields, in the order the provider sends them.
TURN_FIELDS = ("speaker", "title", "content", "sentiment")
#: One call every 1.1 s (avo, 26 Dec 2026: one second; the tenth keeps two calls that travel at different speeds from
#: landing in one second, which costs the key its day). Alpha Vantage's own refusal text (read 7 Dec 2026, #1323):
#: "Please consider spreading out your free API requests more sparingly (1 request per second) ... raise the
#: per-second burst limit". A window of 5 a minute (#1807) still let 5 calls go in the same second, so a run kept 5 of
#: 24; the burst limit is per second.
#: Alpha Vantage publishes no window on its limits page, so this stays here and not in ``caps``.
AV_PACE = (1, 1.1)
SCHEMA = [("ticker", "TEXT"), ("quarter", "TEXT"), ("seq", "INTEGER"), ("speaker", "TEXT"), ("title", "TEXT"),
          ("content", "TEXT"), ("provider_sentiment", "DOUBLE"), ("source_as_of", "DATE"),
          ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]


def base_url() -> str:
    return (os.getenv("RC_ALPHAVANTAGE_BASE") or "https://www.alphavantage.co").rstrip("/")


def av_pacer(ctx: base.RunContext, counter: str = PROVIDER) -> base.Pacer:
    """The run's Alpha Vantage pacer (``AV_PACE``) of one key (``av_keys``), shared by every dataset of the run."""
    key = f"_pacer_{counter}_measured"
    if key not in ctx.pending:
        ctx.pending[key] = base.Pacer(*AV_PACE, clock=ctx.clock, sleep=ctx.sleep)
    return ctx.pending[key]


def quarter_label(fiscal_year, fiscal_quarter) -> str | None:
    """``YYYYQn`` for a fiscal year and quarter, or ``None`` when either is missing or out of range."""
    try:
        year, quarter = int(fiscal_year), int(fiscal_quarter)
    except (TypeError, ValueError):
        return None
    return f"{year}Q{quarter}" if 1900 <= year <= 2200 and 1 <= quarter <= 4 else None


#: "third quarter of fiscal 2027", "second quarter 2026", "fiscal year 2025 fourth quarter": what a call says it is.
SPOKEN = re.compile(r"\b(first|second|third|fourth)[- ]quarter(?:\s+of)?(?:\s+fiscal)?(?:\s+year)?\s+(20\d\d)\b"
                    r"|\bfiscal(?:\s+year)?\s+(20\d\d)\s+(first|second|third|fourth)[- ]quarter\b", re.I)
ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def spoken_label(turns: list[dict], first: int = 4) -> str | None:
    """The ``YYYYQn`` a call names for itself in its first turns, or None when it names none."""
    for t in turns[:first]:
        m = SPOKEN.search(str(t.get("content") or ""))
        if m:
            word, year = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
            return quarter_label(year, ORDINAL[word.lower()])
    return None


def raw_path(ticker: str, quarter: str) -> Path:
    return common.raw_dir(NAME) / str(ticker) / f"{quarter}.json.gz"


def held(ticker: str, quarter: str) -> bool:
    """Whether this (ticker, quarter) is already on disk. A past quarter's call never changes, so this is the
    resume marker: it is what keeps a backfill from spending the day's budget on the same names again."""
    return raw_path(ticker, quarter).exists()


#: How long an answer with no turns is left alone. Alpha Vantage has no call at all for some names (UEC, UROY) and
#: none yet for a quarter just reported; asked every run they cost 19 of a run's calls (run 2167, 8 Dec 2026).
EMPTY_DAYS = 7


def empty_path(ticker: str, quarter: str) -> Path:
    return common.raw_dir(NAME) / str(ticker) / f"{quarter}.empty"


#: An old quarter's call that Alpha Vantage does not have will not appear later: asked again only after a year
#: (avo, 12 Dec 2026: the whole history back to 2017 is fetched, so most "no call" answers are about old quarters).
OLD_EMPTY_DAYS = 365


def empty_lately(ticker: str, quarter: str) -> bool:
    """Whether this (ticker, quarter) answered with no turns in the last ``EMPTY_DAYS`` days, or in the last
    ``OLD_EMPTY_DAYS`` for a quarter labelled two or more years before this year."""
    days = OLD_EMPTY_DAYS if quarter[:4].isdigit() and int(quarter[:4]) <= calendar.today_ny().year - 2 else EMPTY_DAYS
    try:
        return time.time() - empty_path(ticker, quarter).stat().st_mtime < days * 86400
    except OSError:
        return False


def label_asked_path(ticker: str, as_of: date) -> Path:
    return common.raw_dir(NAME) / str(ticker) / f"label-{as_of.isoformat()}.asked"


#: A company whose stored ``EARNINGS`` answer is younger than this many days is not asked for its label again. Asked
#: daily, 470 companies cost 14 % of every day of 20-23 Dec 2026 and 459 of them still had no newer label.
LABEL_DAYS = 7
#: A company that reports within this many days, or reported in the last ``av_earnings.RECENT_DAYS``, is asked daily.
LABEL_SOON_DAYS = 3


def label_asked(ticker: str, as_of: date) -> bool:
    """Whether this ticker's ``EARNINGS`` answer was asked already for ``as_of``. Its label is read from the served
    fundamentals file, which a fetch-only run does not rebuild, so without this mark every run of the day asked
    the same answers again (10 Dec 2026: 3 of each 2-minute run's 5 calls)."""
    return label_asked_path(ticker, as_of).exists()


class KeyRefused(base.CapReached):
    """Alpha Vantage itself said the key's day is over, whatever our own count says."""


def refuse(body: dict, name: str) -> None:
    """Raise for an Alpha Vantage refusal: ``KeyRefused`` when it says the key's day is over ("... requests per
    day"), so the run drops that key and goes on with the others; ``SourceError`` for any other refusal."""
    refused = [k for k in REFUSALS if k in body]
    if not refused:
        return
    # Named from our own list, never echoed from the answer: it could repeat the request, and the key is in it.
    if any("per day" in str(body.get(k) or "").lower() for k in refused):
        raise KeyRefused(f"{name}: the key's day is over ({', '.join(refused)})")
    raise base.SourceError(f"{name}: the provider refused ({', '.join(refused)})")


def parse(text: str) -> list[dict]:
    """The call's turns, in the order spoken; ``SourceError`` for a refusal or an answer of another shape."""
    try:
        body = json.loads(text or "")
    except ValueError as exc:
        raise base.SourceError(f"{NAME}: the answer is not JSON") from exc
    if not isinstance(body, dict):
        raise base.SourceError(f"{NAME}: the answer is not an object")
    refuse(body, NAME)
    turns = body.get("transcript")
    if not isinstance(turns, list):
        raise base.SourceError(f"{NAME}: no transcript list in the answer")
    out = []
    for seq, turn in enumerate(turns):
        if not isinstance(turn, dict):
            continue
        out.append({"seq": seq,
                    "speaker": (str(turn.get("speaker") or "").strip() or None),
                    "title": (str(turn.get("title") or "").strip() or None),
                    "content": (str(turn.get("content") or "").strip() or None),
                    "provider_sentiment": _num(turn.get("sentiment"))})
    return out


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def wanted(rows: list[dict], tickers: dict[str, list[str]], fiscal_of,
           as_of: date | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """``([(ticker, label)], [ticker that needs an EARNINGS answer first])`` for the companies that reported.

    ``rows`` are ``earnings_report_history`` rows (keyed by CIK, which is why ``tickers`` -- the universe's
    ``{cik: [ticker]}`` -- is passed in): they say only that a company reported and when. The label is Alpha
    Vantage's, from ``fiscal_of(ticker)`` (``av_earnings.fiscal_of``). A company with no answer, or whose answer
    predates its newest report, goes to the second list: its ``EARNINGS`` is asked first, never a label guessed.

    A company that reports on ``as_of`` (or a later day the rows name) is in neither list: its call is asked from the
    report day + 1 on (#1871 step 1), because Alpha Vantage has not published a call of the same day (7 Dec 2026:
    30 of a run's 75 answers had no turns).
    """
    last: dict[str, date] = {}
    for r in rows:
        cik = common.norm_cik(r.get("cik"))
        held_tickers = tickers.get(cik or "") or []
        day = r.get("report_date")
        ticker = norm_ticker(held_tickers[0]) if held_tickers else None
        if ticker and isinstance(day, date) and (ticker not in last or day > last[ticker]):
            last[ticker] = day
    pairs, ask = [], []
    for ticker, day in sorted(last.items()):
        f = fiscal_of(ticker)
        if as_of is not None and max(day, (f or {}).get("latest_report_date") or date.min) >= as_of:
            continue                    # Alpha Vantage's own report day counts too
        if f is None or not f.get("latest_label") or (f.get("latest_report_date") or date.min) < day:
            ask.append(ticker)
        else:
            pairs.append((ticker, f["latest_label"]))
    return pairs, ask


def by_next_report(pairs: list[tuple[str, str]], events: list[dict]) -> list[tuple[str, str]]:
    """``pairs`` ordered by each ticker's next report day, soonest first; a ticker with no coming report on the
    calendar goes after them, alphabetically (avo, 7 Dec 2026 00:30 Amsterdam: "earnings takvimi önümüzdekilere bakalım, en kısa
    zamandan en uzuna"). The day cap buys ~22 calls a day, so the order is which companies R8 can read first."""
    nxt: dict[str, date] = {}
    for e in events:
        t, day = norm_ticker(e.get("ticker") or ""), e.get("report_date")
        if t and isinstance(day, date) and (t not in nxt or day < nxt[t]):
            nxt[t] = day
    return sorted(pairs, key=lambda p: (p[0] not in nxt, nxt.get(p[0], date.max), p))


#: How far ahead the calendar is read for the order. Alpha Vantage's calendar covers three months.
CALENDAR_DAYS = 120


#: How far back a reported quarter may be and still be the one R8 reads. A company reports every quarter, so a
#: newest labelled quarter older than this means the label source is behind, not that the call is the current one.
HISTORY_DAYS = 400

#: avo, 7 Dec 2026 11:23 Amsterdam: "Butun hepsini toplamaya gerek yok, benim watchlistimdekiler ile test yapabiliriz.
#: 500 transcript yeterli ilk test icin"; 11:27 "sen benim dedigimi yap". Only the names on his watch lists are asked
#: (``watch_tickers``); each one's newest call, then the call before it until the lists hold this many calls.
PILOT_CALLS = 500


#: avo, 8 Dec 2026 00:11 Amsterdam (R8 test plan v2, section 15): the tone test reads the watch-list names' calls of
#: the quarters reported from this day on. Asked after each name's newest call and before the pilot's "call
#: before", whose test (H0) is closed. Not capped by ``PILOT_CALLS``: the day cap paces it. Widened from
#: 2023-10-01..2025-09-30 to every quarter reported since 2017 up to the run's day (avo, 12 Dec 2026 03:37
#: Amsterdam, "e gelsin hepsi", on the gap before 2023Q4 and the thin 2025Q3-2026Q2; #1874 asks 2017Q1 on).
PANEL_FROM = date(2017, 1, 1)
#: The names the pilot's findings came from: the tone test leaves them out (pre-registration, section 1), so their
#: panel quarters are not bought. Their newest call is still asked like any watch-list name's.
PANEL_SKIP = frozenset({"AAOI", "ABNB", "ADBE", "AVAV", "AVGO", "C", "HEI", "ORCL", "SNPS"})


def watch_tickers() -> set[str]:
    """avo's watch lists (his own lists, the stock and the option job lists), asked before the rest of the universe;
    empty when none can be read, and then the run asks every company's newest call as before, with no panel."""
    from ... import read
    out: set[str] = set()
    for get in (read.picked, lambda: read.watched("option")):
        try:
            out |= {norm_ticker(t) for t in get() if norm_ticker(t)}
        except Exception:                       # noqa: BLE001 - an unreadable list narrows nothing
            continue
    return out


def held_calls(tickers) -> int:
    """How many calls are on disk for ``tickers``."""
    return sum(len(list((common.raw_dir(NAME) / t).glob("*.json.gz"))) for t in tickers)


#: The kinds a later run that asks the same ``"<ticker> <quarter>"`` again closes (#1423 G-13): a refusal (the day
#: cap's ``Note``, a premium ``Information``) is asked again while the quarter is due.
RETRIED_KINDS = ("source",)


class EarningsTranscripts:
    name = NAME
    kind = KIND
    providers = (PROVIDER,)
    cap_providers = av_keys.COUNTERS     # skipped whole only when every key's day is spent (``base.cap_problem``)
    tables: tuple[str, ...] = ()
    feeds = ("earnings_transcript",)
    cadence = "daily"
    backfill_needs_from = False
    starts_by_hand = True
    honours_scope = True              # a request's ``names``: those tickers' missing quarters only (``_due``)

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _due(self, ctx: base.RunContext, as_of: date) -> tuple[list[tuple[str, str]], list[tuple[str, str]],
                                                                list[tuple[str, str]], list[tuple[str, str]],
                                                                list[tuple[str, str]]]:
        """``(newest, ask, rest_newest, rest_ask, older)``: ``[(ticker, label)]`` missing and ``[(cik, ticker)]`` whose
        EARNINGS answer is asked first, soonest report first; the watch lists' pair, then the rest of the universe's,
        then the older quarters of both, the watch lists' first."""
        from ... import read                  # the live serving copy, as ``common.universe`` reads it
        from . import av_earnings
        rows = read.earnings_report_history(start=as_of - timedelta(days=HISTORY_DAYS), end=as_of)
        everyone = common.tickers_by_cik(common.universe())
        by_cik = everyone
        watch = watch_tickers()
        if watch:
            by_cik = {c: kept for c, ts in by_cik.items() if (kept := [t for t in ts if norm_ticker(t) in watch])}
        pairs, ask = wanted(rows, by_cik, av_earnings.fiscal_of, as_of)
        if watch:
            # The call before the newest, for the first test's pairs, until the lists hold ``PILOT_CALLS`` calls.
            room = PILOT_CALLS - held_calls({t for ts in by_cik.values() for t in ts})
            missing = sum(1 for t, q in pairs if not held(t, q))
            prev = [(t, f["previous_label"]) for t, _ in pairs
                    if (f := av_earnings.fiscal_of(t)) and f.get("previous_label") and not held(t, f["previous_label"])]
            ctx.pending["_transcript_previous"] = prev[:max(room - missing, 0)]
            taken = set(pairs) | set(ctx.pending["_transcript_previous"])
            panel = {(t, q) for t, _ in pairs for q in av_earnings.labels_between(t, PANEL_FROM, as_of)
                     if norm_ticker(t) not in PANEL_SKIP and (t, q) not in taken and not held(t, q)}
            # Newest quarter first, so a run the day cap cuts short still holds whole recent quarters.
            ctx.pending["_transcript_panel"] = sorted(panel, key=lambda p: (p[1], p[0]), reverse=True)
        # avo, 16 Dec 2026 23:33 Amsterdam, "AV tum myuniverse i ceksin": beside the watch lists, every other company
        # of the universe too -- its newest call, then every quarter since ``PANEL_FROM``, newest quarter first.
        # By CIK, so a company with one share class on a list is not bought again under another. With no readable
        # watch list ``by_cik`` is already everyone: nothing is left over and the run asks as before.
        rest = {c: ts for c, ts in everyone.items() if c not in by_cik} if watch else {}
        rest_pairs, rest_ask = wanted(rows, rest, av_earnings.fiscal_of, as_of)
        rest_taken = set(rest_pairs)
        rest_panel = sorted({(t, q) for t, _ in rest_pairs for q in av_earnings.labels_between(t, PANEL_FROM, as_of)
                             if norm_ticker(t) not in PANEL_SKIP and (t, q) not in rest_taken and not held(t, q)},
                            key=lambda p: (p[1], p[0]), reverse=True)
        # A quarter reported before the company's first price bar goes last, not never: on the watch lists 49 of 521
        # such quarters did have a call (23 Dec 2026), against 9,789 of 10,754 after it.
        first = read.first_sessions({t for t, _ in rest_panel})
        listed = {(t, q) for t, day in first.items() if day > PANEL_FROM
                  for q in av_earnings.labels_between(t, day, as_of)}
        rest_panel.sort(key=lambda p: first.get(p[0], PANEL_FROM) > PANEL_FROM and p not in listed)
        if not pairs and not ask and not rest_pairs and not rest_ask:
            ctx.notes.append("no reported quarter yet (no fundamentals file, or no report dates)")
        if ctx.scope and ctx.scope.names:
            # A request that names tickers means those tickers (#265), which is what makes a one-name fill
            # possible on a provider whose day cap is this small. Tiers alone narrow nothing here: the universe
            # is already avo's own stock list, else Tier A (``common.universe``).
            asked = set(ctx.scope.names)
            pairs = [(t, q) for t, q in pairs if t in asked]
            ask = [t for t in ask if t in asked]
            rest_pairs = [(t, q) for t, q in rest_pairs if t in asked]
            rest_ask = [t for t in rest_ask if t in asked]
            rest_panel = [(t, q) for t, q in rest_panel if t in asked]
            for k in ("_transcript_panel", "_transcript_previous"):
                ctx.pending[k] = [(t, q) for t, q in ctx.pending.get(k) or [] if t in asked]
            if not pairs and not ask and not rest_pairs and not rest_ask:
                ctx.notes.append(f"no reported quarter for {ctx.scope.text()}")
        # ``wanted`` names each company by its first kept ticker; the same ticker maps back to the CIK.
        cik_of = {norm_ticker(ts[0]): cik for part in (by_cik, rest) for cik, ts in part.items() if ts}
        events = read.earnings_events(start=as_of, end=as_of + timedelta(days=CALENDAR_DAYS))
        ctx.pending["_transcript_events"] = events
        ctx.pending["_transcript_label_daily"] = {
            common.norm_cik(e.get("cik")) for e in [*rows, *events] if isinstance(e.get("report_date"), date)
            and -av_earnings.RECENT_DAYS <= (e["report_date"] - as_of).days <= LABEL_SOON_DAYS}
        newest = by_next_report([(t, q) for t, q in pairs if not held(t, q)], events)
        previous = by_next_report(ctx.pending.get("_transcript_previous") or [], events)
        rest_newest = by_next_report([(t, q) for t, q in rest_pairs if not held(t, q)], events)
        labels = by_next_report([(t, "") for t in ask if t in cik_of], events)
        rest_labels = by_next_report([(t, "") for t in rest_ask if t in cik_of], events)
        return (newest, [(cik_of[t], t) for t, _ in labels], rest_newest, [(cik_of[t], t) for t, _ in rest_labels],
                (ctx.pending.get("_transcript_panel") or []) + previous + rest_panel)

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        newest, ask, rest_newest, rest_ask, older = self._due(ctx, as_of)
        estimates = [] if ctx.scope and ctx.scope.names else av_estimates.waiting(as_of)
        if not (newest or ask or rest_newest or rest_ask or older or estimates):
            return []
        if not credentials.key_for(KEY):
            ctx.issue("missing_key", KEY, credentials.missing_message(KEY))
            ctx.notes.append("no ALPHAVANTAGE_API_KEY: nothing asked")
            return []
        pool = av_keys.pool(ctx)
        # Key 1 (home IP, no proxy) is the spine build's and the hourly calendar fetch's: it is spent here only when
        # it is the only key there is, not when the others rest or their proxies are down.
        extra = any((os.getenv(env) or "").strip() for _, env, proxy in av_keys.KEYS if proxy)
        keys = [k for k in pool if k.proxy] if extra else pool
        turn = [0]
        out: list[Path] = []
        missing = 0
        try:
            # A round of R1's earnings estimates first (avo, 26 Dec 2026: three a week); then each company's newest
            # call, the watch lists first; then the older quarters, the watch lists' first again.
            for part, p_due, p_ask in (("estimates", [], []), ("watch lists", newest, ask),
                                       ("rest of the universe", rest_newest, rest_ask), ("older quarters", older, [])):
                if part == "estimates":
                    left, capped = 0, av_estimates.pull(
                        ctx, estimates, lambda call: self._with_key(ctx, keys, turn, call), as_of)
                else:
                    left, capped = self._part(ctx, keys, turn, out, p_due, p_ask, as_of, part)
                missing += left
                if capped:
                    # Still due today: home-server's life-av-rotate opens the next 8 keys as these reach 25, and only
                    # a later pass can use them (17 Dec 2026: one pass a day used 16 of 137 keys, 400 calls).
                    ctx.next_check_due = as_of.isoformat()
                    break
        finally:
            av_keys.close(ctx)
        retried_issues.resolve(ctx, NAME, RETRIED_KINDS)
        ctx.notes.append(f"{len(out)} new transcript(s) of {missing} missing")
        return out

    def _part(self, ctx: base.RunContext, keys: list, turn: list, out: list[Path], due: list[tuple[str, str]],
              ask: list[tuple[str, str]], as_of: date, part: str) -> tuple[int, bool]:
        """Asks ``ask``'s EARNINGS labels, then ``due``'s calls, into ``out``. ``(transcripts missing, day cap hit)``."""
        from . import av_earnings
        # 1. Alpha Vantage's own label first: an EARNINGS answer for each company that has none newer than its
        #    last report. Its quarters go to ``alphavantage/earnings`` as that dataset's own run would write them.
        answers, asked = [], 0
        daily = ctx.pending.get("_transcript_label_daily") or set()
        named = bool(ctx.scope and ctx.scope.names)      # a name asked for by hand does not wait a week
        week_ago = as_of - timedelta(days=LABEL_DAYS)
        ask = [(cik, t) for cik, t in ask if not label_asked(t, as_of) and (
            named or cik in daily or (av_earnings._newest(t) or date.min) <= week_ago)]
        for cik, ticker in ask:
            done, raw = self._with_key(ctx, keys, turn,
                                       lambda k: av_earnings.DATASET.ask(ctx, cik, ticker, k, as_of))
            if not done:
                ctx.notes.append(f"day cap reached ({part}): {len(ask) - asked} EARNINGS answer(s) and "
                                 f"{len(due)} transcript(s) left for the next run")
                if answers:
                    av_earnings.DATASET.to_parquet_all(ctx, answers)
                return len(due), True
            asked += 1
            mark = label_asked_path(ticker, as_of)
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
            if raw is not None:
                answers.append(raw)
        if answers:
            av_earnings.DATASET.to_parquet_all(ctx, answers)
            fresh = [(t, f.get("latest_label")) for _, t in ask[:asked]
                     if ((f := av_earnings.fiscal_of(t) or {}).get("latest_report_date") or date.min) < as_of]
            # A newly labelled newest call goes before the panel; the order of what was already due is kept.
            due = by_next_report([(t, q) for t, q in fresh if q and not held(t, q)],
                                 ctx.pending.get("_transcript_events") or []) + due
        ctx.notes.append(f"{len(answers)} EARNINGS answer(s) of {len(ask)} asked for the label ({part})")
        # 2. The calls themselves, under Alpha Vantage's label.
        due = [p for p in due if not empty_lately(*p)]
        n = 0
        for ticker, quarter in (due if keys else []):
            done, raw = self._with_key(ctx, keys, turn, lambda k: self._read_one(ctx, ticker, quarter, k, as_of))
            if not done:
                # Every key's budget is spent. What is left is the next day's work and not a failure, so the
                # run ends cleanly and says how much is left.
                ctx.notes.append(f"day cap reached ({part}): {len(due) - n} transcript(s) left for the next run")
                return len(due), True
            n += 1
            if raw is not None:
                out.append(raw)
        return len(due), not keys

    def _with_key(self, ctx: base.RunContext, keys: list, turn: list, call) -> tuple[bool, Path | None]:
        """``(True, call's result)`` with the next key that has budget and a live proxy; ``(False, None)`` when every
        key is spent or out. ``keys`` shrinks as keys drop out; ``turn`` is the shared round-robin position."""
        while keys:
            k = keys[turn[0] % len(keys)]
            try:
                ctx.check_cap(k.counter)             # before the request, so no key's cap is ever overspent
            except base.CapReached:
                keys.remove(k)                       # this key's day is spent; the others go on
                continue
            try:
                result = call(k)
            except base.CapReached as exc:
                # Alpha Vantage's day is not our New York day (8 Dec 2026: keys spent at 01:15 Amsterdam were still
                # refused at 12:45 with our counter at 3). Its word is a mark of its own, which closes the key in the
                # rotation; the counter keeps the requests sent (22 Dec 2026, when it was filled: 3,250 for 922).
                if isinstance(exc, KeyRefused):
                    av_keys.mark(k.counter, "refused")
                    ctx.notes.append(f"{k.counter}: refused by Alpha Vantage, closed for 24 hours")
                keys.remove(k)
                continue
            except base.SourceError:
                if k.proxy is None:
                    raise
                # Its VPN container stopped answering: the key is out for this run, never sent another way.
                ctx.notes.append(f"{k.counter}: no answer through {k.proxy}, the key is not used again today")
                keys.remove(k)
                continue
            finally:
                # Counted first: a fresh mark beside a count of 0 would read as a key that still has to rest.
                ctx.flush_counts(k.counter)
                av_keys.mark(k.counter, "called")
            turn[0] += 1
            return True, result
        return False, None

    def _read_one(self, ctx: base.RunContext, ticker: str, quarter: str, key: av_keys.Key,
                  as_of: date) -> Path | None:
        url = f"{base_url()}/query"
        r = common.get(ctx, key.counter, url, keyed=True, spacing=av_pacer(ctx, key.counter),
                       http=av_keys.client(ctx, key),
                       params={"function": FUNCTION, "symbol": ticker, "quarter": quarter, "apikey": key.value})
        if r is None:                            # no ``missing`` status is passed, so this cannot happen today
            return None
        retried_issues.tried(ctx, f"{ticker} {quarter}")
        try:
            turns = parse(r.text)                 # refuse a provider refusal before it is kept as an empty call
        except base.CapReached:
            raise                                 # this key's day is over: ``_with_key`` drops it
        except base.SourceError as exc:
            retried_issues.issue(ctx, "source", f"{ticker} {quarter}", str(exc))
            if "Error Message" in str(exc):
                # Alpha Vantage has no call for this quarter (10 Dec 2026: FCX 2023Q4 and LHX 2024Q3 were asked every
                # 2 minutes). Left alone like an answer with no turns, for ``EMPTY_DAYS``; a ``Note`` or
                # ``Information`` refusal (a rate limit) is asked again on the next run as before.
                mark = empty_path(ticker, quarter)
                mark.parent.mkdir(parents=True, exist_ok=True)
                mark.touch()
            return None
        if not turns:
            # A real answer with no turns: the call is not published. No call is kept, only a mark of the day, so
            # the quarter is asked again after ``EMPTY_DAYS`` and not on every run.
            ctx.notes.append(f"{ticker} {quarter}: no turns in the answer")
            mark = empty_path(ticker, quarter)
            mark.parent.mkdir(parents=True, exist_ok=True)
            mark.touch()
            return None
        # What the call says it is, kept beside the file for the serve-time date check (#1872). Not compared here:
        # measured over 113 calls on 7 Dec 2026, retailers name a fiscal year by the year it starts (OLLI's Aug 2025
        # call is "second quarter of fiscal 2025", Alpha Vantage's 2026Q2) and an opening that compares with last
        # year names the other quarter, so a plain mismatch flagged 11 of 94 right calls.
        spoken = spoken_label(turns)
        raw = raw_path(ticker, quarter)
        base.write_raw_json(common.meta_path(raw), {"ticker": ticker, "quarter": quarter, "spoken": spoken,
                                                   "as_of": as_of.isoformat(), "fetched_at": time.time(),
                                                   "run_id": ctx.run_id, "url": url, "turns": len(turns)})
        return base.write_raw(raw, r.content)

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        # The provider serves one quarter per request, so a backfill is the same bounded pass as a run.
        self.to_parquet_all(ctx, self.fetch(ctx, end))

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        return self.to_parquet_all(ctx, [raw])

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        out = []
        for raw in raws:
            meta = base.read_raw_json(common.meta_path(raw))
            ticker, quarter = str(meta["ticker"]), str(meta["quarter"])
            stamps = {"ticker": ticker, "quarter": quarter,
                      "source_as_of": date.fromisoformat(meta["as_of"]),
                      "fetched_at": float(meta["fetched_at"]), "run_id": meta["run_id"]}
            rows = [{**t, **stamps} for t in parse(base.read_raw(raw).decode("utf-8", "replace"))]
            con = base.scratch_con()
            try:
                base.rows_table(con, "rows", SCHEMA, rows)
                out.append(base.write_parquet(con, "SELECT * FROM rows ORDER BY seq",
                                              common.parquet_dir(NAME) / f"ticker={ticker}" /
                                              f"quarter={quarter}" / "part-0.parquet"))
            finally:
                con.close()
        return out

    def dirty(self, ctx: base.RunContext):
        """Keyed by ticker and quarter, not by company: the staging is reloaded whole, as the calendar's is."""
        return dirty_set.ALL

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        common.stage_glob(con, STAGING, SCHEMA, common.parquet_dir(NAME), "ticker=*/quarter=*/part-0.parquet")
        return {}

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        names = con.execute(f"SELECT count(DISTINCT ticker) FROM {STAGING}").fetchone()[0]
        quarters = con.execute(f"SELECT count(DISTINCT quarter) FROM {STAGING}").fetchone()[0]
        calls = con.execute(f"SELECT count(*) FROM (SELECT DISTINCT ticker, quarter FROM {STAGING})").fetchone()[0]
        on = ctx.as_of or self.default_as_of()
        universe = len(common.tickers_by_cik(common.universe()))
        ctx.notes.append(f"{names} of {universe} companies have a transcript ({calls} calls, {quarters} quarters)")
        # A backfill that is still climbing is the expected state, so coverage is a note, never a failed check.
        return {"dataset": NAME, "result": "changed" if calls else "unchanged",
                "source_as_of": on.isoformat(), "rows": common.count(con, STAGING)}


DATASET = EarningsTranscripts()
