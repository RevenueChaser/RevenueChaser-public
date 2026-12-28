"""The FDA calendar without Unusual Whales (#1433 lane F; avo's option A of 23 Nov 2026: "SEC 8-K + Federal Register").

``public/fda_calendar`` asks two keyless sources in one run, stages their rows in ``fda_event``'s shape and **builds
the served table** (Market thread, 5 Dec 2026; avo 09:28 Amsterdam: "UW kodu sonrasinda silinsin"). Until then
``uw/fda_calendar`` built it; that dataset and its code are gone. **UW's own Parquet folder is still read**
(``parquet/uw/fda_calendar``, frozen: nothing writes it), so the snapshot days UW served stay in the table as they
were, keyed with ``source = 'uw'``. No model reads anything: the dates come from fixed patterns, and a text no
pattern reads is left out and counted.

- **PDUFA dates from the companies' own 8-Ks** (``source = 'sec'``). EDGAR full-text search
  (``efts.sec.gov/LATEST/search-index``) lists the 8-K documents of the last :data:`LOOKBACK_DAYS` that say "PDUFA"
  (32 for "PDUFA target action date" in the month to 23 Nov 2026, measured from homesrv); each document is fetched
  once and kept (``raw/public/fda_calendar/docs/``), and every PDUFA date gives a row: the ticker from the filer's
  EDGAR name, the date and its precision (a day, a month, a quarter, a half, mid- or late year), and the product
  beside it. **The date is the one the word PDUFA owns** ("PDUFA target action date of <date>", "a <date> PDUFA
  date"), never the next date in the text (#3004: launches, trial data and a new CEO's first day stood as PDUFA
  dates). A sentence that names no product stands behind the application named just before it; a day that still has none is
  shown as ``PDUFA <day>`` and counted, a period with none is counted and left out. When a company names a new
  date for the same product, its **newest** filing wins, and one day of one company is one row.
- **Advisory committee meetings from the Federal Register** (``source = 'federalregister'``). FDA's "Notice of
  Meeting" notices of the last :data:`ADCOMM_LOOKBACK_DAYS`, the meeting day read from the notice's ``dates`` field
  ("The meeting will be held on October 30, 2026, ..."). A notice names its committee, not a company, so the row's
  ``ticker`` is empty and its ``drug`` is the committee.

**Both in one run**, for the reason the economic calendar gives (``econ_calendar_sources.py``): the News board
retires what its newest fetch no longer lists. A run in which either source fails keeps nothing.

Raw: ``raw/public/fda_calendar/<YYYY-MM-DD>/<HHMMSS>.json.gz`` (the search answers, the notices, and the PDUFA
sentences of every document named). Parquet: ``parquet/public/fda_calendar/date=<YYYY-MM-DD>/part-0.parquet``.
"""
from __future__ import annotations

import html
import json
import re
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

import duckdb

from ...core import calendar
from . import base
from . import dirty as dirty_set
from . import partitions
from .fundamentals import common

NAME = "public/fda_calendar"
TABLE = "fda_event"
SCHEMA = [("snapshot_date", "DATE"), ("target_date", "DATE"), ("ticker", "TEXT"), ("drug", "TEXT"),
          ("target_text", "TEXT"), ("target_precision", "TEXT"), ("end_date", "DATE"), ("end_text", "TEXT"),
          # ``application_status``, not ``status``: ``rcdata.read`` stamps every row it hands back with a ``status``
          # of its own (the dataset's freshness), so a served column of that name never reaches a reader.
          ("catalyst", "TEXT"), ("application_status", "TEXT"), ("indication", "TEXT"), ("description", "TEXT"),
          ("notes", "TEXT"), ("outcome", "TEXT"), ("outcome_brief", "TEXT"), ("source_link", "TEXT"),
          ("has_options", "BOOLEAN"), ("marketcap", "DOUBLE"),
          ("source", "TEXT"), ("source_as_of", "DATE"), ("fetched_at", "DOUBLE"), ("run_id", "TEXT")]
