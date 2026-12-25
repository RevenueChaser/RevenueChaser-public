"""The question ``earnings.against`` (#1932): only the evidence against the quarter, each item quoted and checked.

**Why.** The TradingAgents review of 7 Dec 2026 (claude-coordinator
``repos/revenuechaser/_V2plan/inspiration/tradingagents/2026-12-07_1810_tradingagents-review.md`` §4): its bear
researcher is asked for the case against on its own, so the weak points are not averaged away by a reader that also
looks for the good news. Here that is a second read of the same call and release ``earnings.call`` reads
(:mod:`rcdata.call_read` builds the message), never a vote and never a score: a list of quoted items, each kept only
when the text supports it.

**Nothing is taken on trust** (:func:`check`). An item is kept only when its ``quote`` is in the source it names,
the source is the release, management, IR or an analyst (an operator turn is not evidence), and a ``value`` it
carries is written in that quote. A failed item is dropped with its reason, never repaired.

**Not shown before the audit.** Like ``earnings.call`` (#1915): a board shows it only for a prompt version whose
30-call audit passed (``module_news.call_card.AUDITED_AGAINST``).
"""
from __future__ import annotations

import json
import re

from . import call_read as cr

#: ``-1``: the first prompt (#1932). ``-2``: its 30-call audit (7 Dec 2026, seed 1915, 355 items) failed on 11
#: ranges kept as one point and 16 % wrong labels, so a range keeps its top (``value_high``), a ``miss`` must quote
#: its comparison, and the prompt names what is not against the quarter. ``-3``: the -2 audit (273 items) had the
#: numbers right but 22 % wrong labels, so a point carries only its quote's numbers, the role fits the kind
#: (an analyst turn is a pushback and only it), a reaffirmed outlook is no cut, and a compared decline is a miss.
#: ``-4`` (#2889, the audit of 25 Dec 2026): 33 to 42 % of the pushbacks were plain questions, so a pushback names the
#: analyst's own words of doubt (``challenge``), and a question alone is no item.
PROMPT_VERSION = "earnings.against-4"

#: The most checked items one answer keeps, in the order the model gave them.
MAX_ITEMS = cr.MAX_ITEMS

#: What an item is: a result below its comparison, a guide cut or a weak outlook, a risk management names, an
#: analyst's challenge, a one-off that flatters the quarter, or anything else against it.
KINDS = ("miss", "guide_cut", "risk", "pushback", "flattering_one_off", "other")

#: The roles a source may have. An operator turn only runs the call.
ROLES = ("release", "management", "ir", "analyst")

SYSTEM = (
    "You read one company's earnings call and its earnings release and list ONLY the evidence against the quarter: "
    "what is weak, missed, cut, at risk or challenged. Return ONE JSON object {\"against\": [items]}.\n"
    "Read only the text you are given; never use what you know about the company. Every source is numbered: [R<n>] "
    "is a paragraph of the release, [T<n>] a turn of the call, with its role in brackets (operator, ir, management, "
    "analyst) and the speaker.\n"
    "Each item: {kind, point, source, quote, challenge, value, value_high, unit}. kind is one of miss (a reported result below "
    "what it is compared with: prior year, prior quarter, guidance or consensus; the quote must name that "
    "comparison), guide_cut (an outlook lower than before; a reaffirmed or unchanged outlook is never a cut), risk "
    "(a future risk or headwind management names, not a reported result), pushback (an analyst SAYS that a result, "
    "the outlook or an answer is weak, disappointing, inconsistent or hard to believe; only an analyst turn can be "
    "pushback, and an analyst turn is never another kind), flattering_one_off (a one-time GAIN that lifts "
    "this quarter's result), other. A reported result that is down, lower or worse than a prior period is a miss, "
    "never risk or other. point is your one line, at most 200 characters, built only from its quote: no number, "
    "fact or comparison from another source. source names ONE source (\"R3\" or \"T12\"); quote is words copied "
    "EXACTLY from it, at "
    "most 300 characters. value is a number written in the quote, as written (no sign the quote does not write), "
    "or null; when the quote gives a range, value is its low end and value_high its top, else value_high is null; "
    "unit as the quote gives it. An operator turn is never a source.\n"
    "challenge is for pushback only, else \"\": the analyst's own words of doubt or criticism, copied EXACTLY from the "
    "quote, such as \"that looks light against your peers\". A question is not a challenge. An analyst who only asks for "
    "a number, an update, a cause, an outlook or more detail gives NO item, also on a weak subject (\"how should we "
    "think about margins\", \"any update on the lawsuit\", \"what drove the decline\"). When no words of doubt can be "
    "copied, leave the item out.\n"
    "NOT against the quarter, so never an item: a loss or cost that improved on its comparison; a prior-year item; "
    "a plan, pipeline, renewal, investment or milestone management expects or reaffirms; hiring or spending plans; a "
    "neutral deal term, tax rate or accounting note; a seasonal pattern or lumpiness management calls normal; a flat "
    "or growing result; a positive line made negative with words like only or just. A bare loss with no comparison "
    "is not a miss.\n"
    "Never compute, convert or estimate a number; never write a figure from memory. Never give a score, a rating, a "
    "verdict or a balance of good against bad: only the items against. When the text has nothing against the "
    "quarter, return {\"against\": []}.\n"
    "Return JSON only."
)

