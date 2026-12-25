"""The question ``earnings.call`` (#1915): an earnings call read into fixed fields, each with its source sentence.

This is the pure half: the message, the prompt, the parse and the check against the text. The SEC reading service
asks it (``rcdata/build/sec_reads/earnings_call.py``); the company and News pages, the R8 pilot's H6 (guide against
what happened) and, after a measured test, Earnings Radar read the answer. Like ``sec_debt_note`` it imports nothing
but the standard library, so a reader of :data:`PROMPT_VERSION` does not pay for the builder.

**Why.** avo, 7 Dec 2026 14:46 Amsterdam: "çağrı okuma işini aç". The Fable and Grok reviews of 7 Dec
(claude-coordinator ``board_earnings_radar/reviews/2026-12-07_0230_r8-transcripts_fable-r1.md`` §2 step 4 and §4,
``2026-12-07_0300_r8-transcripts_grok-round1-answer.md`` §4 and §7.4) found that word counts catch none of what moved
the calls they read: the guide and its direction, one-offs, segment misses, questions left unanswered and figures
only an analyst states. A model reads them into fixed fields; every item names where it came from.

**The message** numbers every source: the call's earnings release (the 8-K EX-99.1 of the same quarter, when it is
stored) paragraph by paragraph as ``[R1]``, ``[R2]`` ..., then every turn of the call as ``[T0]``, ``[T1]`` ... with
its role (operator, ir, management, analyst) and speaker. Release first: a headline guide is in the release, often
before the call.

**Nothing is taken on trust** (:func:`check`). An item is kept only when its ``quote`` is in the text of the source it
names (case and spacing aside), every number it carries is written in that quote, and its source has the role the
field needs (an analyst figure from an analyst turn, an unanswered question asked by an analyst and answered by
management). A failed item is dropped with its reason, never repaired; a field the text does not support stays
empty. When the call's prepared remarks were published separately (a Q&A-only call, CPB), a guide item must come
from the release.

**Not shown before the audit.** 30 calls, seeded, are checked against their text by a Claude session; more than 5 %
wrong numbers and no board shows the answers (issue #1915, "Rules").
"""
from __future__ import annotations

import json
import math
import re
import unicodedata

#: ``-2`` (avo, 7 Dec 2026 16:01 Amsterdam, "uygula", after the Fable + Grok idea round): the reported revenue and EPS
#: (the reader's calibration against Compustat), the non-GAAP reconciliation, dated promises and the status of the
#: previous call's promises, and a label on each unanswered question. ``-1`` was never run.
#: ``-3`` (the 30-call audit of 7 Dec 2026, claude-coordinator ``board_earnings_radar/logs/2026-12-07_1700_*``:
#: 1.6 % wrong numbers, all a range kept as one point; 4.4 % wrong labels): ranges kept whole (``spread``,
#: ``value_high``, ``words``), a direction only with its comparison, capital actions are actions, not balances, a
#: one-off is this quarter's, a KPI is a result, ``reported`` only from a release; IR turns may carry the guide.
#: ``-4`` (#1931, the TradingAgents review of 7 Dec 2026: its real runs estimated a prior-year figure and called a
#: beat a miss when the release was missing): a call with no paired release says so in the message
#: (:data:`NO_RELEASE_NOTE`) and the prompt, so reported numbers and a beat or miss never come from memory.
#: ``-5`` (#2889, the audits of 25 Dec 2026): a KPI names the ``period`` its figure covers. 14 of the 235 KPI rows read
#: held a full-year or year-to-date figure that nothing marked, so it stood as the quarter's.
PROMPT_VERSION = "earnings.call-5"
#: The version of the rules that keep or drop an item, here and in ``against_read``; an answer holds it in ``checked``
#: (#2790). Raise it with every such change: the prompt's version does not move with the check. No value: before 2.
#: 3: a KPI's period follows its quote, and a pushback names the analyst's doubt (#2889).
CHECK_VERSION = 3

#: The line a message carries when no release is paired (#1931). It is not a numbered source, so nothing cites it.
NO_RELEASE_NOTE = ("Note: no release is given for this quarter. Leave reported and reconciliation empty; never "
                   "write a reported figure, a prior-year figure or a beat or miss from memory.")

#: One call is one message: the fields cannot be merged across chunks, so a longer call is skipped, never split.
MAX_CHARS = 160_000
#: The release is cut at a paragraph boundary past this length (a release's tail is tables and safe harbor).
RELEASE_MAX_CHARS = 40_000
#: The most checked items one field keeps, in the order the model gave them; an item that fails its check takes no
#: place. 40 is a bound on a runaway answer, not a page's length (lists ran to 41 valid items, 24 Dec 2026).
MAX_ITEMS = 40
#: Why an item past its list's cap is left out: not a failed check, so ``checked`` does not count it.
OVER = "over MAX_ITEMS"
#: The lists whose quote may run over several release lines (:func:`in_source`). No page shows them: when a release
#: stacks a table's cells by column, a label can still meet another row's figure there (#2786).
OVER_LINES = ("reconciliation", "one_offs")
#: How many release lines around the named one such a quote may run over.
NEAR_LINES = 8