# Market 6 (#1433): ``source`` is in the key, so two sources' rows of one catalyst stand side by side.
KEY = ("snapshot_date", "target_date", "ticker", "drug", "source")
#: The Parquet folders the table is built from (``parquet/<folder>/fda_calendar``) and the ``source`` values each
#: one holds. ``uw`` is the frozen folder of the removed UW dataset: read, never written.
FOLDERS = {"public": ("sec", "federalregister"), "uw": ("uw",)}
COMPARE = [c for c, _ in SCHEMA if c not in ("fetched_at", "run_id", "source_as_of")]
#: What a target date's text says (``target_precision``): a day, or the first day of the span a quarter, a half
#: year, "mid" (July) or "late" (October) names, so a reader can tell "15 Jan 2027" from "some time in Q1 2027".
DAY = "day"
MONTH = "month"
QUARTER = "quarter"
HALF = "half"
MID = "mid"
LATE = "late"
#: A year alone ("in 2028") is a company's hope and no date: it is read, so nothing after it is taken instead, and dropped.
YEAR = "year"
SOURCES = ("sec", "federalregister")
EFTS_BASE = "https://efts.sec.gov"
FEDREG_BASE = "https://www.federalregister.gov"
#: 8-Ks this far back are read: a PDUFA date is set about ten months after a filing is accepted, and companies
#: repeat it in every quarter's results release, so nine months reach every date still ahead.
LOOKBACK_DAYS = 270
#: How many sentences before a PDUFA date are read for the drug when its own names none.
CONTEXT = 2
#: Meeting notices this far back: FDA publishes one 15 to 60 days before the meeting.
ADCOMM_LOOKBACK_DAYS = 120
#: A catalyst whose day is this far behind the snapshot is no longer on the calendar.
KEEP_PAST_DAYS = 7
EFTS_PAGE = 100                          # EDGAR full-text search's own page size
MAX_PAGES = 30                           # 3,000 hits: far past the measured month; an answer past it is an issue
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
#: A month written whole or cut short ("December 4, 2026", "Dec. 4, 2026", "Sept. 4, 2026").
_MONTH = "(" + "|".join(f"{m[:3].capitalize()}(?:{m[3:]}|t)?" for m in _MONTHS) + ")"
_ORD = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
#: Each way a text gives a date, with its precision, most exact first: at one place the first that fits is the date.
_DATES = (
    (DAY, re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}}),?\s+(20\d\d)")),
    (QUARTER, re.compile(r"\b(first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter\s+(?:of\s+)?(20\d\d)", re.I)),
    (QUARTER, re.compile(r"\bQ([1-4])\s*(?:of\s+)?(20\d\d)", re.I)),
    (HALF, re.compile(r"\b(first|second|1st|2nd)\s+half\s+(?:of\s+)?(20\d\d)", re.I)),
    (HALF, re.compile(r"\b([12])H\s*(20\d\d)", re.I)),
    (MID, re.compile(r"\b(mid)-?\s?(20\d\d)", re.I)),
    (LATE, re.compile(r"\b(late|end\s+of)\s+(20\d\d)", re.I)),
    (MONTH, re.compile(rf"\b{_MONTH}\.?\s+(20\d\d)")),
    (YEAR, re.compile(r"\b()(20\d\d)\b(?!\+)")),
)
#: What may stand between PDUFA and the date it owns: the words of "PDUFA target action date is set for", or those and
#: what the date is for ("PDUFA date for our NDA for X is"). Anything else and the date belongs to something else.
_AFTER = re.compile(
    r"PDUFA(?:[\s:,(\[\u2013\u2014\u201c\u201d\")-]|with\s+Priority\s+Review:|\b(?:target(?:ed)?|goal|decision|action|dates?|"
    r"set|is|was|now|of|for|on|in|the|by|as|late|early|anticipated|expected|estimated|"
    r"no\s+later\s+than|on\s+or\s+(?:about|before))\b)*"
    r"(?:\bfor\s[^.;\u2022]{3,150}?\s(?:is|remains|as|of|set\s+for)\s+(?:the\s+)?)?", re.I)