#: A one-off that cost the quarter, and words that make one a gain (#2266 LA3-F5, #2328 LA3-D11: WOR's "onetime
#: pretax purchase accounting charge" was kept as flattering in -1). A cost cut, made negative, shifted or deferred
#: is a gain (ABNB, LOT, OXM in -1). A gain named without one of these words beside a charge is dropped too; the
#: stored -3 answers lose none of theirs (measured 17 Dec: 0 of 13).
_CHARGE = re.compile(r"\b(?:charges?|impairments?|write-?(?:downs?|offs?)|loss(?:es)?|expenses?|costs?)\b",
                     re.IGNORECASE)
_GAIN = re.compile(r"\b(?:gains?|benefit\w*|refunds?|reversals?|recover\w*|credits?|favou?rabl\w*|savings?|"
                   r"income|reduc\w*|lower\w*|negative|shift\w*|defer\w*|releas\w*|proceeds|offset\w*|rebates?)\b",
                   re.IGNORECASE)
#: A reaffirmed or unchanged outlook (the -2 audit's HEI "not a cut" items).
_REAFFIRM = re.compile(r"\b(?:reaffirm\w*|reiterat\w*|unchanged|maintain\w*)\b", re.IGNORECASE)
#: A reported result that went down (#2359): with a comparison and no future marker it is a miss, never a risk.
_DECLINE = re.compile(r"\b(?:declin\w*|decreas\w*|down|fell|fall\w*|lower|drop\w*|shrank|contract(?:ed|ing|ion)|"
                      r"reduc\w*|weak\w*)\b", re.IGNORECASE)
#: What makes a decline a risk ahead rather than a result: a word about the future.
_FUTURE = re.compile(r"(?:\b(?:expect\w*|will|would|should|likely|going to|anticipat\w*|could|may|might|outlook|"
                     r"guid\w*|forecast\w*|next|coming|ahead|remain\w*|continu\w*|going forward)|['\u2019]ll)\b", re.IGNORECASE)
#: The comparisons that make a decline a reported result: a prior period, not "versus the dollar" (review 17 Dec).
_PERIOD_COMPARED = re.compile(r"year[- ](?:over|on)[- ]year|\by/?o/?y\b|sequential|quarter[- ]over[- ]quarter|"
                              r"prior[- ](?:year|quarter|period)|last (?:year|quarter)|same (?:quarter|period)|"
                              r"a (?:year|quarter) ago|(?:compared|versus|vs\.?)\s+(?:(?:to|with)\s+)?(?:the\s+)?"
                              r"(?:(?:fiscal\s+)?(?:19|20)\d{2}|prior|last|year[- ]ago|same)", re.IGNORECASE)
