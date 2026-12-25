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
field needs (an analyst's objection from an analyst turn, an unanswered question asked by an analyst and answered by
management). Who said it is never asked: the code writes the turn's ``speaker`` and ``role`` on the item. A failed item is dropped with its reason, never repaired; a field the text does not support stays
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
#: ``-5`` (#2719, avo 25 Dec 2026: one reading of a call for the News card and Earnings Radar R8): his six questions.
#: New: the three main numbers against last year, the reason, the risks, the analysts' objections, and how management
#: speaks before and in the answers. Gone, because no page showed them: the long KPI list (the audits of 25 Dec found
#: full-year figures standing as the quarter's), ``reported``, ``reconciliation``, analyst figures, capital actions and
#: one-offs.
PROMPT_VERSION = "earnings.call-5"
#: The version of the rules that keep or drop an item, here and in ``against_read``; an answer holds it in ``checked``
#: (#2790). Raise it with every such change: the prompt's version does not move with the check. No value: before 2.
CHECK_VERSION = 3

#: The line a message carries when no release is paired (#1931). It is not a numbered source, so nothing cites it.
NO_RELEASE_NOTE = ("Note: no release is given for this quarter. Never write a reported figure, a prior-year "
                   "figure or a beat or miss from memory.")

#: One call is one message: the fields cannot be merged across chunks, so a longer call is skipped, never split.
MAX_CHARS = 160_000
#: The release is cut at a paragraph boundary past this length (a release's tail is tables and safe harbor).
RELEASE_MAX_CHARS = 40_000
#: The most checked items one field keeps, in the order the model gave them; an item that fails its check takes no
#: place. 40 is a bound on a runaway answer, not a page's length (lists ran to 41 valid items, 24 Dec 2026).
MAX_ITEMS = 40
#: Why an item past its list's cap is left out: not a failed check, so ``checked`` does not count it.
OVER = "over MAX_ITEMS"
#: The lists avo asked for short (25 Dec 2026): the first ones that pass their check.
CAPS = {"key_numbers": 3, "cause": 3, "risks": 5, "pushes": 12}

ROLES = ("operator", "ir", "management", "analyst", "unknown")
BASES = ("gaap", "adjusted", "unspecified")
DIRECTIONS = ("raise", "cut", "reaffirm", "withdraw", "mixed", "initiate", "none")
#: The span a key number covers. ``unclear`` when the text does not settle it, so a page says so.
PERIODS = ("quarter", "year_to_date", "full_year", "unclear")
CHANGES = ("departure", "appointment", "interim", "transition")
UNANSWERED_LABELS = ("no_number", "range_only", "follow_up", "deflected", "unclear")
PROMISE_STATUSES = ("kept", "slipped", "dropped", "not_mentioned")
#: The list fields, in the order the answer holds them.
LIST_FIELDS = ("guide", "not_in_guide", "key_numbers", "cause", "risks", "pushes", "unanswered", "management_change",
               "promises", "promise_status", "roles_differ")
PUSH_KINDS = ("objection", "hard")
#: What an analyst's turn asks. ``none``: a greeting or a thank-you, no question.
QUESTION_KINDS = (*PUSH_KINDS, "plain", "none")
TONES = ("much_weaker", "weaker", "mixed", "stronger", "much_stronger", "not_stated")
TONE_FIELDS = ("tone_prepared", "tone_answers")

