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
#: its comparison, and the prompt names what is not against the quarter.
PROMPT_VERSION = "earnings.against-2"

#: The most items one answer keeps, in the order the model gave them.
MAX_ITEMS = 12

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
    "Each item: {kind, point, source, quote, value, value_high, unit}. kind is one of miss (a reported result below "
    "what it is compared with: prior year, prior quarter, guidance or consensus; the quote must name that "
    "comparison), guide_cut (a lower or softer outlook), risk (a risk or headwind management names), pushback (an "
    "analyst's challenge), flattering_one_off (a one-time GAIN that lifts this quarter's result), other. A result "
    "worse than the prior year is a miss, not a risk. point is your one line, at most 200 characters, and says only "
    "what the quote says. source names ONE source (\"R3\" or \"T12\"); quote is words copied EXACTLY from it, at "
    "most 300 characters. value is a number written in the quote, as written (no sign the quote does not write), "
    "or null; when the quote gives a range, value is its low end and value_high its top, else value_high is null; "
    "unit as the quote gives it. An operator turn is never a source.\n"
    "NOT against the quarter, so never an item: a loss or cost that improved on its comparison; a prior-year item; "
    "a plan, pipeline, renewal or milestone management expects; a neutral deal term, accounting note or seasonal "
    "pattern management calls normal; a positive line made negative with words like only or just. A bare loss with "
    "no comparison is not a miss.\n"
    "Never compute, convert or estimate a number; never write a figure from memory. Never give a score, a rating, a "
    "verdict or a balance of good against bad: only the items against. When the text has nothing against the "
    "quarter, return {\"against\": []}.\n"
    "Return JSON only."
)

_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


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
           "quote": cr._text(item.get("quote")), "value": value, "value_high": high,
           "unit": cr._text(item.get("unit"), 40)}
    if not out["source"] or not out["quote"]:
        return None, "no source or quote"
    return out, ""


def parse(raw) -> dict | None:
    """The reply in its stored shape, or None when it cannot be used (never raises). Only the shape is checked
    here; whether the quotes are in the text is :func:`check`'s."""
    if isinstance(raw, str):
        raw = _FENCE.sub("", raw.strip())
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("against", []), list) or "against" not in data:
        return None
    out: dict = {"prompt_version": PROMPT_VERSION, "against": [], "dropped": []}
    for i, item in enumerate(data["against"][:MAX_ITEMS]):
        shaped, why = _shape(item)
        if shaped is None:
            out["dropped"].append({"field": "against", "index": i, "why": why})
        else:
            out["against"].append(shaped)
    return out


def _why_not(item: dict, src: dict[str, tuple[str, str]]) -> str:
    s = src.get(item["source"])
    if s is None:
        return "unknown source"
    if s[0] not in ROLES:
        return f"source is {s[0]}"
    if not cr.quoted(item["quote"], s[1]):
        return "quote not in its source"
    if not cr.numbers_written([item.get("value"), item.get("value_high")], item["quote"]):
        return "a number is not in the quote"
    # shortcut: call_read's range pattern also hits "fell 3% to $1.2 billion", so such an item is dropped too;
    # narrow the pattern if the audit shows many lost this way.
    if item.get("value") is not None and item.get("value_high") in (None, item.get("value")) \
            and cr._RANGE.search(item["quote"]):
        return "range kept as one point"
    if item["kind"] == "miss" and not cr._COMPARED.search(item["quote"]):
        return "miss with no comparison in the quote"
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
        if why:
            dropped.append({"field": "against", "index": i, "why": why})
        else:
            kept.append({**item, "from": "release" if item["source"].startswith("R") else "call"})
    return {**answer, "against": kept, "dropped": dropped,
            "checked": {"kept": len(kept), "dropped": len(dropped), "release": any(k.startswith("R") for k in src)}}
