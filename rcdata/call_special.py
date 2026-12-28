"""What lifted or lowered a quarter and does not repeat, as management told it on the call (#2719), for Earnings Radar's R8.

A refund, a settlement, sales pulled forward, a contract that ended: the next report is compared with a quarter that held it. Two
questions, both apart from ``call_read``, whose question is long already: a line more there would put all its fields up for trial again.

1. ``SYSTEM`` reads the call alone, without its release. The model says what is, also when that means the item is none (a season, a
   market, the company's own growth); :func:`check` keeps it and writes why it does not count in ``left_out``. The text asks for two more
   lists (``seen``, ``guide_words``). They missed their pass lines, so nothing of them is stored; the words stay because the
   text is used as it was tried.
2. ``LOOK_SYSTEM`` looks once more at each item that counts, with the lines around its quote: what did it move, in which quarter, why and
   which way. Alone the first question was wrong in 18 of 67 items; what both agree on (:func:`settle`) was wrong in 3 of 40 on 30 calls
   nobody had read, and held 28 of the 39 effects that readers called clear (27 Dec 2026).

**No board shows them and R8 gives them no weight** (avo, 25 Dec 2026): whether they say anything about the next report is not known, and
an answer counts for that only when it was read before it.
"""
from __future__ import annotations

import json
import re
from datetime import date

from . import call_read

PROMPT_VERSION, LOOK_VERSION = "earnings.call_third-3", "earnings.call_special-2"
QUARTERS = ("reported", "next", "last_year", "previous", "later", "year")
LINES, WAYS = ("sales", "cost", "profit"), ("up", "down")
NATURES = ("timing", "one_time", "step", "season", "market", "growth", "ordinary")
MOVES = (*LINES, "flows", "cash", "nothing")
LOOK_QUARTERS = ("reported", "next", "earlier", "later")
#: The causes that make an item one that does not repeat, then the others.
COUNTS = ("timing", "once", "ended_or_began")
CAUSES = (*COUNTS, "bought", "own_growth", "outside", "not_said")
DIRECTIONS = ("higher", "lower", "unclear")
MAX_ITEMS = 5
#: Characters of a turn on each side of an item's quote.
AROUND = 700
SPEAKS = ("management", "ir")
_LISTS = ("seen", "special", "guide_words")
_CALL = "=== CALL ==="
#: ``call_read``'s one spelling of quote marks and dashes, letter for letter, so a place in the folded text is one in the text.
_FOLD = {**call_read._FOLD, ord("\u200b"): " "}
#: Spending on plant is neither sales nor cost nor profit, though its timing is told as if it were.
_CAPITAL_SPENDING = re.compile(r"\b(capex|capital (?:spend|expend|invest)\w*|capital$|project capital|maintenance capital)", re.I)

#: The tried texts, word for word (the version lines too): another word is another trial and another version.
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