#: Question 5 (what the analysts pushed on). B's trial of 25 Dec 2026 decides these words (#2889, #2719).
Q5_INSTRUCTION = (
    "  pushes: list of the analyst turns that push management: {kind (objection or hard), topic, challenge, source (an "
    "analyst turn), quote}. objection: the analyst SAYS that a result, the outlook or an answer is weak, "
    "disappointing, inconsistent or hard to believe; challenge is those words of doubt, copied EXACTLY from the quote, "
    "such as \"that looks light against your peers\". hard: a question that asks management to defend or explain a "
    "weak point named in the question; challenge is \"\". An analyst who only asks for a number, an update, a cause, an "
    "outlook or more detail gives NO item, also on a weak subject (\"how should we think about margins\", \"what drove "
    "the decline\").\n"
    "  question_kinds: {\"T14\": kind, ...}: ONE label for EVERY analyst turn: objection, hard, plain (every other "
    "question) or none (a greeting or a thank-you with no question). A turn in pushes has the same kind here.\n"
)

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
    "  key_numbers: the 3 numbers that matter most for this quarter, most important first, at most 3: RESULTS, never an "
    "expectation: {name, period, value (the level, or null when only a change is stated), value_high (the top of a "
    "range, else null), unit, change (the change against the SAME PERIOD LAST YEAR, only when the quote states it, else "
    "null), change_unit, source, quote}. Take the company's own main numbers (revenue, EPS, margin, the unit count or "
    "backlog it is run by). period is the span the figure covers: quarter, year_to_date, full_year or unclear; read it "
    "from the quote, from the sentences before it or from the heading of its table, never from the call being about a "
    "quarter: a fourth-quarter release often gives the full year beside the quarter. When the text gives both, take the "
    "quarter's. A balance on the quarter's last day is quarter. Never a change against the previous quarter.\n"
    "  cause: why results grew or fell in management's own words, at most 3, the largest first: {subject (what moved), "
    "direction (up or down), reason (at most 200 characters, only from its quote), source, quote}.\n"
    "  risks: problems or risks management names for the business, at most 5, the largest first: {risk (at most 200 "
    "characters, only from its quote), new (true only when the words say it is new or has just begun), source, quote}. "
    "Never the legal safe-harbor list.\n"
    + Q5_INSTRUCTION +
    "  unanswered: list of analyst questions management did not answer clearly: {topic, label (no_number: a number or a "
    "date was asked and the answer has none; range_only: only a wide range; follow_up: \"we'll follow up\"; deflected: "
    "answers another question; unclear: talks about it and settles nothing), question_source (an analyst turn), "
    "question_quote, answer_source (the management turn that answered), answer_quote}.\n"
    "  management_change: list of CEO, CFO or other officer changes: {role, change (departure, appointment, "
    "interim, transition), person, effective (date or text as stated, or \"\"), source, quote}.\n"
    "  promises: list of non-numeric commitments with a date or period (\"plant online by year-end\", \"deal closes "
    "in H2\"): {promise, due (as stated), source, quote}.\n"
    "  promise_status: for each PREVIOUS PROMISE [P<n>] listed, if any: {ref (\"P1\"), status (kept, slipped, "
    "dropped, not_mentioned), source, quote}; not_mentioned takes no source or quote.\n"
    "  call_format: {prepared_separately (true when the call says its prepared remarks were published separately and "
    "only Q&A follows), source, quote (for a true value)}.\n"
    "  tone_prepared, tone_answers: {value, quotes: [1 to 3 of {source, quote}]}: how management speaks of the business "
    "AHEAD in its prepared speech (before the first analyst turn), and in its answers to analysts: much_weaker, weaker, "
    "mixed, stronger, much_stronger, or not_stated when it does not say. Only management's own words in this call; no "
    "comparison with another call, no guess about the share price.\n"
    "  roles_differ: list of the turns you cite whose role in brackets is wrong by what the turn says (an analyst's turn "
    "that is management answering): {source, role (operator, ir, management or analyst), quote (the words that show "
    "it)}.\n"
    "When no release is given, no reported, prior-year or consensus figure and no beat or miss comes from memory: only "
    "what a call turn says, quoted.\n"
    "Return JSON only."
)

#: The quarter's number in the message's head (:func:`build_user`).
_CALL = re.compile(r"^Call: \d{4}Q([1-4])\b", re.M)
_SOURCE = re.compile(r"^[RT]\d{1,4}$")
_LINE = re.compile(r"^\[([RTPF]\d{1,4})\] (?:\(([a-z]+)\) )?(.*)$")
_NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?|\.\d+")
_SPACE = re.compile(r"\s+")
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
#: The words of a move, up or down.
_UP = (r"increas(?:ed?|es|ing)|grew|grow(?:th|n|s|ing)?|r[oi]sen?|rises|up|gain(?:ed|s)?|improv(?:ed|ement|es|ing)"
       r"|expan(?:ded|sion)")