ROLES = ("operator", "ir", "management", "analyst", "unknown")
BASES = ("gaap", "adjusted", "unspecified")
DIRECTIONS = ("raise", "cut", "reaffirm", "withdraw", "mixed", "initiate", "none")
KPI_DIRECTIONS = ("beat", "miss", "above_plan", "below_plan", "up", "down", "flat", "stated")
#: The span a KPI's figure covers. ``unclear`` when the text does not settle it, so a page says so.
KPI_PERIODS = ("quarter", "year_to_date", "full_year", "unclear")
CHANGES = ("departure", "appointment", "interim", "transition")
CAPITAL_KINDS = ("dividend", "buyback", "debt", "m_and_a", "other")
REPORTED_METRICS = ("revenue", "eps")
UNANSWERED_LABELS = ("no_number", "range_only", "follow_up", "deflected")
PROMISE_STATUSES = ("kept", "slipped", "dropped", "not_mentioned")
#: The list fields, in the order the answer holds them.
LIST_FIELDS = ("guide", "not_in_guide", "one_offs", "segment_kpis", "unanswered", "analyst_figures",
               "management_change", "capital_actions", "reported", "reconciliation", "promises", "promise_status")

SYSTEM = (
    "You read one company's earnings call and its earnings release and return ONE JSON object of fixed fields.\n"
    "Read only the text you are given; never use what you know about the company. Every source is numbered: [R<n>] "
    "is a paragraph of the release, [T<n>] a turn of the call, with its role in brackets (operator, ir, management, "
    "analyst) and the speaker.\n"
    "Every item names its source (\"R3\" or \"T12\") and a quote: words copied EXACTLY from that one source, at most "
    "300 characters, containing every number of the item. Write numbers as the quote writes them (0.93, 560, 26.6); "
    "put the scale in unit (\"USD\", \"USD million\", \"USD billion\", \"%\", \"bp\"). Never compute, convert or "
    "estimate a number. Leave a field empty when the text does not state it.\n"
    "Ranges stay ranges: \"0.93 to 0.98\" is low 0.93, high 0.98; \"12.2 plus or minus 5%\" is low = high = 12.2 "
    "with spread 5 and spread_unit \"%\"; a range only in words around one number (\"mid- to high-6%\") has low and "
    "high null and the words in words. Never keep one end of a range as the whole.\n"
    "Fields:\n"
    "  guide: list of the company's forward guidance: {metric (revenue, EPS, operating margin, ...), period "
    "(\"Q3 FY2026\", \"FY2026\"), low, high (numbers; equal for a point guide; null when not stated), unit, basis "
    "(\"gaap\", \"adjusted\" or \"unspecified\"), currency (ISO code or \"\"), spread, spread_unit, words, source, "
    "quote}. Metric and period as the quote names them. Release first, then management and IR turns.\n"
    "  guide_direction: {value, source, quote}: the guide against the previous guide, value one of raise, cut, "
    "reaffirm, withdraw, mixed (one metric up, another down), initiate (a first guide), none (no guide). An explicit "
    "verb in the release wins (\"raises\", \"lowers\", \"reaffirms\", \"withdraws\"); \"none\" takes no quote.\n"
    "  not_in_guide: list of what management says the guide leaves out: {item, source, quote}.\n"
    "  one_offs: list of one-time items in THIS quarter's results (tariff refunds, accrual reversals, proxy costs, "
    "impairments); never a prior-year item named for comparison: {item, amount (number or null), unit, source, "
    "quote}.\n"
    "  segment_kpis: list of the quarter's segment or KPI RESULTS named (an expectation for a coming period is "
    "guide): {name, period, direction, value (number or null), value_high (the top of a range, else null), unit, source, "
    "quote}. direction is beat, miss, above_plan, below_plan, up, down or flat ONLY when the quote states what it is "
    "compared with (year over year, sequentially, versus plan or guide); otherwise stated. period is the span the "
    "figure covers: quarter, year_to_date, full_year or unclear. Read it from the quote, from the sentences before "
    "it or from the heading of its table, never from the call being about a quarter: a fourth-quarter release often "
    "gives the full year beside the quarter. A count or balance on the quarter's last day is quarter. When the text "
    "gives the same result for both, take the quarter's; when nothing settles the span, it is unclear. name says "
    "what the figure is: for a change it is \"revenue growth\", never \"revenue\".\n"
    "  unanswered: list of analyst questions that ask for a number or a date and get none: {topic, label (no_number: "
    "the answer has no number; range_only: only a wide range; follow_up: \"we'll follow up\"; deflected: answers "
    "another question), question_source (an analyst turn), question_quote, answer_source (the management turn that "
    "answered), answer_quote}.\n"
    "  analyst_figures: list of figures only an analyst states that management does not rebut: {figure, value "
    "(number or null), value_high (the top of a range, else null), unit, source (an analyst turn), quote}.\n"
    "  management_change: list of CEO, CFO or other officer changes: {role, change (departure, appointment, "
    "interim, transition), person, effective (date or text as stated, or \"\"), source, quote}.\n"
    "  capital_actions: list of ACTIONS taken, declared, authorized or announced: a dividend declared or changed, a "
    "buyback authorized or executed, debt issued, repaid or refinanced, a credit facility entered or amended, a deal "
    "signed: {kind (dividend, buyback, debt, m_and_a, other), item, amount (number or null), unit, source, quote}. "
    "Never a balance, a cash level, available capacity or an interest saving; a dividend's period as stated "
    "(quarterly is not annual).\n"
    "  reported: list of the quarter's REPORTED results from the release ONLY (empty when no release is given): "
    "revenue and EPS: {metric (revenue or eps), "
    "basis (gaap, adjusted or unspecified), period, value, unit, currency, source (a release paragraph), quote}.\n"
    "  reconciliation: list of the lines of the release's non-GAAP reconciliation: {label (the line's own words), "
    "amount, unit, per_share (true for a per-share line), source (a release paragraph), quote}.\n"
    "  promises: list of non-numeric commitments with a date or period (\"plant online by year-end\", \"deal closes "
    "in H2\"): {promise, due (as stated), source, quote}.\n"
    "  promise_status: for each PREVIOUS PROMISE [P<n>] listed, if any: {ref (\"P1\"), status (kept, slipped, "
    "dropped, not_mentioned), source, quote}; not_mentioned takes no source or quote.\n"
    "  call_format: {prepared_separately (true when the call says its prepared remarks were published separately and "
    "only Q&A follows), moderated (true when a moderator reads the questions), source, quote (for a true value)}.\n"
    "When no release is given, reported and reconciliation stay empty, and no reported, prior-year or consensus "
    "figure and no beat or miss comes from memory: only what a call turn says, quoted.\n"
    "Return JSON only."
)

