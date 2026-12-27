"""The third question on an earnings call (#2719), for Earnings Radar's R8: three kinds of fact about what comes next.

What management has already seen since the quarter ended (``seen``), what lifted or lowered the reported or the next quarter and
does not repeat (``special``), and where in its own guide it says it will land (``guide_words``). They are asked apart from
``call_read``, whose question is long already: a line more there would put all its other fields up for trial again. The call is read
alone, without its release, and each fact is kept only with management's own words.

**The model says what is, code says what counts.** Each item carries labels, also when they mean that it is no such fact (a market
figure, something expected, a season); :func:`check` keeps the item and writes why it does not count in ``left_out``, "" when it does
(:func:`shown`). A short list of rules the model had to apply itself dropped true facts and kept false ones (27 Dec 2026). **No board
shows them and R8 gives them no weight** (avo, 25 Dec 2026): whether they say anything about the next report is not known, and an
answer counts for that only when it was read before it.
"""
from __future__ import annotations

import json
import re
from datetime import date

from . import call_read

PROMPT_VERSION = "earnings.call_third-3"
FIELDS = ("seen", "special", "guide_words")
ABOUT, WHEN = ("own_business", "market", "backlog", "deed"), ("after_quarter", "now", "inside_quarter", "expected")
TRENDS = ("better", "same", "worse", "no_direction")
QUARTERS = ("reported", "next", "last_year", "previous", "later", "year")
LINES, MOVES = ("sales", "cost", "profit"), ("up", "down")
NATURES = ("timing", "one_time", "step", "season", "market", "growth", "ordinary")
OF = ("company_guide", "cost_line", "one_part", "long_term", "other")
VALUES = ("careful", "upper", "lower", "moved", "condition", "plain")
MAX_ITEMS = {"seen": 6, "special": 5, "guide_words": 3}
_CALL = "=== CALL ==="
SPEAKS = ("management", "ir")

_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
#: The words that place a fact in time; without one of them "now" is a claim of the whole year ("retail velocity has been strong").
_TIME = re.compile(
    r"\b(now|currently|current|today|to date|so far|latest|recent|recently|past|last (?:\w+ ){0,3}(?:week|weeks|month|months)|following|"
    r"immediately after|since|as of|at this point|this (?:month|week|summer|fall|autumn|winter|spring|quarter|point|morning)|"
    r"quarter[- ]to[- ]date|into|carr\w+|" + _MONTHS + r"|q[1-4]|(?:first|second|third|fourth) quarter|days ago)\b", re.I)
#: Time words that look ahead, whatever the label says.
_AHEAD = re.compile(r"\b(rest of|balance of|remainder of|before|by (?:the )?(?:end|year)|end of (?:the|this) year|"
                    r"next (?:quarter|year|month)|expected|over time)\b", re.I)
_EXPECTS = re.compile(r"\b(expect|expects|expecting|anticipate|anticipates|will|should|guide|guiding|guidance|likely|plan to)\b", re.I)
_IS = re.compile(r"\b(was|were|has|have|had|been|saw|seen|seeing|is|are|'s|'re|remains?|remained|continues?|grew|rose|fell|softened|up|down)\b", re.I)
#: Spending on plant is neither sales nor cost nor profit, though its timing is told as if it were.
CAPITAL_SPENDING = re.compile(r"\b(capex|capital (?:spend|expend|invest)\w*|capital$|project capital|maintenance capital)", re.I)