_DOWN = r"decreas(?:ed?|es|ing)|declin(?:ed?|es|ing)|down|fell|dropp?(?:ed)?|contract(?:ed|ion)|reduc(?:ed|tion)"
_ABOUT = r"(?:approximately|about|around|nearly|almost|roughly|over|more than|slightly|another|(?:US)?\$|RMB|BRL|\s)*"
#: The move's word right before the figure ("declined 26%", "growth of $0.55"), or a few words and then "by" ("reduced
#: revenue from X by nearly 50%"). "Lower margin of 20%" and "down at 74%" may be levels, so they get no sign.
_MOVED = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\b(?:\s+(?:by|of)\b"
                    rf"|(?:(?!\b(?:to|driven|led|offset|helped|supported|impacted|fueled)\b)[^\d,;.$]){{1,50}}?\bby\b)?"
                    rf"\s*{_ABOUT}$", re.I)
_UP_WORD = re.compile(rf"\b(?:{_UP}|higher|stronger|strength|record|accelerat\w*)\b", re.I)
_DOWN_WORD = re.compile(rf"\b(?:{_DOWN}|lower|weak\w*|soft\w*|slow\w*|headwinds?|pressur\w*)\b", re.I)
#: "Revenue grew to $40 million, or 8%": the move's word stands before the level, the figure after it.
_MOVED_TO = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+to\s+{_ABOUT}[\d.,]+\s*(?:thousand|million|billion)?,?"
                       rf"\s*(?:or\s+)?{_ABOUT}$", re.I)
#: "Grew 5% sequentially and 12% year over year": one move's word for two figures, with no other such word between.
_MOVED_AND = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN}))\s+(?:by\s+)?{_ABOUT}\d[\d.,]*\s*(?:%|percent)?"
                        rf"(?:(?!\b(?:{_UP}|{_DOWN})\b)[^\d;.]){{1,40}}?\band\s+{_ABOUT}$", re.I)
#: The word right behind the figure: "12% above last year's weak quarter", "an 8% decrease".
_SIDE_AFTER = re.compile(
    r"\s*(?:%|percent(?:age points?)?|basis points|bps?|points|cents|thousand|million|billion)?"
    r"(?:\s+(?:year[- ](?:over|on)[- ]year|y/?o/?y|organic|constant[- ]currency|reported|annual|net|sales|revenue|"
    rf"comparable|adjusted))*\s+(?:(?P<up>above|ahead of|higher|better|{_UP})|(?P<down>below|behind|lower|worse|fewer|{_DOWN}))\b",
    re.I)
#: The same period of last year, the one comparison a key number's ``change`` may have. A quarter named by its number
#: (``word``, ``digit``) is last year's only when it is the call's own (:func:`_vs_last_year`).
_LAST_YEAR = re.compile(
    r"year[- ](?:over|on)[- ]year|\by/?o/?y\b|(?:prior|last|previous)[- ](?:fiscal )?year|a year (?:ago|earlier)|year[- ]ago|"
    r"\b(?:compared (?:to|with)|versus|vs\.?|from|over) (?:[$€£]?\d[\d.,]*\s*(?:%|percent|cents|thousand|million|billion)? "
    r"(?:in|for) )?(?:the )?(?:same (?:quarter|period)|(?P<word>first|second|third|fourth) (?:fiscal )?quarter of (?:fiscal )?"
    r"(?:20)?\d\d|q(?P<digit>[1-4]) (?:of )?(?:fiscal )?(?:20)?\d\d|"
    r"(?:fiscal )?20[1-3]\d\b(?! (?:new|customers|stores|units|employees|locations)\b))", re.I)
_NTH = {"first": 1, "second": 2, "third": 3, "fourth": 4}
#: A change against the quarter before.
_SEQUENTIAL = re.compile(r"\bsequential|quarter[- ](?:over|on)[- ]quarter|\bq/?o/?q\b|(?:prior|previous|last|preceding) quarter",
                         re.I)
#: The next figure of a quote, a year or a quarter's number aside.
_NEXT_FIGURE = re.compile(r"(?<![\dq.,])(?!20[1-3]\d\b)\d", re.I)
#: Words of an expectation, and of a result: the one nearest before a figure, in its own clause, says which it is.
_FORECAST = re.compile(r"\b(?:expects?|anticipates?|projects?|forecasts?|targets?|targeting|plans? (?:to|for)|we see|guide|guiding|"
                       r"guidance(?!-)|outlook|will|should|likely|estimates?|looking for|range (?:is|of|for)|"
                       r"(?:is|are) (?:expected|projected|anticipated))\b", re.I)