#: "PDUFA date ... from <old date>": a moved target; the date behind the "to" that follows is the new one.
_MOVED = re.compile(r"PDUFA[^.;\u2022]{0,200}?\bfrom\s+", re.I)
#: The same without the old date's "from": "date of <old date> has been extended to", "extended the PDUFA date by three
#: months to". What stands before it is the PDUFA date itself, never another event that moved.
_BY = r"by\s+(?:an\s+additional\s+)?[\w()-]+(?:\s+\(\w+\))?[\s-]+(?:calendar\s+)?(?:months?|weeks?|days)\s*,?\s+"
_MOVE = r"(?:extended|moved|postponed|delayed|pushed|revised|changed|updated)"
_SHIFTED = rf"(?:(?:has|have|had|is|was|were|been|now|subsequently)\s+)*{_MOVE}\s+(?:{_BY})?to\s+"
#: The drug the date is for; one of these words or marks and another event has begun ("for X is on track and the launch was moved to").
_FOR = (r"(?:for\s(?:(?!\b(?:and|but|while|whose|which|that|with|as|is|are|was|has|have|remains?|launch|readout|runway|data)\b"
        r"|\s-\s)[^.;:,(\u2013\u2014\u2022]){3,80}?\s)?")
_OLD_TO_NEW = re.compile(rf"[\s,()]*{_FOR}{_SHIFTED}", re.I)
#: "extended the PDUFA date for X, the Company's kit for Y, by three months to" (LNTH, 8-K of May 2026): a longer drug text.
_TO_NEW = re.compile(rf"PDUFA[\s)]+(?:(?:target|goal|decision|action|dates?)\s+)*"
                     rf"(?:to\s+|{_FOR}{_SHIFTED}|(?:for\s(?:(?!\b{_MOVE}\b)[^.;\u2022]){{3,150}}?\s)?{_BY}to\s+)", re.I)
#: The same for a date that stands before the word: "a May 8, 2027, PDUFA date", "<date>, under the ... Act (PDUFA)".
_BEFORE = re.compile(r"[\s,(\u201c\"]*(?:(?:as|the|a|its|under|u\.s\.|fda|target|new|anticipated|assigned)\s+)*"
                     r"(?:Prescription\s+Drug\s+User\s+Fee\s+Act\s*)?[\s(\u201c\"]*", re.I)
#: A period before the word must be introduced ("in Q1 2027", "a December 2026"): a slide's timeline runs its cells
#: together ("LCA5 dosing initiation Oct 2026 PDUFA date for ...").
_INTRODUCED = re.compile(r"\b(?:a|an|the|in)\s+$", re.I)
_TICKER = re.compile(r"\(([A-Z][A-Z0-9.\-]{0,9})(?:,\s*[A-Z0-9.\-]+)*\)\s+\(CIK")
#: The drug an application is for: "accepted the NDA for X", "(BLA) resubmission for X", "sNDA for review of X".
_APPLICATION = re.compile(r"\b(?:s?NDA|s?BLA|Application)[)\"\u201d]*\s+(?:(?:re)?submission\s+|filing\s+)?(?:for|of)\s+"
                          r"(?:review\s+of\s+)?(?:(?:the|its|oral)\s+)?([A-Za-z][A-Za-z0-9\-]{3,})")
#: A product as press releases write it: a code (``INO-3107``, never an exhibit's ``EX-99`` or a target's ``IL-17``) or
#: a short form (``anito-cel``), a brand with its generic in brackets or with its mark, the word after "NDA for", a brand in
#: capitals beside "approval of" or "sNDA", and a word with an international non-proprietary name's ending.
_PRODUCT = (
    re.compile(r"\b(?!(?:EX|IL|COVID|CD|IGF|PD|GLP)-|FY\d)([A-Z]{2,6}(?:\d{3,6}|[-\u2011](?:[A-Z][A-Za-z])?\d{1,6})[A-Za-z0-9-]*|mRNA-\d{4}|"
               r"[a-z]{3,6}-(?:cel|z))\b"),
    re.compile(r"\b([A-Z][A-Za-z\-]{2,})\s*[\u00ae\u2122]?\s*\([a-z][a-z\-]{7,}\)"),
    re.compile(r"\b([A-Z][A-Za-z\-]{3,})\s*[\u00ae\u2122]"),
    _APPLICATION,
    re.compile(r"\b(?:approval|use)\s+(?:of|for)\s+([A-Z]{5,})\b"),
    re.compile(r"\b([A-Z]{5,})\s+(?:label\s+expansion\b|(?:[a-z]+\s+)?s?(?:NDA|BLA)\b)"),
    re.compile(r"\b([A-Za-z][a-z\-]{2,}(?:mab|nib|tide|gene|vec|cel|sen|stat|vir|cept|igine|mide|mycin|parin|lisib|ciclib|parib|zole|"
               r"pine|done|stim|kin|[dt]ase|[bp]ant|pitant|sertib|vat|sant|lant|penem|pam|aleret|diol|fetol))\b"),
)
#: A drug named only as the partner, the rival or the comparison of the one the date is for.
_PARTNER = re.compile(r"\b(?:combination\s+with|plus|versus|exclusivity\s+for)\s[^,.;]{0,40}$", re.I)
_NOT_A_PRODUCT = {"treatment", "patients", "approval", "review", "company", "application", "therapy", "priority",
                  # ordinary words the patterns read as a drug in the live snapshots of 3 and 26 Dec 2026
                  "disease", "release", "decrease", "increase", "kinase", "accepted", "action", "expected", "full",
                  "important", "launch", "oncology", "oral", "potential", "adult", "adults", "children", "this", "chosen",
                  "moderate", "severe", "skin"}