#: The tried text, word for word (the version line too): another word is another trial and another version.
SYSTEM = (
    "You read one company's earnings call for three kinds of fact that a holder of the stock wants before the company's NEXT earnings release. "
    "Read only the text you are given; never use what you know about the company. [T<n>] is a turn of the call, with its role in brackets "
    "(operator, ir, management, analyst) and the speaker. The first lines say when the reported quarter ended and when its results were "
    "released; when they are \"not given\", take both from the call's own words.\n"
    "Only management's own words count (management and ir turns). An analyst's words are never a fact; they only show where to look. Read "
    "every turn to the end, the answers too: many of these facts stand only there. An empty list is a full answer and no fault. Every item "
    "names its source (\"T12\") and a quote: words copied EXACTLY from that one turn, at most 300 characters, holding what the item says. Never "
    "compute, never guess the next quarter or the share price. First write what the text says, then sort it with the labels: each label says "
    "what IS, also when that means the item will not be used.\n"
    "Answer with one JSON object only: {\"seen\": [...], \"special\": [...], \"guide_words\": [...]}.\n"
    "\n"
    "seen: list, at most 6, the company's own sales, orders, prices and margins first, deeds last: what management says it HAS SEEN of the "
    "business since the reported quarter ended, or sees right now: {what (at most 12 words), about, when, when_words, trend, source, quote}.\n"
    "  Look for: a later month by name (\"in October\"), \"quarter to date\", \"so far in Q4\", \"since quarter end\", \"as of today\", \"right now\", "
    "\"currently\", \"the latest four-week data\", \"in recent weeks\", \"is carrying into the fourth quarter\", \"this summer\" when the quarter ended "
    "before it.\n"
    "  about: own_business (the company's own sales, orders, bookings, deliveries, volumes, prices, margins by line or channel, usage, web "
    "traffic, customers' demand, book value; also the latest weeks' sales of its own product category), market (an index, an interest rate, an "
    "industry-wide count, an outside agency's figure), backlog (how large the backlog is or how far ahead it is booked), deed (a launch, a "
    "contract, a plant or product start, a shipment to come, hiring, a financing, a purchase).\n"
    "  when: exactly one of these four words, never a date: after_quarter (already seen after the reported quarter ended: \"through October "
    "21\", \"in October\", \"over the past several weeks\", \"is carrying into Q4\"), now (said of today without a date), inside_quarter (within the "
    "reported quarter, on its last day, or the year to date), expected (not seen yet).\n"
    "  Test for expected: when the words that carry the item are expect, anticipate, will, should, likely, guide, plan, \"probably stays\" or "
    "\"before year-end\", it is expected, also when they name the quarter that has already begun (\"we expect higher output in Q4\" is expected; "
    "\"output has been higher in October\" is after_quarter).\n"
    "  when_words: the words of the quote, copied, that say when; \"\" when there are none.\n"
    "  trend, decided last: how management says it stands against the reported quarter, last year or its own plan: better (\"a record\", \"up 10% "
    "from last year\", \"recovered\", \"better than we assumed\", \"ahead of last year\", \"well ahead\"), same (\"carrying into\", \"remained solid\", "
    "\"resilient\", \"looked similar\", \"continues\", \"no change so far\"), worse (\"softened\", \"slowdown\", \"trending down\", \"weaker\"; also when a "
    "decline speeds up or goes on), no_direction (a fact or a figure without any such word).\n"
    "\n"
    "special: list, at most 5, the largest first: what management itself says lifted or lowered sales, costs or profit because of timing, or "
    "of a thing that happens once, ended or began: {what (at most 12 words), when, line, moved, nature, amount, unit, source, quote}.\n"
    "  when: the quarter whose figures it touches: reported (the quarter just reported), next (the quarter that follows it), last_year (the "
    "same quarter of last year, so that only the comparison is touched), previous (the quarter before the reported one), later (after the next "
    "quarter), year (only told for the whole year).\n"
    "  line: what it moves: sales, cost (any expense, so also taxes and interest), profit (a margin, EPS or earnings as a whole).\n"
    "  moved: up or down: the way that LINE itself moves because of it. A tax credit moves cost down. A refund of tariffs moves cost down. A "
    "delayed project moves sales down in the quarter it left and up in the quarter it falls into. A saving moves cost down.\n"
    "  nature, decided last: timing (the same sales, shipments or costs fall in another quarter: pulled forward, delayed, ordered ahead of a "
    "price rise, customers using up stock, a holiday that moved, more or fewer days, only part of a quarter), one_time (happens once: a "
    "refund, a gain, a credit, a charge, a settlement, a strike, a storm, an accident, a customer program), step (ended or began and stays so: "
    "a contract, a licence, a customer, a tax or tariff, a sold or closed business; never a bought business), season (comes every year: "
    "weather of the season, year-end patterns, yearly events, planned maintenance), market (exchange rates, commodity prices, interest rates, "
    "weak or strong demand, prices that follow costs with a delay), growth (the company's own growth, a bought business and what it adds or "
    "costs, a savings program, new products, new plants), ordinary (anything else).\n"
    "  amount, unit: the one number of the quote that sizes it, as written, or null.\n"
    "  A thing told for the quarter before the reported one is previous, never reported, also when management uses it to explain this "
    "quarter's change. A cost that comes with every deal of a company whose business is such deals is ordinary.\n"
    "  Leave out: what touches only cash (a tax refund shifted to another year), debt, working capital or capital spending; an analyst's guess "
    "that management does not confirm.\n"
    "\n"
    "guide_words: list, at most 3: words of management on HOW its guide, outlook or plan is set, or where in it the company will land: {words "
    "(copied from the quote), of, value, source, quote}.\n"
    "  of: company_guide (the company's own guide or plan for its total sales, profit, margin or cash of the next quarter or of the current or "
    "next fiscal year), cost_line (one cost, tax, lease or spending figure), long_term (a target beyond the year, a market forecast, a "
    "pipeline), one_part (a segment, a product, a region), other (the industry, the balance sheet, hedging, credit; a general caution to "
    "listeners).\n"
    "  value, decided last: careful (management calls the guide prudent, conservative, measured or cautious, or says that it left out a gain "
    "it can see or built in a concern), upper (it says it will land in the upper half or top of the range, or sees upside to the guide), lower "
    "(it says it will land in the lower half or bottom of the range), moved (the guide was raised, cut, narrowed or given anew: the figures "
    "tell that already), condition (what would have to happen for the upper or lower end), plain (none of these: \"at least 5%\", \"on track\", "
    "\"very achievable\", \"balanced\", room kept for a purchase, assumptions that things stay as they are).\n"
    "\n"
    "Prompt version: earnings.call_third-3 (draft).\n"
)