_RESULT = re.compile(r"\b(?:was|were|grew|rose|fell|declined|decreased|increased|improved|came|reported|delivered|generated|"
                     r"achieved|reached|total+ed|recorded|posted|had|ended|finished|exceeded|beat)\b", re.I)
#: A result's verb right behind the figure ("revenue of $5 billion grew 12%").
_RESULT_AFTER = re.compile(r"\s*(?:%|percent|cents|thousand|million|billion)?\s*(?:grew|rose|fell|declined|decreased|increased|"
                           r"improved|came in|beat|exceeded|(?:was|were) (?:up|down|above|below|ahead))\b", re.I)
#: The guidance a result is held against ("above the midpoint of our guidance"): no word of an expectation.
_HELD_AGAINST = re.compile(r"\b(?:above|below|ahead of|exceed\w*|beat(?:ing|s)?|versus|vs\.?|against|in line with|within|than|"
                           r"compared (?:to|with)|(?:high|low|top|upper|lower) end of)\s+(?:[\w'-]+\s+){0,5}?"
                           r"(?:guidance|outlook|forecasts?|targets?|estimates?|range)\b(?: of\b)?", re.I)
_CLAUSE = re.compile(r";|\.(?=\s|$)")
#: Words that say a risk is new.
_NEW = re.compile(r"\b(?:new|newly|first time|emerg\w*|beg[au]n|begin\w*|start(?:ed|ing)|recent(?:ly)?|just)\b", re.I)
#: A question, which is no doubt of the analyst's own (#2889): it ends in "?", or opens as one. "Was weaker than we
#: expected" and "if I look at your peers, that seems light" open with such a word and are statements.
_ASKS = re.compile(r".*\?\W*$|\W*(?:and |so |just |then )*(?:(?:how|what|when|where|which|who|why|whether|any)\b|"
                   r"if you (?:could|can|would|might)\b|"
                   r"(?:can|could|would|will|should|do|does|did|is|are|was|were|has|have)(?:n't)? (?:you|we|i|it|they|he|she|"
                   r"there|this|that|these|those|your|our|any|the(?! (?:\w+est|worst|most|least|first|second|third)\b))\b)",
                   re.I | re.S)
#: Period and year labels a line may name without its quote writing them ("Q3", "FY2026", "2026"); ``against_read`` too.
_PERIOD = re.compile(r"\b(?:[QH][1-4]|FY\s?\d{2,4}|CY\s?\d{2,4}|(?:19|20)\d{2})\b", re.IGNORECASE)
#: What a result is compared with (``against_read``'s miss and decline rules).
_COMPARED = re.compile(r"year[- ]over[- ]year|\by/?o/?y\b|sequential|versus|\bvs\.?|compared|prior[- ]year|last year|"
                       r"from \$?\d|\bplan\b|guid|expectation|outlook|consensus|a year ago|quarter ago", re.IGNORECASE)
#: Words that name a span longer than the quarter, and words that name the quarter (:func:`quote_period`). A year named
#: for a date or for another year ("fiscal year-end", "last fiscal year") names no span.
_YEAR_SPAN = re.compile(r"(?<!last )(?<!prior )(?<!previous )(?<!next )(?<!end of )(?<!end of the )"
                        r"(?<!ending )(?<!exiting )(?<!entering )(?<!into )(?<!start of )(?<!beginning of )"
                        r"\b(?:(?:full|fiscal|entire|whole)[- ]year\b(?![- ]end)|fiscal 20\d\d\b|for the year\b|(?:twelve|12) months ended\b)")
_YTD_SPAN = re.compile(r"(?<!last )(?<!prior )\b(?:year[- ]to[- ]date|ytd|first half|first (?:six|nine|6|9) months|"
                       r"(?:six|nine|6|9) months ended)\b")
_QUARTER_SPAN = re.compile(r"\bquarter|\bq[1-4]\b|\b(?:three|3) months\b|\bsequential")
#: What follows names the other side of a comparison, but not in "year over year", "over $100 million" or "cash flow
#: from operations"; and a plan or an annualized rate, whose year is not the figure's.
_OTHER_SIDE = re.compile(r"\b(?:compar(?:ed|ison)|versus|vs|than|(?<!year[- ])over(?! \$)|"
                         r"from(?! (?:operat|invest|financ|continuing))|(?!^)in line with|exceed\w*(?! \$)|ahead of)\b")
