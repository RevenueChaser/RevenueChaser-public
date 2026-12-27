"""The third question on an earnings call (#2719), for Earnings Radar's R8: three facts about what comes next.

What management has already seen since the quarter ended (``so_far``), what lifted or lowered the quarter and does not repeat
(``not_repeating``), and whether it calls its guide careful (``guide_caution``). They are asked apart from ``call_read``, whose
question is long already: a line more there would put all its other fields up for trial again. The call is read alone, without its
release, and each fact is kept only with management's own words. **No board shows them and R8 gives them no weight** (avo, 25 Dec
2026): whether they say anything about the next report is not known, and an answer counts for that only when it was read before it.
"""
from __future__ import annotations

import json
from datetime import date

from . import call_read

PROMPT_VERSION = "earnings.call_third-1"
NOT_STATED = "not_stated"
SEEN = ("better", "same", "worse", "mixed", "no_direction", NOT_STATED)
AGAINST = ("reported_quarter", "last_year", "own_plan", "not_said")
QUARTERS, EFFECTS, KINDS = ("reported", "next"), ("higher", "lower"), ("timing", "one_time", "step")
CAUTION = ("careful", "upper", "lower", NOT_STATED)
MAX_ITEMS = 3
_CALL = "=== CALL ==="
_SPEAKS = ("management", "ir")