#: Where one point of a list ends and the next begins.
_BULLET = re.compile("[\u2022\u25cf\u25cb\u25e6\u25aa\u00a7\u00b7\uf000-\uf0ff~]| o (?=[A-Z])")
_STATUS = re.compile(r"\b(sNDA|sBLA|NDA|BLA)\b")


def _text(value) -> str | None:
    if value is None:
        return None
    s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(value)))).strip()
    return s or None


def day_dir(day: date) -> Path:
    return base.raw_root() / "public" / "fda_calendar" / day.isoformat()


def doc_path(adsh: str, file_name: str) -> Path:
    return base.raw_root() / "public" / "fda_calendar" / "docs" / adsh / f"{file_name}.gz"


def partition_path(day: date) -> Path:
    return base.parquet_root() / "public" / "fda_calendar" / f"date={day.isoformat()}" / "part-0.parquet"


# ── Reading a date ───────────────────────────────────────────────────────────────────────────────────────────

class Found(NamedTuple):
    """A date in a text: where it stands, its first day, its precision and the words that said it."""
    start: int
    end: int
    day: date
    precision: str
    words: str


def _day(precision: str, groups: tuple[str, ...]) -> date | None:
    first, year = groups[0].lower(), int(groups[-1])
    if precision in (DAY, MONTH):
        month = [n[:3] for n in _MONTHS].index(first[:3]) + 1
        try:
            return date(year, month, int(groups[1]) if precision == DAY else 1)
        except ValueError:                                   # "February 30, 2027"
            return None
    if precision in (QUARTER, HALF):
        n = _ORD.get(first) or int(first)
        return date(year, (3 if precision == QUARTER else 6) * (n - 1) + 1, 1)
    return date(year, {MID: 7, LATE: 10, YEAR: 1}[precision], 1)


def dates(text: str) -> list[Found]:
    """Every date ``text`` names, in its order; one inside another ("2027" in "Q3 2027") is not a date of its own."""
    out: list[Found] = []
    for precision, pattern in _DATES:
        for m in pattern.finditer(text):
            day = _day(precision, m.groups())
            if day is not None and not any(m.start() < f.end and f.start < m.end() for f in out):
                out.append(Found(m.start(), m.end(), day, precision, m.group(0)))
    return sorted(out)


def _owned(text: str, word: int, found: list[Found]) -> Found | None:
    """The date the "PDUFA" at ``word`` owns: the next one when only the words of a target date stand between, the new
    one of a moved target ("from <old> to <new>", "extended to <new>"), else the one just before the word."""
    after = [f for f in found if f.start > word]
    if after:
        gap = text[word:after[0].start]
        if _AFTER.fullmatch(gap):
            moved = len(after) > 1 and _OLD_TO_NEW.fullmatch(text[after[0].end:after[1].start])
            return after[1 if moved else 0]
        if _TO_NEW.fullmatch(gap):
            return after[0]
        if len(after) > 1 and _MOVED.fullmatch(gap) and re.fullmatch(r",?\s+to\s+", text[after[0].end:after[1].start]):
            return after[1]
    before = [f for f in found if f.end <= word]
    if before and _BEFORE.fullmatch(text[before[-1].end:word]) \
            and (before[-1].precision == DAY or _INTRODUCED.search(text[:before[-1].start])):
        return before[-1]
    return None