_PLAN = re.compile(r"guid|outlook|forecast|expect|\bplan|target|annuali[sz]ed")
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
        speaker = _one_line(str(t.get("speaker") or "").replace(":", " ")) or "unknown"     # ": " ends the name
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


def said(src: dict[str, tuple[str, str]]) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """``(the sources with a turn's words alone, {turn: speaker})``: a quote is somebody's words, never their name."""
    words, who = dict(src), {}
    for sid, (role, text) in src.items():
        if sid.startswith("T"):
            who[sid], _, rest = text.partition(": ")
            words[sid] = (role, rest)
    return words, who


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
    elif field == "key_numbers":
        out.update(name=_text(item.get("name"), 120), period=_choice(item.get("period"), PERIODS) or "unclear",
                   unit=_text(item.get("unit"), 40), change_unit=_text(item.get("change_unit"), 40))
        nums = {k: _num(item.get(k)) for k in ("value", "value_high", "change")}
        if not out["name"] or (nums["value"] is None and nums["change"] is None):
            return None, "no name or number"
    elif field == "cause":
        out.update(subject=_text(item.get("subject"), 120), direction=_choice(item.get("direction"), ("up", "down")),
                   reason=_text(item.get("reason"), 200))
        if not out["subject"] or not out["reason"]:
            return None, "no subject or reason"
    elif field == "risks":
        out.update(risk=_text(item.get("risk"), 200), new=item.get("new") is True)
        if not out["risk"]:
            return None, "no risk"
    elif field == "pushes":
        out.update(kind=_choice(item.get("kind"), PUSH_KINDS), topic=_text(item.get("topic"), 200),
                   challenge=quote_text(item.get("challenge")))
        if not out["kind"]:
            return None, "unknown kind"
    elif field == "roles_differ":
        out["role"] = _choice(item.get("role"), ROLES[:-1])
        if not out["role"] or not out["source"].startswith("T"):
            return None, "no turn or role"
    elif field == "unanswered":
        out = {"topic": _text(item.get("topic"), 200),
               "label": _choice(item.get("label"), UNANSWERED_LABELS) or "unclear",
               "question_source": _source(item.get("question_source")),
               "question_quote": quote_text(item.get("question_quote")),
               "answer_source": _source(item.get("answer_source")),
               "answer_quote": quote_text(item.get("answer_quote"))}
        if not all(out[k] for k in ("question_source", "question_quote", "answer_source", "answer_quote")):
            return None, "no question or answer source"
        return out, ""
    elif field == "management_change":
        out.update(role=_text(item.get("role"), 40), change=_choice(item.get("change"), CHANGES),
                   person=_text(item.get("person"), 80), effective=_text(item.get("effective"), 40))
        if not out["change"]:
            return None, "unknown change"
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
    out["call_format"] = {"prepared_separately": f.get("prepared_separately") is True, "source": _source(f.get("source")),
                          "quote": quote_text(f.get("quote"))}
    kinds = data.get("question_kinds") if isinstance(data.get("question_kinds"), dict) else {}
    out["question_kinds"] = {sid: kind for k, v in kinds.items()
                             if (sid := _source(k)).startswith("T") and (kind := _choice(v, QUESTION_KINDS))}
    for field in TONE_FIELDS:
        t = data.get(field) if isinstance(data.get(field), dict) else {}
        said_ = t.get("quotes") if isinstance(t.get("quotes"), list) else []
        out[field] = {"value": _choice(t.get("value"), TONES),
                      "quotes": [{"source": _source(q.get("source")), "quote": quote_text(q.get("quote"))}
                                 for q in said_[:3] if isinstance(q, dict)]}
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


def numbers_in(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in _NUMBER.findall(str(text or ""))]


def numbers_written(values, quote: str) -> bool:
    """Every number of ``values`` (None skipped) is written in ``quote``; a sign is the words' business
    ("down 12%"), so the absolute value is what must be there."""
    have = numbers_in(quote)
    return all(any(abs(abs(v) - h) <= 1e-9 * max(1.0, h) for h in have) for v in values if v is not None)