#: Words that make two amounts a span even behind "from" or a change verb ("anywhere from $50 to $70 million").
_SPAN = re.compile(r"\b(?:anywhere|somewhere|between|range[sd]?|ranging)\b", re.IGNORECASE)
#: How a plain question starts: such words are no doubt of the analyst's own (#2889).
_ASKS = re.compile(r"\W*(?:and |so |just |then )*(?:how|what|when|where|which|who|why|whether|if|any|can|could|would|will|"
                   r"should|do|does|did|is|are|was|were|has|have)\b", re.IGNORECASE)
#: Period and year labels a point may name without its quote writing them ("Q3", "FY2026", "2026").
_PERIOD = re.compile(r"\b(?:[QH][1-4]|FY\s?\d{2,4}|CY\s?\d{2,4}|(?:19|20)\d{2})\b", re.IGNORECASE)


def system_prompt() -> str:
    return f"{SYSTEM}\n\nPrompt version: {PROMPT_VERSION}."


def _shape(item) -> tuple[dict | None, str]:
    if not isinstance(item, dict):
        return None, "not an object"
    kind = cr._choice(item.get("kind"), KINDS)
    if not kind:
        return None, "unknown kind"
    value = cr._num(item.get("value"))
    if value is False:
        return None, "a number is not a number"
    high = cr._num(item.get("value_high"))
    if high is False:
        return None, "a number is not a number"
    out = {"kind": kind, "point": cr._text(item.get("point"), 200), "source": cr._source(item.get("source")),
           "quote": cr.quote_text(item.get("quote")), "challenge": cr.quote_text(item.get("challenge")),
           "value": value, "value_high": high,
           "unit": cr._text(item.get("unit"), 40)}
    if not out["source"] or not out["quote"]:
        return None, "no source or quote"
    return out, ""


def parse(raw) -> dict | None:
    """The reply in its stored shape, or None when it cannot be used (never raises). Only the shape is checked
    here; whether the quotes are in the text is :func:`check`'s."""
    if isinstance(raw, str):
        from .sec_locator import strip_fence  # here, as call_read does
        raw = strip_fence(raw)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("against", []), list) or "against" not in data:
        return None
    out: dict = {"prompt_version": PROMPT_VERSION, "against": [], "dropped": []}
    for i, item in enumerate(data["against"]):
        shaped, why = _shape(item)
        if shaped is None:
            out["dropped"].append({"field": "against", "index": i, "why": why})
        else:
            out["against"].append(shaped)
    return out


#: What may stand just before a "<number> to <number>" that is a move, not a range: "by $7 million to $17.7
#: million", "from $105 million to", or a past change verb, "increased $20 million to $125 million". Only ever
#: before a second amount in dollars, joined by "to", in a quote that names nothing ahead.
_TO = re.compile(r"\bto\s*\$?\d$", re.IGNORECASE)
_MOVE_BY = re.compile(r"\b(?:by|from)\s*\$?\s*$", re.IGNORECASE)
_MOVE_VERB = re.compile(r"\b(?:increased|decreased|rose|fell|grew|declined|dropped|climbed|jumped|improved|"
                        r"slipped|gained|lost)\s*\$?\s*$", re.IGNORECASE)