def _targets(text: str) -> list[tuple[int, Found]]:
    found = dates(text)
    owned = ((m.start(), _owned(text, m.start(), found)) for m in re.finditer("PDUFA", text))
    return [(word, f) for word, f in owned if f is not None and f.precision != YEAR]


def pdufa_dates(text: str) -> list[Found]:
    """The PDUFA dates ``text`` names. A date the word does not own is none, however near it stands."""
    return [f for _, f in _targets(text)]


def period_end(when: date, precision: str | None) -> date:
    """The last day of the span a target names: a month's, a quarter's, a half year's, mid-year's (to September) or
    the year's."""
    months = {MONTH: 1, QUARTER: 3, HALF: 6, MID: 3, LATE: 3}.get(precision)
    if not months:
        return when
    month = when.month + months
    return date(when.year + (month > 12), (month - 1) % 12 + 1, 1) - timedelta(days=1)


def _products(text: str) -> list[tuple[int, int, str]]:
    """The products ``text`` names, as ``(where the name ends, how sure its pattern is, name)``."""
    return [(m.end(), -i, m.group(1)) for i, pattern in enumerate(_PRODUCT) for m in pattern.finditer(text)
            if m.group(1).lower() not in _NOT_A_PRODUCT and not _PARTNER.search(text[:m.start(1)])]


def product(text: str) -> str | None:
    """The last product ``text`` names, or None when no pattern finds one."""
    return max(_products(text), default=(0, 0, None))[2]


def pdufa_targets(sentence: str) -> list[tuple[str | None, Found]]:
    """Each PDUFA date of a sentence with the product it is for: the one named right behind it ("PDUFA date of <date> for
    X"), else the nearest one before it, first in its own point of a list, never from before the previous PDUFA date."""
    out, start = [], 0
    for word, f in _targets(sentence):
        first, last = min(word, f.start), max(word + len("PDUFA"), f.end)
        behind = re.match(r"[\s,)]*(?:(?:target|goal|action|dates?|is|expected)\s+)*for\s.{0,120}", _BULLET.split(sentence[last:])[0])
        between = sentence[word:f.start] if word < f.start else ""
        ahead = sentence[start:first]
        name = min(_products(behind.group(0)), default=(0, 0, None))[2] if behind else None
        out.append((name or product(between) or product(_BULLET.split(ahead)[-1]) or product(ahead), f))
        start = last
    return out


def _application(sentences: list[str]) -> str:
    """The words up to the drug of the last application ("The FDA has accepted the NDA for X") ``sentences`` name, or ""."""
    for s in reversed(sentences):
        points = [(p, m) for p in _BULLET.split(s) for m in _APPLICATION.finditer(p)
                  if m.group(1).lower() not in _NOT_A_PRODUCT]
        if points:
            point, m = points[-1]
            return f"{point[:m.end()].strip()} \u2026 "
    return ""


def pdufa_sentences(document: str) -> list[str]:
    """The sentences of an 8-K document (HTML or text) that name a PDUFA date. One that names no drug ("The FDA has
    assigned a PDUFA date of ...") stands behind the application named in the :data:`CONTEXT` sentences before it."""
    text = _text(document) or ""
    parts = [s.strip() for s in re.split(r"(?<=[.;])(?<!U\.S\.)(?<!Inc\.)\s+(?=[A-Z(\u201c\"])", text)]
    # A forward-looking-statements paragraph repeats the date without saying anything new: left out.
    out = [(_application(parts[max(0, i - CONTEXT):i]) if any(n is None for n, _ in pdufa_targets(s)) else "") + s
           for i, s in enumerate(parts) if "PDUFA" in s and "forward-looking" not in s.lower() and pdufa_dates(s)]
    return out[:20]


def ticker_of(display_name: str) -> str | None:
    m = _TICKER.search(display_name or "")
    return m.group(1) if m else None


# ── The two sources' rows ────────────────────────────────────────────────────────────────────────────────────