#: The roles a field's source may have.
#: IR may carry the guide: on many calls the IR officer reads it (the first pass dropped 25 items as "source is ir").
_COMPANY = ("release", "management", "ir")
_ROLES = {"guide": _COMPANY, "guide_direction": _COMPANY, "not_in_guide": _COMPANY, "key_numbers": _COMPANY,
          "cause": _COMPANY, "risks": _COMPANY, "pushes": ("analyst",),
          "management_change": ("release", "management", "operator", "ir"),
          "call_format": ("operator", "ir", "management", "release"), "promises": ("release", "management"),
          "promise_status": ("release", "management"), "roles_differ": ROLES}
_NUMS = {"guide": ("low", "high", "spread"), "key_numbers": ("value", "value_high", "change")}


def _why_not(field: str, item: dict, src: dict[str, tuple[str, str]], prepared_separately: bool,
             read_as: dict[str, str]) -> str:
    """Why ``item`` is not supported by the text, or "" when it is. ``read_as`` is the role the model read where the
    provider's title is wrong: the source fits its field when either role does, and :func:`_who` marks the item."""
    def fits(sid: str, roles) -> bool:
        return src[sid][0] in roles or read_as.get(sid) in roles

    if field == "unanswered":
        q, a = src.get(item["question_source"]), src.get(item["answer_source"])
        if q is None or a is None:
            return "unknown source"
        if not fits(item["question_source"], ("analyst",)) or not fits(item["answer_source"], ("management",)):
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
    if not fits(item["source"], _ROLES[field]):
        return f"source is {s[0]}"
    if field == "guide" and prepared_separately and s[0] != "release":
        return "prepared remarks not in the call: guide from the release only"
    quote = item["quote"]
    if not quoted(quote, s[1], whole_numbers=True):
        return "quote not in its source"
    if field == "guide" and item.get("words") and not quoted(item["words"], quote):
        return "words not in the quote"
    # A line built from the quote ("reason", "risk") may carry no number the quote does not write.
    if not numbers_written([item.get(k) for k in _NUMS.get(field, ())]
                           + numbers_in(_PERIOD.sub(" ", item.get("reason") or item.get("risk") or "")), quote):
        return "a number is not in the quote"
    if field == "pushes" and item["kind"] == "objection":
        words = item.get("challenge") or ""
        if len(words.split()) < 2 or not quoted(words, quote):
            return "an objection without the analyst's words of doubt"
        if _ASKS.match(words):
            return "a question is not an objection"
    return ""


def _who(item: dict, src: dict[str, tuple[str, str]], who: dict[str, str], read_as: dict[str, str],
         key: str = "source", prefix: str = "") -> dict:
    """``{speaker, role}`` of a call turn an item cites, and ``role_read`` where the model read another role."""
    sid = item.get(key) or ""
    if sid not in who:
        return {}
    out = {f"{prefix}speaker": who[sid], f"{prefix}role": src[sid][0]}
    if sid in read_as:
        out[f"{prefix}role_read"] = read_as[sid]
    return out


def role_differs(item: dict) -> bool:
    """Whether an item cites a turn whose role the model read otherwise than the provider's title (:func:`_who`)."""
    return any(k.endswith("role_read") for k in item)


def _figure(value: float, quote: str) -> re.Match | None:
    """Where ``quote`` writes the figure ``value``."""
    said_ = f"{value:,.10g}"
    zeros = "0*" if "." in said_ else r"(?:\.0+)?"                             # "$1.20", "40.0"
    return re.search(rf"(?<![\d.,]){re.escape(said_)}{zeros}(?![\d]|[.,]\d)", quote.replace("‑", "-"))


def move_sign(value, quote: str) -> str:
    """``"+"`` or ``"−"`` when ``quote`` names the figure ``value`` as a move, not a level; else ``""``."""
    if value is None or value <= 0:
        return ""
    at = _figure(value, quote)
    m = _MOVED.search(quote[:at.start()]) if at else None
    return "" if m is None else "+" if m["up"] else "−"