_SOURCE = re.compile(r"^[RT]\d{1,4}$")
_LINE = re.compile(r"^\[([RTPF]\d{1,4})\] (?:\(([a-z]+)\) )?(.*)$")
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?|\.\d+")
_SPACE = re.compile(r"\s+")
#: What makes a release line words or a figure (:func:`_one_row`).
_WORDS = re.compile(r"[^\W\d_]")          # one letter is enough: "R & D", "Q2"
_DIGIT = re.compile(r"\d")
#: A line tag of the message copied into a quote ("Gross profit [R385] $ 76,155").
_TAG = re.compile(r"\s*\[[RTPF]\d{1,4}\]\s*")
#: The characters around a cut that falls inside a number (:func:`_splits_number`).
_INSIDE = re.compile(r"\d[.,]?\d")
#: The longest quote an answer keeps, in characters.
MAX_QUOTE = 300
#: A range written in the quote: two numbers joined by to / - / and / or, "plus or minus", or a worded band. A page
#: that has one point of such a quote shows the quote, not the point (the audit's six wrong numbers, :func:`a_range`).
_RANGE = re.compile(r"\d[\d.,]*\s*(?:%|percent|million|billion|bp)?\s*(?:to|-|\u2013|and|or)\s*\$?\d"
                    r"|\$\d[\d.,]*\s*,\s*\$\d|plus or minus|\u00b1|\b(?:low|mid|high)-(?:\s*to\s*(?:low|mid|high)-)?\s*\d", re.IGNORECASE)
#: The one shape of :data:`_RANGE` that is never a range: a change and the level it led to, "77% to $18 billion".
_PCT_TO_LEVEL = re.compile(r"\d[\d.,]*\s*(?:%|percent)\s*to\s*\$\d", re.IGNORECASE)
#: What a KPI direction is compared with. Without one in the quote, a page hides the direction (``compared``); a
#: beat or miss against an expectation (``_EXPECTED``) is compared too.
_COMPARED = re.compile(r"year[- ]over[- ]year|\by/?o/?y\b|sequential|versus|\bvs\.?|compared|prior[- ]year|last year|"
                       r"from \$?\d|\bplan\b|guid|expectation|outlook|consensus|a year ago|quarter ago", re.IGNORECASE)
#: The KPI directions that say "against what was expected" rather than "against a prior period".
_AGAINST_EXPECTED = ("beat", "miss", "above_plan", "below_plan")
#: What a beat or a miss is measured against: an expectation, a plan, a guide or a consensus.
_EXPECTED = re.compile(r"\bplan\b|guid|expectations?\b|expected|consensus|estimates?\b|(?-i:\btargets?\b)|forecast|outlook|"
                       r"\bstreet\b", re.IGNORECASE)