LOOK_SYSTEM = (
    "You check a list of items taken from one company's earnings call. Each item is said to be a thing that lifted or lowered the company's "
    "sales, costs or profit in ONE quarter because of timing, because it happens once, or because something ended or began. Many are, some are "
    "not. Read only the text given with each item; never use what you know about the company, and do not trust the item's own heading: the "
    "words around the quote decide. For each item first copy and describe, then label; each label says what the text says, also when that "
    "means that the item will not be used.\n"
    "The first lines name the reported quarter. \"Next quarter\" is the one that follows it.\n"
    "Answer with one JSON object only: {\"items\": [{\"id\", \"thing\", \"effect_words\", \"moves\", \"quarter\", \"cause\", \"direction\"}, ...]}, one entry "
    "for every item given, in the same order.\n"
    "thing: what it is, at most 10 words.\n"
    "effect_words: the words of the text, copied exactly, in which management says what the thing did, or will do, to the company's results; "
    "\"\" when it only tells that the thing exists, explains why a range is wide, or gives a reason for something else.\n"
    "moves: what by those words is lifted or lowered: sales, cost (any expense in the income statement, also taxes and interest), profit (a "
    "margin, EPS, EBITDA, net income, a gain or a loss), flows (fund flows, deposits, bookings, orders, backlog, assets under management), "
    "cash (cash flow, cash taxes, working capital, debt, capital spending, capital put into a project or a partner), nothing (no effect on the "
    "company's results is named). More or fewer selling or working days, a longer or shorter quarter, a holiday that moved, and own plants, "
    "ships, stores or products that stood still, came late or were missing move sales, also when no amount is told; the sentence that says so "
    "is then effect_words.\n"
    "quarter: when the thing touches the results: reported, next, earlier (last year's or an earlier quarter only, so that only the comparison "
    "is touched), later (after the next quarter, or a half-year or a year as a whole with no word on the next quarter). When the text gives a "
    "part for the reported or the next quarter, that quarter; when it speaks of both, the one the heading is about.\n"
    "cause, one of:\n"
    "  timing: the same sales, work or costs fall in another quarter (pulled forward, delayed, stock being used up or cut, revenue recognised "
    "earlier or later, a holiday that moved, more or fewer days).\n"
    "  once: it happens once or is unusual (a refund, a charge, a write-down, a settlement, severance, a gain or loss from a revaluation, a "
    "strike, a storm, an accident, an event such as a World Cup, a one-off project, a single large loss, a catch-up, a grant or support "
    "payment named as an amount of its own, accounting effects of an earlier purchase). A storm, an accident or an incident stays once when "
    "other causes are named beside it.\n"
    "  ended_or_began: a contract, licence, tax, tariff, price rule, regulation, product line or business of the company ended, was sold, was "
    "given up, or began, and that stays so.\n"
    "  bought: a business that was bought and what it adds, costs or loses.\n"
    "  own_growth: more customers, new products, new plants, investments, savings programs, debt paid back, mix.\n"
    "  outside: demand, competition, a rival's opening, exchange rates, interest rates, commodity prices, weather of the season, seasons, "
    "normal ups and downs.\n"
    "  not_said: the text gives no reason.\n"
    "direction, decided last: what it does to that quarter's sales or profit by effect_words: higher, lower, or unclear (only the mix, the "
    "range or the ups and downs change, or the text does not say which way). A cost that rises makes it lower. A refund, a credit or a cost "
    "that falls makes it higher. Sales pulled into the quarter make it higher, sales pushed out of it lower. Something that merely no longer "
    "helps is unclear.\n"
    "\n"
    "Prompt version: earnings.call_special-2.\n"
)


def build_user(message: str, quarter_end: date | None = None, released: date | None = None) -> str:
    """The first question's message from ``call_read``'s: its two header lines, the two days, and the call's turns."""
    head, _, call = message.partition(_CALL)
    return "\n".join([*head.splitlines()[:2], f"Reported quarter ended: {quarter_end or 'not given'}",
                      f"Results released: {released or 'not given'}"]) + f"\n\n{_CALL}{call}"