def build_user(message: str, quarter_end: date | None = None, released: date | None = None) -> str:
    """The third question's message from the first one's: its two header lines, the two days, and the call's turns."""
    head, _, call = message.partition(_CALL)
    return "\n".join([*head.splitlines()[:2], f"Reported quarter ended: {quarter_end or 'not given'}",
                      f"Results released: {released or 'not given'}"]) + f"\n\n{_CALL}{call}"


def reply_lists(raw: str, fields) -> dict[str, list[dict]] | None:
    """The reply's lists of objects by field, or None when it is no JSON object holding every one of ``fields`` (never raises)."""
    from .sec_locator import strip_fence
    try:
        data = json.loads(strip_fence(raw))
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict) or any(not isinstance(data.get(f), list) for f in fields):
        return None
    return {f: [i for i in data[f] if isinstance(i, dict)] for f in fields}


def parse(raw: str) -> dict | None:
    """The reply's three lists in their stored shape, or None for a reply that cannot be used."""
    got = reply_lists(raw, FIELDS)
    if got is None:
        return None
    choice, text = call_read._choice, call_read._text
    shape = {
        "seen": lambda i: {"what": text(i.get("what")), "about": choice(i.get("about"), ABOUT), "when": choice(i.get("when"), WHEN),
                           "when_words": text(i.get("when_words")), "trend": choice(i.get("trend"), TRENDS)},
        "special": lambda i: {"what": text(i.get("what")), "when": choice(i.get("when"), QUARTERS), "line": choice(i.get("line"), LINES),
                              "moved": choice(i.get("moved"), MOVES), "nature": choice(i.get("nature"), NATURES),
                              "amount": text(i.get("amount"), 40), "unit": text(i.get("unit"), 40)},
        "guide_words": lambda i: {"words": text(i.get("words")), "of": choice(i.get("of"), OF), "value": choice(i.get("value"), VALUES)}}
    return {f: [{**shape[f](i), "source": call_read._source(i.get("source")), "quote": call_read.quote_text(i.get("quote"))}
                for i in got[f][:MAX_ITEMS[f]]] for f in FIELDS}


def _seen(item: dict) -> str:
    words, quote = item["when_words"], item["quote"]
    if item["about"] != "own_business":
        return item["about"] or "no label"
    if item["when"] not in ("after_quarter", "now"):
        return item["when"] or "no label"
    if item["trend"] not in ("better", "same", "worse"):
        return item["trend"] or "no label"
    if not _TIME.search(words):
        return "no time named"
    if _AHEAD.search(words) and not re.search(r"carr|into", words):
        return "looks ahead"
    return "expected" if _EXPECTS.search(quote) and not _IS.search(_EXPECTS.sub("", quote)) else ""


def _special(item: dict) -> str:
    if item["when"] not in ("reported", "next"):
        return item["when"] or "no label"
    if item["nature"] not in ("timing", "one_time", "step"):
        return item["nature"] or "no label"
    if CAPITAL_SPENDING.search(item["what"]):
        return "capital spending"
    return "" if effect(item) else "no label"


def _guide_words(item: dict) -> str:
    if item["of"] != "company_guide":
        return item["of"] or "no label"
    return "" if item["value"] in ("careful", "upper", "lower") else item["value"] or "no label"


_LEFT_OUT = {"seen": _seen, "special": _special, "guide_words": _guide_words}


def effect(item: dict) -> str:
    """What a ``special`` item did to the quarter's result: ``higher`` or ``lower``, "" when its labels do not say. A cost that went up made it lower."""
    if not item["line"] or not item["moved"]:
        return ""
    return "higher" if (item["moved"] == "up") != (item["line"] == "cost") else "lower"


def check(answer: dict, message: str) -> dict:
    """The items that quote management's own words, each with its speaker and ``left_out``; ``dropped`` names the others and why.
    An empty list says that the call was read and holds no such fact, as long as ``dropped`` names none of that field."""
    src, who = call_read.said(call_read.sources(message))
    out: dict = {"prompt_version": PROMPT_VERSION, **{f: [] for f in FIELDS}, "dropped": []}
    for field in FIELDS:
        for item in answer[field]:
            role, text = src.get(item["source"], ("", ""))
            if role not in SPEAKS or not call_read.quoted(item["quote"], text, whole_numbers=True):
                why = "quote not in its source" if role in SPEAKS else f"source is {role or 'unknown'}"
                out["dropped"].append({"field": field, "why": why, "source": item["source"], "quote": item["quote"]})
                continue
            more = {"effect": effect(item)} if field == "special" else {}
            out[field].append({**item, **more, "speaker": who.get(item["source"], ""), "left_out": _LEFT_OUT[field](item)})
    return out


def shown(answer: dict, field: str) -> list[dict]:
    """The items of ``field`` that count."""
    return [i for i in answer.get(field) or [] if not i.get("left_out")]