#: Words that name a span longer than the quarter, and words that name the quarter (:func:`quote_period`). A year named
#: for a date or for another year ("fiscal year-end", "last fiscal year") names no span.
_YEAR_SPAN = re.compile(r"(?<!last )(?<!prior )(?<!previous )(?<!next )(?<!end of )(?<!end of the )"
                        r"\b(?:(?:full|fiscal|entire|whole)[- ]year\b(?![- ]end)|for the year\b|(?:twelve|12) months\b)")
_YTD_SPAN = re.compile(r"(?<!last )(?<!prior )\b(?:year[- ]to[- ]date|ytd|first half|first (?:six|nine|6|9) months|"
                       r"(?:six|nine|6|9) months ended)\b")
_QUARTER_SPAN = re.compile(r"\bquarter|\bq[1-4]\b|\b(?:three|3) months\b|\bsequential")
#: What follows names the other side of a comparison; and a plan, whose year is not the figure's.
_OTHER_SIDE = re.compile(r"\b(?:compared|versus|vs|than|over|from)\b")
_PLAN = re.compile(r"guid|outlook|forecast|expect|\bplan|target")
_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                       "−": "-", "\u2010": "-", "\u2011": "-", " ": " "})


def system_prompt() -> str:
    return f"{SYSTEM}\n\nPrompt version: {PROMPT_VERSION}."


def role_of(title, speaker) -> str:
    """A turn's role from the provider's title (``Analyst``, ``CEO``, ``Operator``, ``Vice President of Investor
    Relations``); a turn with no title is ``unknown``, never guessed management."""
    t = f" {str(title or '').strip().lower()} "
    s = str(speaker or "").strip().lower()
    if "analyst" in t:
        return "analyst"
    if "operator" in t or s == "operator" or "moderator" in t:
        return "operator"
    if "investor relations" in t or " ir " in t:
        return "ir"
    return "management" if t.strip() else "unknown"


def _one_line(text) -> str:
    return _SPACE.sub(" ", str(text or "")).strip()


def release_paragraphs(text: str) -> list[str]:
    """The release cut into paragraphs (blank lines, else lines), each on one line, cut past
    :data:`RELEASE_MAX_CHARS` at a paragraph boundary."""
    raw = str(text or "")
    parts = re.split(r"\n\s*\n", raw) if "\n\n" in raw.replace("\r", "") else raw.splitlines()
    out, size = [], 0
    for p in parts:
        line = _one_line(p)
        if not line:
            continue
        if out and size + len(line) > RELEASE_MAX_CHARS:
            break
        out.append(line)
        size += len(line)
    return out


def build_user(ticker: str, quarter: str, turns: list[dict], release: dict | None = None,
               previous: list[dict] | None = None, officer_filings: list[dict] | None = None) -> str:
    """The one message: a header, the release's numbered paragraphs (when one is paired), the call's numbered turns.

    ``turns`` are ``earnings_transcript`` rows in the order spoken (``speaker``, ``title``, ``content``); ``release``
    is ``{accession, filing_date, text}`` of the same quarter's EX-99.1, or None. ``previous`` are the promises the
    company's previous read kept (``{promise, due, quote}``), listed as ``[P1]`` ... for the model to mark;
    ``officer_filings`` are its 8-K item 5.02 filings near the call (``{filing_date, accession}``), listed as
    ``[F1]`` ...: an officer change is filed there first, the call only confirms it."""
    head = [f"Ticker: {ticker}", f"Call: {quarter} (fiscal quarter as the provider labels it)"]
    if release:
        head.append(f"Release: {release.get('accession') or ''} filed {release.get('filing_date') or ''}")
    else:
        head += ["Release: none stored for this quarter", NO_RELEASE_NOTE]
    parts = head + [""]
    if release:
        parts.append("=== RELEASE ===")
        parts += [f"[R{i + 1}] {p}" for i, p in enumerate(release_paragraphs(release.get("text") or ""))]
        parts.append("")
    if officer_filings:
        parts.append("=== 8-K ITEM 5.02 (officer change) FILINGS ===")
        parts += [f"[F{i + 1}] filed {f.get('filing_date') or ''} accession {f.get('accession') or ''}"
                  for i, f in enumerate(officer_filings)]
        parts.append("")
    if previous:
        parts.append("=== PREVIOUS PROMISES (from the previous call) ===")
        parts += [f"[P{i + 1}] {_one_line(p.get('promise'))} (due: {_one_line(p.get('due'))}) "
                  f"\"{_one_line(p.get('quote'))}\"" for i, p in enumerate(previous)]
        parts.append("")
    parts.append("=== CALL ===")
    for i, t in enumerate(turns):
        content = _one_line(t.get("content"))
        if not content:
            continue
        speaker = _one_line(t.get("speaker")) or "unknown"
        parts.append(f"[T{i}] ({role_of(t.get('title'), t.get('speaker'))}) {speaker}: {content}")
    return "\n".join(parts) + "\n"