def _object(raw: str) -> dict:
    """The reply's JSON object, or an empty one (never raises)."""
    from .sec_locator import strip_fence
    try:
        data = json.loads(strip_fence(raw))
    except (ValueError, TypeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def parse(raw: str) -> dict | None:
    """The first reply's ``special`` list in its stored shape, or None for a reply without its three lists."""
    data, choice, text = _object(raw), call_read._choice, call_read._text
    if any(not isinstance(data.get(name), list) for name in _LISTS):
        return None
    return {"special": [
        {"what": text(i.get("what")), "when": choice(i.get("when"), QUARTERS), "line": choice(i.get("line"), LINES), "moved": choice(i.get("moved"), WAYS),
         "nature": choice(i.get("nature"), NATURES), "amount": text(i.get("amount"), 40), "unit": text(i.get("unit"), 40),
         "source": call_read._source(i.get("source")), "quote": call_read.quote_text(i.get("quote"))}
        for i in [i for i in data["special"] if isinstance(i, dict)][:MAX_ITEMS]]}


def effect(item: dict) -> str:
    """What an item did to the quarter's result: ``higher`` or ``lower``, "" when its labels do not say. A cost that went up made it lower."""
    if not item["line"] or not item["moved"]:
        return ""
    return "higher" if (item["moved"] == "up") != (item["line"] == "cost") else "lower"


def _left_out(item: dict) -> str:
    if item["when"] not in ("reported", "next"):
        return item["when"] or "no label"
    if item["nature"] not in ("timing", "one_time", "step"):
        return item["nature"] or "no label"
    if _CAPITAL_SPENDING.search(item["what"]):
        return "capital spending"
    return "" if effect(item) else "no label"


def check(answer: dict, message: str) -> dict:
    """The items that quote management's own words, each with its speaker, ``effect`` and ``left_out``; ``dropped`` names the others and why.
    An empty list with nothing dropped says that the call was read and holds no such item."""
    src, who = call_read.said(call_read.sources(message))
    out: dict = {"prompt_version": PROMPT_VERSION, "special": [], "dropped": []}
    for item in answer["special"]:
        role, text = src.get(item["source"], ("", ""))
        if role not in SPEAKS or not call_read.quoted(item["quote"], text, whole_numbers=True):
            why = "quote not in its source" if role in SPEAKS else f"source is {role or 'unknown'}"
            out["dropped"].append({"why": why, "source": item["source"], "quote": item["quote"]})
            continue
        out["special"].append({**item, "effect": effect(item), "speaker": who.get(item["source"], ""), "left_out": _left_out(item)})
    return out


def to_look_at(answer: dict) -> list[dict]:
    """The items of a checked first answer that count so far, in the order the second question numbers them."""
    return [i for i in answer.get("special") or [] if not i["left_out"]]


def _around(text: str, quote: str) -> str:
    """``text``, or of a long one the part around ``quote``, cut at the ends of sentences; all of it when the quote is not found."""
    if len(text) <= 2 * AROUND:
        return text
    low, piece = text.translate(_FOLD).lower(), max(re.split(r"\.\.\.|…", quote), key=len).strip().translate(_FOLD).lower()
    at = next((n for n in (low.find(piece[:size]) for size in (len(piece), 60, 30)) if n >= 0), None)
    if at is None:
        return text
    first, last = max(0, at - AROUND), min(len(text), at + len(quote) + AROUND)
    if first > 0 and (stop := re.search(r"(?<=[.!?]) ", text[first:at])):
        first += stop.end()
    if last < len(text):
        stops = [m.start() + 1 for m in re.finditer(r"[.!?] ", text[at:last])]
        last = at + stops[-1] if stops and stops[-1] > len(quote) else last
    return text[first:last].strip()


def build_look(answer: dict, message: str) -> str:
    """The second question's message for a checked first ``answer`` over its ``message``."""
    src, _who = call_read.said(call_read.sources(message))
    parts = [message.partition(_CALL)[0].strip()]
    for n, i in enumerate(to_look_at(answer), 1):
        parts.append(f"=== ITEM {n} ===\nHeading: {i['what']}\nQuote: {i['quote']}\nText of the turn: {_around(src[i['source']][1], i['quote'])}")
    return "\n\n".join(parts) + "\n"


#: One item as :func:`build_look` writes it.
_ASKED = re.compile(r"^=== ITEM (\d+) ===\nHeading: (.*)\nQuote: (.*)\nText of the turn: (.*)$", re.M)


def parse_look(raw: str) -> dict | None:
    """``{"items": {number: labels}}``, or None for a reply that cannot be used."""
    got, choice, text = _object(raw).get("items"), call_read._choice, call_read._text
    if not isinstance(got, list):
        return None
    return {"items": {(re.search(r"\d+", str(i.get("id"))) or [""])[0]: {
        "effect_words": call_read.quote_text(i.get("effect_words")), "moves": choice(i.get("moves"), MOVES), "quarter": choice(i.get("quarter"), LOOK_QUARTERS),
        "cause": choice(i.get("cause"), CAUSES), "direction": choice(i.get("direction"), DIRECTIONS), "thing": text(i.get("thing"))}
        for i in got if isinstance(i, dict)}}


def check_look(answer: dict, message: str) -> dict | None:
    """The labels beside the items ``message`` asked about; ``quoted`` says whether the words on the effect stand in the lines given.
    None when the reply leaves out an item or one of its labels: it is asked again, else a true one would stay hidden for good."""
    asked = _ASKED.findall(message)
    if any(not all(answer["items"].get(n, {}).get(label) for label in ("moves", "quarter", "cause", "direction")) for n, *_ in asked):
        return None
    return {"prompt_version": LOOK_VERSION, "items": [
        {"what": what, "quote": quote, **(look := answer["items"][n]),
         "quoted": bool(look["effect_words"]) and call_read.quoted(look["effect_words"], text, whole_numbers=True)} for n, what, quote, text in asked]}


def _agrees(item: dict, look: dict) -> bool:
    return (look["quoted"] and look["moves"] in LINES and look["cause"] in COUNTS and look["quarter"] == item["when"]
            and look["direction"] == item["effect"])


def settle(answer: dict, look: dict | None) -> list[dict]:
    """The items both questions agree on: they moved sales, cost or profit of that quarter that way, and do not repeat. Without a
    second look at exactly these items none stands."""
    items, looks = to_look_at(answer), (look or {}).get("items") or []
    if [(i["what"], i["quote"]) for i in items] != [(i["what"], i["quote"]) for i in looks]:
        return []
    return [i for i, seen in zip(items, looks) if _agrees(i, seen)]