def sec_rows(hits: list[dict], sentences: dict[str, list[str]], day: date) -> tuple[list[dict], int, list[str]]:
    """A row per PDUFA date of the hits' documents, the count of documents with no ticker, and the dates still ahead that
    no sentence gives a product (``TICKER day``). Of those a day keeps its row, as ``PDUFA <day>``; a period gets none:
    it is the vaguer telling of a day the company names elsewhere (#3004)."""
    rows: dict[tuple[str, str], tuple[str, dict[date, dict]]] = {}      # (ticker, product) -> newest filing day, its dates
    said: Counter = Counter()                                           # (ticker, day, product): how often it is named
    nameless: dict[tuple[str, date], dict] = {}
    no_ticker = 0
    for hit in sorted(hits, key=lambda h: (h.get("file_date") or "", h.get("doc") or "")):   # oldest first
        ticker = ticker_of((hit.get("display_names") or [""])[0])
        doc, filed = hit.get("doc") or "", str(hit.get("file_date") or "")
        if ticker is None:
            no_ticker += bool(sentences.get(doc))
            continue
        for sentence in sentences.get(doc, []):
            for name, f in pdufa_targets(sentence):
                if str(period_end(f.day, f.precision)) <= filed:         # a target of the past, told again
                    continue
                status = _STATUS.search(sentence)
                row = {
                    "target_date": f.day, "ticker": ticker, "drug": name or f"PDUFA {f.day.isoformat()}",
                    "target_text": f.words, "target_precision": f.precision, "catalyst": "PDUFA Date",
                    "application_status": status.group(1) if status else None, "description": sentence[:600],
                    "source_link": hit.get("url"), "source": "sec"}
                if name is None:
                    nameless[(ticker, f.day)] = row
                    continue
                said[(ticker, f.day, name.lower())] += 1
                newest, by_day = rows.get((ticker, name.lower()), ("", {}))
                if newest != filed:                                      # a newer filing replaces the product's dates
                    by_day = {}
                    rows[(ticker, name.lower())] = (filed, by_day)
                by_day[f.day] = row

    def ahead(r: dict) -> bool:                                         # "Q4 2026" is still ahead on 20 November
        return period_end(r["target_date"], r["target_precision"]) >= day - timedelta(days=KEEP_PAST_DAYS)

    out: dict[tuple, tuple] = {}
    for (ticker, name), (filed, by_day) in rows.items():
        for when, r in by_day.items():
            if not ahead(r):
                continue
            # shortcut: two drugs of one company with the same PDUFA day are one row, until a company has two such.
            key = (ticker, when) if r["target_precision"] == DAY else (ticker, when, name)
            out[key] = max(out.get(key, ((0, "", ""), {})), ((said[(ticker, when, name)], filed, name), r),
                           key=lambda x: x[0])
    # A day that was ever a named product's is that product's, also after a newer filing moved it.
    named = {(ticker, when) for ticker, when, _ in said}
    left = [r for key, r in sorted(nameless.items()) if key not in named and ahead(r)]
    return ([r for _, r in out.values()] + [r for r in left if r["target_precision"] == DAY], no_ticker,
            [f"{r['ticker']} {r['target_date'].isoformat()}" for r in left])


def fedreg_rows(results: list[dict], day: date) -> list[dict]:
    """A row per FDA advisory committee meeting notice whose meeting is not behind the snapshot."""
    out = {}
    for r in results:
        title = _text(r.get("title")) or ""
        if "advisory committee" not in title.lower() or "notice of meeting" not in title.lower() \
                or "tobacco" in title.lower():
            continue
        meeting = next((f for f in dates(_text(r.get("dates")) or "") if f.precision == DAY), None)
        if meeting is None or meeting.day < day - timedelta(days=KEEP_PAST_DAYS):
            continue
        when = meeting.day
        committee = title.split(";", 1)[0].strip()
        out[(when, committee)] = {
            "target_date": when, "ticker": "", "drug": committee, "target_text": meeting.words, "target_precision": DAY,
            "catalyst": "Advisory Committee Meeting", "description": (_text(r.get("abstract")) or "")[:600] or None,
            "source_link": r.get("html_url"), "source": "federalregister"}
    return list(out.values())