SYSTEM = (
    "You read one company's earnings call for three facts that a holder of the stock wants before the company's NEXT earnings release. Read only the "
    "text you are given; never use what you know about the company. [T<n>] is a turn of the call, with its role in brackets (operator, ir, "
    "management, analyst) and the speaker. The first lines say when the reported quarter ended and when the call was held; when they are missing, "
    "take both from the call's own words.\n"
    "Only management's own words count (management and ir turns). An analyst's words are never a fact; they only show where to look. Most calls state "
    "none or one of the three: \"not_stated\" and an empty list are full answers and no fault. Every fact names its source (\"T12\") and a quote: words "
    "copied EXACTLY from that one turn, at most 300 characters, containing every number of the item. Never compute or compare figures yourself, never "
    "guess the next quarter or the share price, never compare with another call. Answer with one JSON object only: {\"notes\": {...}, \"so_far\": {...}, "
    "\"not_repeating\": [...], \"guide_caution\": {...}}.\n"
    "notes, written first, at most 30 words each, with turn numbers, \"nothing said\" when there is nothing: {after_quarter: what management says it "
    "HAS ALREADY SEEN since the quarter ended; timing: what it says was pulled forward, delayed, one-time, ended or will not repeat; guide_words: "
    "what it says of how carefully its guide is set}.\n"
    "so_far: {seen, when_words, against, value, figure, unit, source, quote}: what management has ALREADY SEEN of sales, orders, bookings, "
    "deliveries, volumes, prices, demand or book value in the days AFTER the reported quarter ended.\n"
    "  seen: the thing seen, at most 15 words, only from the quote.\n"
    "  when_words: the words of the quote, copied, that show it lies after the quarter's end: a later month by name (\"in October\"), \"quarter to "
    "date\", \"so far in Q4\", \"since quarter end\", \"as of today\", \"the latest four-week data\", \"has carried into the fourth quarter\". \"\" when there are "
    "none: then value is not_stated.\n"
    "  against: what management itself compares it with: reported_quarter, last_year, own_plan, or not_said.\n"
    "  value, decided last, one of:\n"
    "  better, same, worse: management itself says it runs above, like or below what it is compared with (\"a record\", \"recovered\", \"better than we "
    "assumed\" are better; \"looked similar\", \"has continued\" are same; \"slowdown\", \"softer\", \"has accelerated\" for a decline are worse).\n"
    "  mixed: one main part better and another worse.\n"
    "  no_direction: it gives a figure or fact for those days and does not say how it stands against anything.\n"
    "  not_stated: management says nothing it has seen after the quarter's end.\n"
    "  figure, unit: the one number of the quote, as written, or null.\n"
    "  Not so_far: what management EXPECTS or guides for the next quarter (\"we expect a higher Q4\"); how the months INSIDE the reported quarter went "
    "(\"improved each month during the quarter\"); a year-to-date figure; an order, contract, launch, financing, buyback or dividend after the "
    "quarter's end; a market price, rate or index with nothing on the company's own business; the size of a backlog or how far ahead it is booked; "
    "what is only counted on the quarter's last day.\n"
    "  When management tells several such things, take the one that covers most of the company's sales; a part that goes the other way makes it mixed "
    "only when it is a main part.\n"
    "not_repeating: list, at most 3, the largest first: what management itself says made the REPORTED quarter's sales or profit higher or lower than "
    "the business runs, or will for certain make the NEXT quarter higher or lower, because of timing or of a thing that does not repeat: {what (at "
    "most 15 words, only from the quote), quarter, effect, kind, amount, unit, source, quote}.\n"
    "  quarter: reported (it is in the quarter just reported) or next (management says it will fall in the coming quarter).\n"
    "  effect: higher or lower: what it did, or will do, to that quarter's sales or profit.\n"
    "  kind, decided last: timing (the same sales, orders, shipments or costs fall in another quarter than usual: pulled forward, delayed, shipped "
    "early, bought ahead of a price rise, a holiday or Easter that moved, fewer or more selling days); one_time (it happens once: a gain, refund, "
    "credit, catch-up adjustment, tax item, insurance payment, charge, strike, storm, outage); step (something ended or started and stays so; when it "
    "was still in the reported quarter and is gone in the next, write reported and higher: a contract, a licence, a customer programme, a minimum "
    "payment, a tax rate).\n"
    "  amount, unit: as the quote writes it, or null.\n"
    "  Not an item: what the company's adjusted figures leave out anyway (restructuring, integration, impairment, amortization, stock pay); a "
    "one-time thing in last year's or in the PREVIOUS quarter that only explains the comparison; a season or a planned maintenance that comes every "
    "year; exchange rates, commodity prices and selling prices that follow costs with a delay; the company's own savings program; a \"timing\" that "
    "management names as one of several causes without saying which quarter gains or loses; capital spending, cash, working capital or debt that "
    "moved; an analyst's guess that management does not confirm; anything later than the next quarter.\n"
    "guide_caution: {words, value, source, quote}: how management itself says its guide, outlook or plan for the next quarter or the year is set.\n"
    "  words: the words of the quote, copied, that say it (\"\" when there are none: then value is not_stated).\n"
    "  value, decided last: careful (management calls it prudent, conservative, measured or cautious, or says it assumes no improvement, or leaves a "
    "likely gain out: \"we have not built in any improvement\", \"a touch of conservatism\"); upper (it expects to end in the upper half or at the top of "
    "its range, now points a range to its top, or names upside to its guide); lower (it expects the lower half or the bottom of its range, or now "
    "points it there); not_stated (it says none of this, or gives no guide). careful wins over upper; when two figures point to different ends, take "
    "the profit one.\n"
    "  Not guide_caution: care about the balance sheet, capital, hiring, hedging, credit or dividends; a long-term target or a market forecast; a "
    "guide for one cost, tax, lease or unit-cost line; \"at least 5%\" without a word on how it is set; an assumption that things stay as they are, "
    "unless management calls it careful; an analyst who calls the guide conservative when management does not agree."
)


def build_user(message: str, quarter_end: date | None = None, released: date | None = None) -> str:
    """The third question's message from the first one's: its two header lines, the two days, and the call's turns."""
    head, _, call = message.partition(_CALL)
    return "\n".join([*head.splitlines()[:2], f"Reported quarter ended: {quarter_end or 'not given'}",
                      f"Results released: {released or 'not given'}"]) + f"\n\n{_CALL}{call}"