def sources(message: str) -> dict[str, tuple[str, str]]:
    """``{source id: (role, text)}`` of a message :func:`build_user` wrote; a release paragraph's role is
    ``release``."""
    out: dict[str, tuple[str, str]] = {}
    for line in str(message or "").splitlines():
        m = _LINE.match(line)
        if m:
            sid, role, text = m.group(1), m.group(2), m.group(3)
            kind = {"R": "release", "P": "promise", "F": "filing"}.get(sid[0])
            # A text of the source's own that looks like our tag goes too, as it does from a quote (#2790).
            out[sid] = (kind or role or "unknown", _TAG.sub(" ", text))
    return out


# ── the parse: the reply's shape ─────────────────────────────────────────────────────────────────────────────────

def _num(v):
    """A finite number, None for null; ``False`` for anything else."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    return float(v)


def _text(v, n: int = 300) -> str:
    return _one_line(v)[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def quote_text(v) -> str:
    """A reply's quote without the message's own line tags: they are ours, not the source's words (#2780). A quote
    too long to keep never ends inside a number."""
    quote = _text(_TAG.sub(" ", v) if isinstance(v, str) else v, MAX_QUOTE + 2)
    cut = quote[:MAX_QUOTE]
    return cut.rstrip("0123456789.,") if _splits_number(quote, MAX_QUOTE) else cut


def _source(v) -> str:
    s = str(v or "").strip().upper().strip("[]")
    return s if _SOURCE.match(s) else ""


def _choice(v, allowed) -> str:
    s = str(v or "").strip().lower().replace("&", "_and_").replace("-", "_").replace(" ", "_")
    return s if s in allowed else ""


def _shape(field: str, item) -> tuple[dict | None, str]:
    """One item of a list field in its stored shape, or ``(None, why)``."""
    if not isinstance(item, dict):
        return None, "not an object"
    out = {"source": _source(item.get("source")), "quote": quote_text(item.get("quote"))}
    nums: dict = {}
    if field == "guide":
        out.update(metric=_text(item.get("metric"), 80), period=_text(item.get("period"), 40),
                   unit=_text(item.get("unit"), 40), basis=_choice(item.get("basis"), BASES) or "unspecified",
                   currency=_text(item.get("currency"), 3).upper())
        out.update(spread_unit=_text(item.get("spread_unit"), 20), words=_text(item.get("words"), 80))
        nums = {"low": _num(item.get("low")), "high": _num(item.get("high")), "spread": _num(item.get("spread"))}
        if not out["metric"] or not out["period"]:
            return None, "no metric or period"
        if nums["low"] is None and nums["high"] is None and not out["words"]:
            return None, "no number"
    elif field == "not_in_guide":
        out["item"] = _text(item.get("item"), 200)
    elif field == "one_offs":
        out.update(item=_text(item.get("item"), 200), unit=_text(item.get("unit"), 40))
        nums = {"amount": _num(item.get("amount"))}
    elif field == "segment_kpis":
        out.update(name=_text(item.get("name"), 120), period=_choice(item.get("period"), KPI_PERIODS) or "unclear",
                   direction=_choice(item.get("direction"), KPI_DIRECTIONS), unit=_text(item.get("unit"), 40))
        nums = {"value": _num(item.get("value")), "value_high": _num(item.get("value_high"))}
        if not out["direction"]:
            return None, "unknown direction"
    elif field == "unanswered":
        out = {"topic": _text(item.get("topic"), 200),
               "label": _choice(item.get("label"), UNANSWERED_LABELS) or "no_number",
               "question_source": _source(item.get("question_source")),
               "question_quote": quote_text(item.get("question_quote")),
               "answer_source": _source(item.get("answer_source")),
               "answer_quote": quote_text(item.get("answer_quote"))}
        if not all(out[k] for k in ("question_source", "question_quote", "answer_source", "answer_quote")):
            return None, "no question or answer source"
        return out, ""
    elif field == "analyst_figures":
        out.update(figure=_text(item.get("figure"), 200), unit=_text(item.get("unit"), 40))
        nums = {"value": _num(item.get("value")), "value_high": _num(item.get("value_high"))}
    elif field == "management_change":
        out.update(role=_text(item.get("role"), 40), change=_choice(item.get("change"), CHANGES),
                   person=_text(item.get("person"), 80), effective=_text(item.get("effective"), 40))
        if not out["change"]:
            return None, "unknown change"
    elif field == "capital_actions":
        out.update(kind=_choice(item.get("kind"), CAPITAL_KINDS) or "other", item=_text(item.get("item"), 200),
                   unit=_text(item.get("unit"), 40))
        nums = {"amount": _num(item.get("amount"))}
    elif field == "reported":
        out.update(metric=_choice(item.get("metric"), REPORTED_METRICS), basis=_choice(item.get("basis"), BASES)
                   or "unspecified", period=_text(item.get("period"), 40), unit=_text(item.get("unit"), 40),
                   currency=_text(item.get("currency"), 3).upper())
        nums = {"value": _num(item.get("value"))}
        if not out["metric"] or nums["value"] is None:
            return None, "no metric or value"
    elif field == "reconciliation":
        out.update(label=_text(item.get("label"), 120), unit=_text(item.get("unit"), 40),
                   per_share=item.get("per_share") is True)
        nums = {"amount": _num(item.get("amount"))}
        if not out["label"] or nums["amount"] is None:
            return None, "no label or amount"
    elif field == "promises":
        out.update(promise=_text(item.get("promise"), 200), due=_text(item.get("due"), 60))
        if not out["promise"] or not out["due"]:
            return None, "no promise or date"
    elif field == "promise_status":
        ref = str(item.get("ref") or "").strip().upper().strip("[]")
        out.update(ref=ref if re.match(r"^P\d{1,3}$", ref) else "",
                   status=_choice(item.get("status"), PROMISE_STATUSES))
        if not out["ref"] or not out["status"]:
            return None, "no ref or status"
        if out["status"] == "not_mentioned":
            return {**out, "source": "", "quote": ""}, ""
    if any(v is False for v in nums.values()):
        return None, "a number is not a number"
    out.update(nums)
    if not out["source"] or not out["quote"]:
        return None, "no source or quote"
    return out, ""


def parse(raw) -> dict | None:
    """The reply in its stored shape, or None when it cannot be used (never raises).

    Only the shape is checked here: a JSON object, each list item with its fields, known choices, numbers that are
    numbers. A malformed item is dropped with its reason; a malformed whole is None. Whether the quotes are in the
    text is :func:`check`'s, which has the message.
    """
    if isinstance(raw, str):
        from .sec_locator import strip_fence  # here: the module loads only the standard library
        raw = strip_fence(raw)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not any(k in data for k in (*LIST_FIELDS, "guide_direction")):
        return None
    out: dict = {"prompt_version": PROMPT_VERSION, "dropped": []}
    for field in LIST_FIELDS:
        items = data.get(field) or []
        if not isinstance(items, list):
            return None
        kept = []
        for i, item in enumerate(items):
            shaped, why = _shape(field, item)
            if shaped is None:
                out["dropped"].append({"field": field, "index": i, "why": why})
            else:
                kept.append(shaped)
        out[field] = kept
    d = data.get("guide_direction") if isinstance(data.get("guide_direction"), dict) else {}
    out["guide_direction"] = {"value": _choice(d.get("value"), DIRECTIONS), "source": _source(d.get("source")),
                              "quote": quote_text(d.get("quote"))}
    f = data.get("call_format") if isinstance(data.get("call_format"), dict) else {}
    out["call_format"] = {"prepared_separately": f.get("prepared_separately") is True,
                          "moderated": f.get("moderated") is True, "source": _source(f.get("source")),
                          "quote": quote_text(f.get("quote"))}
    return out


# ── the check: every item against the text it names ─────────────────────────────────────────────────────────────

def _fold(s: str) -> str:
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", str(s or "")).translate(_FOLD)).strip().lower()


def _splits_number(text: str, at: int) -> bool:
    """Whether position ``at`` of ``text`` lies inside a number: "76|,155", "76,|155", "7|6"."""
    return any(left <= at <= len(text) - right and _INSIDE.fullmatch(text[at - left:at + right])
               for left, right in ((1, 1), (1, 2), (2, 1)))


def _find(part: str, hay: str, at: int = 0) -> int:
    """Where ``part`` stands in ``hay`` from ``at`` on without cutting a number at either end, or -1."""
    while (at := hay.find(part, at)) >= 0:
        if not _splits_number(hay, at) and not _splits_number(hay, at + len(part)):
            return at
        at += 1
    return -1


def quoted(quote: str, text: str, whole_numbers: bool = False) -> bool:
    """Whether ``quote`` is in ``text``, case, spacing, curly quotes and dash kinds aside; an ellipsis splits a
    quote into parts that must each be there, in order. ``whole_numbers``: a quote that cuts a number is not
    ("$ 76" of "$ 76,155", #2790); not for a text whose spaces were taken out (``sec_debt_note``)."""
    hay = _fold(text)
    at = 0
    for part in re.split(r"\s*(?:\.\.\.|…)\s*", _fold(quote)):
        if not part:
            continue
        found = _find(part, hay, at) if whole_numbers else hay.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return bool(_fold(quote).strip(". …"))


def _one_row(lines: list[str]) -> bool:
    """Whether folded release ``lines`` read as one table row: its words, then its figures. Words after a line with
    a digit start the next row ("$ 1.2 billion", "revenue": the figure is the row's above); a label with a digit in
    it is refused with them, since a lost row is better than a wrong figure."""
    figure = False
    for line in lines:
        words = bool(_WORDS.search(line))
        if words and figure:
            return False
        figure = figure or not words or bool(_DIGIT.search(line))
    return True


def in_source(quote: str, sid: str, src: dict[str, tuple[str, str]]) -> bool:
    """Whether ``quote`` is in the source ``sid``, or runs over the release lines next to it.

    A release's table cell can be a line of its own, so a row's label and its figure stand in two numbered lines and
    no single one holds the quote (#2780: AAOI lost every reconciliation row). Only an unbroken run of lines counts
    there, inside one table row, each line touched by the quote and ``sid`` one of them: an ellipsis, or a label after
    a figure, could pair one row's label with another row's figure."""
    if quoted(quote, src[sid][1], whole_numbers=True):
        return True
    want = _fold(quote)
    if src[sid][0] != "release" or not re.search(r"\w", want):
        return False
    n = int(sid[1:])
    above, below = ([_fold(src[k][1]) for i in span if (k := f"R{i}") in src]
                    for span in (range(n - NEAR_LINES, n), range(n, n + NEAR_LINES + 1)))
    runs = (above[a:] + below[:b] for a in range(len(above) + 1) for b in range(1, len(below) + 1))
    return any(_find(want, " ".join(run)) >= 0 and want not in " ".join(run[1:]) and want not in " ".join(run[:-1])
               and _one_row(run) for run in runs)


def numbers_in(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in _NUMBER.findall(str(text or ""))]


def numbers_written(values, quote: str) -> bool:
    """Every number of ``values`` (None skipped) is written in ``quote``; a sign is the words' business
    ("down 12%"), so the absolute value is what must be there."""
    have = numbers_in(quote)
    return all(any(abs(abs(v) - h) <= 1e-9 * max(1.0, h) for h in have) for v in values if v is not None)


#: The roles a field's source may have.
#: IR may carry the guide: on many calls the IR officer reads it (the first pass dropped 25 items as "source is ir").
_ROLES = {"guide": ("release", "management", "ir"), "guide_direction": ("release", "management", "ir"),
          "not_in_guide": ("release", "management", "ir"), "one_offs": ("release", "management", "ir"),
          "segment_kpis": ("release", "management", "ir"), "analyst_figures": ("analyst",),
          "management_change": ("release", "management", "operator", "ir"),
          "capital_actions": ("release", "management", "ir"), "call_format": ("operator", "ir", "management", "release"),
          "reported": ("release",), "reconciliation": ("release",), "promises": ("release", "management"),
          "promise_status": ("release", "management")}
_NUMS = {"guide": ("low", "high", "spread"), "one_offs": ("amount",), "segment_kpis": ("value", "value_high"),
         "analyst_figures": ("value", "value_high"), "capital_actions": ("amount",), "reported": ("value",),
         "reconciliation": ("amount",)}


def _why_not(field: str, item: dict, src: dict[str, tuple[str, str]], prepared_separately: bool) -> str:
    """Why ``item`` is not supported by the text, or "" when it is."""
    if field == "unanswered":
        q, a = src.get(item["question_source"]), src.get(item["answer_source"])
        if q is None or a is None:
            return "unknown source"
        if q[0] != "analyst" or a[0] != "management":
            return "question not from an analyst or answer not from management"
        if not quoted(item["question_quote"], q[1], True) or not quoted(item["answer_quote"], a[1], True):
            return "quote not in its source"
        return ""
    if field == "promise_status":
        if src.get(item["ref"], ("",))[0] != "promise":
            return "unknown promise"
        if item["status"] == "not_mentioned":
            return ""
    s = src.get(item["source"])
    if s is None:
        return "unknown source"
    if s[0] not in _ROLES[field]:
        return f"source is {s[0]}"
    if field == "guide" and prepared_separately and s[0] != "release":
        return "prepared remarks not in the call: guide from the release only"
    if not (in_source(item["quote"], item["source"], src) if field in OVER_LINES
            else quoted(item["quote"], s[1], whole_numbers=True)):
        return "quote not in its source"
    if field == "guide" and item.get("words") and not quoted(item["words"], item["quote"]):
        return "words not in the quote"
    if not numbers_written([item.get(k) for k in _NUMS.get(field, ())], item["quote"]):
        return "a number is not in the quote"
    return ""


def a_range(quote: str) -> bool:
    """Whether ``quote`` gives a range (:data:`_RANGE`), a percent change to a dollar level aside (#2266 LA4-F3).
    Read when an item is shown, not stored, so every held answer follows the rule of today (#2363).
    ``against_read._a_range`` leaves out more shapes; here a doubtful one stays a range, so a page shows the quote."""
    at = 0
    while m := _RANGE.search(quote, at):
        if not _PCT_TO_LEVEL.fullmatch(m.group(0)):
            return True
        at = m.end() - 1                    # the level's first digit: it may open a range of its own
    return False


def quote_period(quote: str) -> str:
    """The span a KPI's quote itself names, ``full_year`` or ``year_to_date``; "" when its words do not settle it: they
    name none, both, a quarter too, or a plan."""
    q = _fold(quote)
    said = _OTHER_SIDE.split(q, maxsplit=1)[0]
    year, ytd = bool(_YEAR_SPAN.search(said)), bool(_YTD_SPAN.search(said))
    if year == ytd or _QUARTER_SPAN.search(q) or _PLAN.search(q):
        return ""
    return "full_year" if year else "year_to_date"


def _mark_guide(guide: list[dict], src: dict[str, tuple[str, str]]) -> None:
    """Each guide item stated on the call gets ``in_release``: whether every number of it is written in the release
    (None when no release is paired), and ``release_conflict``: whether the release guides the same metric and
    period with other numbers. A guide figure said only on the call is what the release does not have."""
    release = " ".join(text for kind, text in src.values() if kind == "release")
    from_release = {(_fold(g["metric"]), _fold(g["period"])): (g.get("low"), g.get("high"))
                    for g in guide if g.get("from") == "release"}
    for g in guide:
        if g.get("from") != "call":
            continue
        g["in_release"] = numbers_written([g.get("low"), g.get("high")], release) if release else None
        other = from_release.get((_fold(g["metric"]), _fold(g["period"])))
        g["release_conflict"] = other is not None and other != (g.get("low"), g.get("high"))


def check(answer: dict | None, message: str) -> dict | None:
    """``answer`` (:func:`parse`'s) with every item the text does not support moved to ``dropped``.

    The call format is checked first, because a call whose prepared remarks were published separately takes its
    guide from the release only. ``checked`` counts what was kept and dropped, so the audit and a page can say it.
    """
    if answer is None:
        return None
    src = sources(message)
    out = dict(answer)
    dropped = list(answer.get("dropped") or [])
    fmt = dict(answer.get("call_format") or {})
    if fmt.get("prepared_separately") or fmt.get("moderated"):
        s = src.get(fmt.get("source") or "")
        if s is None or not quoted(fmt.get("quote") or "", s[1]):
            dropped.append({"field": "call_format", "index": 0,
                            "why": "unknown source" if s is None else "quote not in its source"})
            fmt = {"prepared_separately": None, "moderated": None, "source": "", "quote": ""}
    out["call_format"] = fmt
    for field in LIST_FIELDS:
        kept = []
        for i, item in enumerate(answer.get(field) or []):
            why = _why_not(field, item, src, bool(fmt.get("prepared_separately")))
            if why or len(kept) >= MAX_ITEMS:
                dropped.append({"field": field, "index": i, "why": why or OVER})
            else:
                kept.append({**item, "from": "release" if item.get("source", "").startswith("R") else "call"})
        out[field] = kept
    _mark_guide(out["guide"], src)
    for it in out["segment_kpis"]:
        quote = it.get("quote") or ""
        it["period"] = quote_period(quote) or it.get("period") or "unclear"     # the quote's own words win
        it["compared"] = bool(_COMPARED.search(quote))
        # The direction is derived, not taken on trust (#2361, LA4-F1): a beat or miss needs an expectation or a
        # plan in the quote, not only last year; any other direction needs a comparison, or it is a stated level.
        expected = it.get("direction") in _AGAINST_EXPECTED
        it["compared"] = it["compared"] or (expected and bool(_EXPECTED.search(quote)))   # an estimate is one
        if not (_EXPECTED.search(quote) if expected else it["compared"]):
            it["direction"] = "stated"
    officers = [text for sid, (kind, text) in sorted(src.items()) if kind == "filing"]
    out["management_change"] = [{**m, "item_502": officers} for m in out["management_change"]]
    d = dict(answer.get("guide_direction") or {})
    if d.get("value") and d["value"] != "none":
        why = _why_not("guide_direction", d, src, False)
        if why:
            dropped.append({"field": "guide_direction", "index": 0, "why": why})
            d = {"value": "", "source": "", "quote": ""}
    elif d.get("value") == "none":
        d = {"value": "none", "source": "", "quote": ""}
    out["guide_direction"] = d
    out["dropped"] = dropped
    out["checked"] = {"call_only_guide": sum(1 for g in out["guide"] if g.get("in_release") is False),
                      # a kept call format counts like a dropped one does (#2146), so the two counts add up
                      "kept": sum(len(out[f]) for f in LIST_FIELDS) + (d.get("value") not in ("", "none", None))
                      + bool(fmt.get("prepared_separately") or fmt.get("moderated")),
                      "dropped": sum(1 for x in dropped if x.get("why") != OVER),
                      "release": any(k.startswith("R") for k in src), "rules": CHECK_VERSION}
    return out