def _a_range(quote: str) -> bool:
    """Whether ``quote`` gives a range (``call_read``'s pattern), leaving out the result-and-its-change shapes the
    pattern also hits (#2266 LA3-F2, LA4-M1, LA3-D10: HOFT dropped 11 and kept 1): a percent move to a money level
    ("fell 3% to $1.2 billion"), a "by" or "from" amount, and a change verb before two amounts. Hits may overlap:
    "from $9 billion to $7 billion to $8 billion" holds the range "$7 billion to $8"."""
    ahead, at = _FUTURE.search(quote), 0
    while m := cr._RANGE.search(quote, at):
        at = m.start() + 1
        hit, before = m.group(0), quote[:m.start()]
        if before and (before[-1].isdigit() or before[-1] in ".,"):
            continue                                    # a hit inside a number the scan already judged
        if not hit[:1].isdigit():
            return True                                 # "plus or minus", "±", "mid- to high-": a range
        if not hit.rstrip("0123456789").endswith("$"):
            return True                                 # "5 to 7%", "by 5 to 7%": a range, whatever stands before
        if ahead or not _TO.search(hit) or _SPAN.search(before[-40:]):
            return True                                 # "expect ... by $50 million to $70 million", "$20-$25"
        if "%" in hit or "percent" in hit.lower() or _MOVE_BY.search(before) or _MOVE_VERB.search(before):
            continue                                    # a move to a dollar level
        return True
    return False


def _why_not(item: dict, src: dict[str, tuple[str, str]]) -> str:
    s = src.get(item["source"])
    if s is None:
        return "unknown source"
    if s[0] not in ROLES:
        return f"source is {s[0]}"
    if not cr.quoted(item["quote"], s[1], whole_numbers=True):
        return "quote not in its source"
    if not cr.numbers_written([item.get("value"), item.get("value_high")], item["quote"]):
        return "a number is not in the quote"
    if item.get("value") is not None and item.get("value_high") in (None, item.get("value")) \
            and _a_range(item["quote"]):
        return "range kept as one point"
    if item["kind"] == "miss" and not cr._COMPARED.search(item["quote"]):
        return "miss with no comparison in the quote"
    if (s[0] == "analyst") != (item["kind"] == "pushback"):
        return "an analyst's turn is a pushback" if s[0] == "analyst" else "a pushback is an analyst's turn"
    quote = item["quote"]
    if item["kind"] == "pushback":
        words = item.get("challenge") or ""
        if len(words.split()) < 2 or not cr.quoted(words, quote):
            return "a pushback without the analyst's words of doubt"
        if _ASKS.match(words):
            return "a question is not a pushback"
    # Both comparisons: the miss rule reads ``cr._COMPARED``, so a decline it would refuse as a miss stays a risk.
    if item["kind"] in ("risk", "other") and _DECLINE.search(quote) and _PERIOD_COMPARED.search(quote) \
            and cr._COMPARED.search(quote) and not _FUTURE.search(quote):
        return "a compared decline is a miss"       # the prompt's rule, now checked (#2359, LA3-F1)
    if item["kind"] == "flattering_one_off" and _CHARGE.search(quote) and not _GAIN.search(quote):
        return "a charge is not a one-off gain"
    if item["kind"] == "guide_cut" and _REAFFIRM.search(item["quote"]):
        return "a reaffirmed outlook is not a cut"
    if not cr.numbers_written(cr.numbers_in(_PERIOD.sub(" ", item.get("point") or "")), item["quote"]):
        return "a number in the point is not in the quote"
    return ""


def check(answer: dict | None, message: str) -> dict | None:
    """``answer`` (:func:`parse`'s) with every item the text does not support moved to ``dropped``; ``checked``
    counts what was kept and dropped."""
    if answer is None:
        return None
    src = cr.sources(message)
    dropped = list(answer.get("dropped") or [])
    kept = []
    for i, item in enumerate(answer.get("against") or []):
        why = _why_not(item, src)
        if why or len(kept) >= MAX_ITEMS:      # cut, but named, so a stored answer shows what the cap left out (#2360)
            dropped.append({"field": "against", "index": i, "why": why or cr.OVER})
        else:
            kept.append({**item, "from": "release" if item["source"].startswith("R") else "call"})
    capped = sum(1 for d in dropped if d.get("why") == cr.OVER)
    return {**answer, "against": kept, "dropped": dropped,
            # ``dropped`` is what the text did not support (the card says so); the cap's cut is ``capped`` (#2360)
            "checked": {"kept": len(kept), "dropped": len(dropped) - capped, "capped": capped,
                        "release": any(k.startswith("R") for k in src), "rules": cr.CHECK_VERSION}}