def parse(raw: str) -> dict | None:
    """The reply's three fields in their stored shape, or None for a reply that cannot be used (never raises)."""
    from .sec_locator import strip_fence
    try:
        data = json.loads(strip_fence(raw))
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    seen, items, care = (data.get(k) for k in ("so_far", "not_repeating", "guide_caution"))
    if not isinstance(seen, dict) or not isinstance(items, list) or not isinstance(care, dict):
        return None
    choice, text = call_read._choice, call_read._text
    out = {"so_far": {"value": choice(seen.get("value"), SEEN), "seen": text(seen.get("seen")), "when_words": text(seen.get("when_words")),
                      "against": choice(seen.get("against"), AGAINST), **_figure(seen, "figure"), **_said(seen)},
           "not_repeating": [{"what": text(i.get("what")), "quarter": choice(i.get("quarter"), QUARTERS), "effect": choice(i.get("effect"), EFFECTS),
                              "kind": choice(i.get("kind"), KINDS), **_figure(i, "amount"), **_said(i)} for i in items[:MAX_ITEMS] if isinstance(i, dict)],
           "guide_caution": {"value": choice(care.get("value"), CAUTION), "words": text(care.get("words")), **_said(care)}}
    return out if out["so_far"]["value"] and out["guide_caution"]["value"] else None


def _said(item: dict) -> dict:
    return {"source": call_read._source(item.get("source")), "quote": call_read.quote_text(item.get("quote"))}


def _figure(item: dict, key: str) -> dict:
    """The one number and its unit; a number written as text counts when it is nothing else ("4.1", "50,000")."""
    value = item.get(key)
    if isinstance(value, str):
        try:
            value = float(value.replace(",", ""))
        except ValueError:
            value = None
    value = call_read._num(value)
    return {key: None if value is False else value, "unit": call_read._text(item.get("unit"), 40)}


def _why_not(item: dict, src: dict[str, tuple[str, str]]) -> str:
    """Why ``item`` is not management's own words, or ""."""
    role, text = src.get(item["source"], ("", ""))
    if role not in _SPEAKS:
        return f"source is {role or 'unknown'}"
    return "" if call_read.quoted(item["quote"], text, whole_numbers=True) else "quote not in its source"


def _plain(item: dict, key: str) -> dict:
    """``item`` without its number when the quote does not hold it: the fact stands without it."""
    return item if call_read.numbers_written([item[key]], item["quote"], item["unit"]) else {**item, key: None, "unit": ""}


def check(answer: dict, message: str) -> dict:
    """What the call's text supports. A fact without management's words leaves ``value`` "" (nothing known), never
    :data:`NOT_STATED`, which says that the call was read and management told nothing; ``dropped`` names each and why."""
    src, who = call_read.said(call_read.sources(message))
    dropped: list[dict] = []

    def held(field: str, item: dict, words: str = "") -> bool:
        why = _why_not(item, src)
        if not why and words and not call_read.quoted(item[words], item["quote"]):
            why = f"{words} not in the quote"
        if why:
            dropped.append({"field": field, "why": why, "source": item["source"], "quote": item["quote"]})
        return not why

    def single(field: str, words: str) -> dict:
        item = answer[field]
        if item["value"] == NOT_STATED or not item[words]:
            return {"value": NOT_STATED}
        return {**item, "speaker": who.get(item["source"], "")} if held(field, item, words) else {"value": ""}

    seen = single("so_far", "when_words")
    items = [{**_plain(i, "amount"), "speaker": who.get(i["source"], "")} for i in answer["not_repeating"]
             if i["quarter"] and i["effect"] and i["kind"] and held("not_repeating", i)]
    return {"prompt_version": PROMPT_VERSION, "so_far": _plain(seen, "figure") if "figure" in seen else seen, "not_repeating": items,
            "guide_caution": single("guide_caution", "words"), "dropped": dropped}