# ── The dataset ──────────────────────────────────────────────────────────────────────────────────────────────

def _json(r) -> object:
    try:
        return json.loads(r.content.decode("utf-8-sig"))
    except ValueError as e:
        raise base.SourceError(f"{r.url}: not JSON ({e})") from e


class PublicFdaCalendar:
    name = NAME
    kind = "market"
    providers = SOURCES
    tables = (TABLE,)
    parquet_reads = ("uw/fda_calendar",)          # the frozen UW folder: its days stay served
    cadence = "hourly"
    starts_by_hand = True                # a new dataset starts by hand (decision F4)
    backfill_needs_from = False

    def default_as_of(self) -> date:
        return calendar.today_ny()

    def _search(self, ctx: base.RunContext, as_of: date) -> list[dict]:
        params = {"q": '"PDUFA"', "forms": "8-K", "dateRange": "custom",
                  "startdt": (as_of - timedelta(days=LOOKBACK_DAYS)).isoformat(), "enddt": as_of.isoformat()}
        hits, total = [], None
        for page in range(MAX_PAGES):
            body = _json(common.get(ctx, "sec", f"{EFTS_BASE}/LATEST/search-index",
                                    params={**params, "from": page * EFTS_PAGE}, headers=common.sec_headers(),
                                    spacing=common.sec_spacing(ctx)))
            block = (body or {}).get("hits") or {}
            total = int((block.get("total") or {}).get("value") or 0)
            got = block.get("hits") or []
            for h in got:
                src, (adsh, _, file_name) = h.get("_source") or {}, str(h.get("_id") or "").partition(":")
                cik = (src.get("ciks") or [""])[0].lstrip("0")
                if not (adsh and file_name and cik):
                    continue
                hits.append({"adsh": adsh, "file": file_name, "doc": f"{adsh}:{file_name}",
                             "display_names": src.get("display_names") or [], "file_date": src.get("file_date"),
                             "url": f"{common.sec_www()}/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{file_name}"})
            if not got and page * EFTS_PAGE < total:     # a short list would retire the rest of the board's calendar
                raise base.SourceError(f"EDGAR full-text search: page {page + 1} is empty, {total} hits announced")
            if not got or (page + 1) * EFTS_PAGE >= total:
                return hits
        ctx.issue("truncated", as_of.isoformat(), f"EDGAR full-text search: {total} hits, read {len(hits)}")
        return hits

    def _sentences(self, ctx: base.RunContext, hits: list[dict]) -> dict[str, list[str]]:
        out = {}
        for h in hits:
            path = doc_path(h["adsh"], h["file"])
            if not path.exists():                 # a filed document never changes: fetched once, kept
                r = common.sec_get(ctx, h["url"], missing_object=True)     # paced: SEC answers a burst with 429
                if r is None:
                    continue
                base.write_raw(path, r.content)
            out[h["doc"]] = pdufa_sentences(base.read_raw(path).decode("utf-8", "replace"))
        return out

    def _notices(self, ctx: base.RunContext, as_of: date) -> list[dict]:
        params = [("per_page", "100"), ("order", "newest"),
                  ("conditions[agencies][]", "food-and-drug-administration"), ("conditions[type][]", "NOTICE"),
                  ("conditions[term]", '"Advisory Committee" "Notice of Meeting"'),
                  ("conditions[publication_date][gte]", (as_of - timedelta(days=ADCOMM_LOOKBACK_DAYS)).isoformat()),
                  *(("fields[]", f) for f in ("title", "dates", "abstract", "html_url", "publication_date",
                                              "document_number"))]
        body = _json(base.http_get(ctx, "federalregister", f"{FEDREG_BASE}/api/v1/documents.json", params=params))
        results = (body or {}).get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            raise base.SourceError("Federal Register: no results list")
        return results

    def fetch(self, ctx: base.RunContext, as_of: date) -> list[Path]:
        hits = self._search(ctx, as_of)
        sentences = self._sentences(ctx, hits)
        notices = self._notices(ctx, as_of)
        if not hits:
            ctx.issue("source_empty", as_of.isoformat(), "EDGAR full-text search named no 8-K with PDUFA")
            raise base.ProviderEmpty(f"{NAME}: no 8-K hits")
        now = time.time()
        raw = day_dir(as_of) / f"{datetime.fromtimestamp(now, timezone.utc):%H%M%S}.json.gz"
        return [base.write_raw_json(raw, {"snapshot_date": as_of.isoformat(), "fetched_at": now,
                                          "run_id": ctx.run_id, "hits": hits, "sentences": sentences,
                                          "notices": notices})]

    def to_parquet(self, ctx: base.RunContext, raw: Path) -> list[Path]:
        doc = base.read_raw_json(raw)
        day = date.fromisoformat(doc["snapshot_date"])
        sec, no_ticker, no_drug = sec_rows(doc["hits"], doc["sentences"], day)
        if no_ticker:
            ctx.issue("no_ticker", day.isoformat(), f"{no_ticker} 8-K documents with a PDUFA date and no ticker")
        if no_drug:
            ctx.issue("no_drug", day.isoformat(),
                      f"{len(no_drug)} PDUFA dates with no drug name (a day is shown without one, a period is not): "
                      f"{', '.join(no_drug)}")
        rows = []
        for r in sec + fedreg_rows(doc["notices"], day):
            rows.append({"snapshot_date": day, "end_date": None, "end_text": None, "indication": None,
                         "notes": None, "outcome": None, "outcome_brief": None, "has_options": None,
                         "marketcap": None, "application_status": None, **r, "source_as_of": day,
                         "fetched_at": doc["fetched_at"], "run_id": doc["run_id"]})
        if not rows:
            raise base.SourceError(f"{NAME} {day}: no catalyst ahead in {raw.name}")
        con = base.scratch_con()
        try:
            base.rows_table(con, "snap", SCHEMA, rows)
            return [base.write_parquet(con, "SELECT * FROM snap ORDER BY target_date, ticker, drug, source",
                                       partition_path(day))]
        finally:
            con.close()

    def to_parquet_all(self, ctx: base.RunContext, raws: list[Path]) -> list[Path]:
        return [p for raw in sorted(raws, key=lambda r: (r.parent.name, r.name)) for p in self.to_parquet(ctx, raw)]

    def backfill(self, ctx: base.RunContext, start: date | None, end: date) -> None:
        raise base.SourceError(f"{NAME} has no history: a day's row is what the sources said on that day")

    def dirty(self, ctx: base.RunContext):
        if getattr(ctx, "changed", None) is None:
            return dirty_set.ALL
        keys = {f"{folder}/{day}" for folder in FOLDERS
                for day in dirty_set.keys_of(ctx.changed, _source_dir(folder), "date")}
        return dirty_set.Dirty(keys=frozenset(keys)) if keys else dirty_set.CLEAN

    def build(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict[str, int]:
        parts = {f"{folder}/{p.parent.name.split('=', 1)[1]}": p
                 for folder in FOLDERS for p in _source_dir(folder).glob("date=*/part-0.parquet")}
        return partitions.load(ctx, con, NAME, TABLE, SCHEMA, KEY, parts, _where)

    def check(self, ctx: base.RunContext, con: duckdb.DuckDBPyConnection) -> dict:
        added, removed = partitions.compare(ctx, con, self.kind, NAME, TABLE, COMPARE, _where)
        rows = int(con.execute(f"SELECT count(*) FROM {TABLE}").fetchone()[0])
        as_of = ctx.as_of or self.default_as_of()
        return {"dataset": NAME, "result": "changed" if added or removed else "unchanged",
                "source_as_of": as_of.isoformat(), "rows": rows, "added": added, "removed": removed,
                "coverage": None}


def _source_dir(folder: str) -> Path:
    return base.parquet_root() / folder / "fda_calendar"


def _where(key: str) -> str:
    """The served rows of partition ``<folder>/<snapshot day>``: that folder's sources on that day."""
    folder, day = key.split("/")
    if folder not in FOLDERS:
        raise ValueError(f"not an fda_event folder: {folder!r}")
    sources = ", ".join(f"'{s}'" for s in FOLDERS[folder])
    return f"source IN ({sources}) AND snapshot_date = DATE '{date.fromisoformat(day).isoformat()}'"


DATASET = PublicFdaCalendar()