def _change_sign(size: float, quote: str) -> str:
    """The sign of a change, from the words that stand at the figure; "" when they do not settle it. A word elsewhere in
    the quote ("last year's weak quarter", "despite headwinds") is about something else."""
    if sign := move_sign(size, quote):
        return sign
    at = _figure(size, quote)
    before = quote[:at.start()] if at else ""
    m = at and (_SIDE_AFTER.match(quote, at.end()) or _MOVED_TO.search(before) or _MOVED_AND.search(before))
    return "" if not m else "+" if m["up"] else "−"


def _vs_last_year(size: float, quote: str, quarter: int | None) -> bool:
    """Whether ``quote`` compares the change ``size`` with last year. Beside a change against another quarter, only the
    words between this figure and the next one count. ``quarter``: the number of the call's own quarter."""
    def compared(text: str) -> tuple[bool, bool]:
        named = [(m["word"] or m["digit"], m) for m in _LAST_YEAR.finditer(text)]
        own = [not n or (_NTH.get(n.lower()) or int(n)) == quarter for n, _ in named]
        return any(own), not all(own) or bool(_SEQUENTIAL.search(text))

    last_year, other = compared(quote)
    if other:
        at = _figure(size, quote)
        rest = quote[at.end():] if at else ""
        after = _NEXT_FIGURE.search(rest)
        last_year, other = compared(rest[:after.start()] if after else rest)
    return last_year and not other


def _forecast(it: dict) -> bool:
    """Whether the quote states a key number as an expectation: the nearest such word before it, in its own
    clause, is a forecast's."""
    value = it["value"] if it["value"] is not None else it["change"]
    at = _figure(abs(value), it["quote"]) if value is not None else None
    if at is None or _RESULT_AFTER.match(it["quote"], at.end()):
        return False
    before = _HELD_AGAINST.sub(" ", _CLAUSE.split(it["quote"][:at.start()])[-1])
    last = {kind: max((m.start() for m in kind.finditer(before)), default=-1) for kind in (_FORECAST, _RESULT)}
    return last[_FORECAST] > last[_RESULT]


def _one_way(quote: str) -> str:
    """``up`` or ``down`` when the quote's words name one of the two and not the other, else ``""``."""
    up, down = bool(_UP_WORD.search(quote)), bool(_DOWN_WORD.search(quote))
    return "" if up == down else "up" if up else "down"


def _mark_number(it: dict, quarter: int | None) -> str:
    """A key number's span from its quote, and its ``change`` signed by the quote's words. A change that is not against
    last year, or whose side the words do not settle, is taken off: the level still stands. Returns why the whole item
    goes, or ""."""
    quote = it["quote"]
    if _forecast(it):
        return "an expectation, not a result"
    it["period"] = quote_period(quote) or it["period"]                       # the quote's own words win
    if it["change"] is not None:
        size = abs(it["change"])
        sign = _change_sign(size, quote) if _vs_last_year(size, quote, quarter) else ""
        it["change"] = None if not sign else -size if sign == "−" else size
        if it["change"] is None:
            it["change_unit"] = ""
    return "a change that is not against last year" if it["value"] is None and it["change"] is None else ""


def _tone(t: dict, field: str, src: dict[str, tuple[str, str]], who: dict[str, str], first: int | None,
          dropped: list[dict]) -> dict:
    """A tone with its quotes checked: management's own words, before the first analyst turn (``first``) or after it.
    A value that keeps no quote is unknown (""), which is not ``not_stated``."""
    after = field == "tone_answers"
    if after and first is None:
        return {"value": "not_stated", "quotes": []}
    value, kept = t.get("value") or "", []
    for i, q in enumerate(t.get("quotes") or [] if value not in ("", "not_stated") else []):
        s = src.get(q["source"])
        turn = int(q["source"][1:]) if q["source"] in who else None
        why = ("unknown source" if s is None or turn is None else
               f"source is {s[0]}" if s[0] not in ("management", "ir") else
               "not in this part of the call" if first is not None and (turn > first) != after else
               "quote not in its source" if not quoted(q["quote"], s[1], whole_numbers=True) else "")
        if why:
            dropped.append({"field": field, "index": i, "why": why})
        else:
            kept.append({**q, "speaker": who[q["source"]]})
    return {"value": value if kept or value == "not_stated" else "", "quotes": kept}


def _questions(kinds: dict[str, str], src: dict[str, tuple[str, str]]) -> dict:
    """The analysts' turns counted by kind; ``unlabelled`` are those the reply left out, so the counts add up."""
    turns = [sid for sid, (role, _) in src.items() if sid.startswith("T") and role == "analyst"]
    count = {k: sum(1 for t in turns if kinds.get(t) == k) for k in QUESTION_KINDS}
    return {"turns": len(turns), **count, "unlabelled": len(turns) - sum(count.values())}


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
    """The span a figure's quote itself names, ``full_year`` or ``year_to_date``; "" when its words do not settle it: they
    name none, a quarter too, or a plan."""
    q = _fold(quote)
    said = _OTHER_SIDE.split(q, maxsplit=1)[0]
    if "bringing" in q:         # "Year to date we opened 13 hubs, bringing the network to 46": two figures, two spans
        return ""
    if _QUARTER_SPAN.search(q) or _PLAN.search(said):
        return ""
    if _YTD_SPAN.search(said):                       # first: "the first six months of the fiscal year"
        return "year_to_date"
    return "full_year" if _YEAR_SPAN.search(said) else ""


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
    src, who = said(sources(message))
    call = _CALL.search(message)
    quarter = int(call[1]) if call else None
    out = dict(answer)
    dropped = list(answer.get("dropped") or [])
    fmt = dict(answer.get("call_format") or {})
    if fmt.get("prepared_separately"):
        s = src.get(fmt.get("source") or "")
        if s is None or not quoted(fmt.get("quote") or "", s[1]):
            dropped.append({"field": "call_format", "index": 0,
                            "why": "unknown source" if s is None else "quote not in its source"})
            fmt = {"prepared_separately": None, "source": "", "quote": ""}
    out["call_format"] = fmt
    separately = bool(fmt.get("prepared_separately"))
    kinds = answer.get("question_kinds") or {}
    read_as = {d["source"]: d["role"] for d in answer.get("roles_differ") or []
               if not _why_not("roles_differ", d, src, separately, {}) and d["role"] != src[d["source"]][0]}
    for field in LIST_FIELDS:
        kept = []
        for i, item in enumerate(answer.get(field) or []):
            why = _why_not(field, item, src, separately, read_as)
            if not why and field == "pushes" and kinds.get(item["source"], item["kind"]) != item["kind"]:
                why = "its turn has another label"
            if not why and field == "key_numbers":
                item = dict(item)
                why = _mark_number(item, quarter)
            if why or len(kept) >= CAPS.get(field, MAX_ITEMS):
                dropped.append({"field": field, "index": i, "why": why or OVER})
                continue
            origin = "release" if item.get("source", "").startswith("R") else "call"
            named = (_who(item, src, who, read_as) if field != "unanswered" else
                     {**_who(item, src, who, read_as, "question_source", "question_"),
                      **_who(item, src, who, read_as, "answer_source", "answer_")})
            kept.append({**item, "from": origin, **named})
        out[field] = kept
    _mark_guide(out["guide"], src)
    for it in out["cause"]:
        it["direction"] = it["direction"] if it["direction"] == _one_way(it["quote"]) else ""
    for it in out["risks"]:
        it["new"] = it["new"] and bool(_NEW.search(it["quote"]))
    out["questions"] = _questions(kinds, src)
    first = min((int(sid[1:]) for sid, (role, _) in src.items() if sid in who and role == "analyst"), default=None)
    out["qa_start"] = None if first is None else f"T{first}"
    for field in TONE_FIELDS:
        out[field] = _tone(answer.get(field) or {}, field, src, who, first, dropped)
    officers = [text for sid, (kind, text) in sorted(src.items()) if kind == "filing"]
    out["management_change"] = [{**m, "item_502": officers} for m in out["management_change"]]
    d = dict(answer.get("guide_direction") or {})
    if d.get("value") and d["value"] != "none":
        why = _why_not("guide_direction", d, src, False, read_as)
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
                      + separately,
                      "dropped": sum(1 for x in dropped if x.get("why") != OVER),
                      # kept although the provider gives a cited turn another role than the model read
                      "role_differs": sum(1 for f in LIST_FIELDS if f != "roles_differ" for it in out[f] if role_differs(it)),
                      "release": any(k.startswith("R") for k in src), "rules": CHECK_VERSION}
    return out
