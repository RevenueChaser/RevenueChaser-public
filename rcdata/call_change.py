"""Two calls in a row (#2719): did what management said in the last call come true, is what it called passing there again, and did
an analyst have to ask the same question again.

avo, 27 Dec 2026 (translated): "can we look at the difference between two quarters?" One message holds both calls, OLD (the quarter
before) and NEW (the newest). As in :mod:`rcdata.call_third` the model says what is and code says what counts: every item is
kept with both quotes, and ``left_out`` names why it does not count. How a guide moved between two calls is not asked here: code reads it off
the stored answers to each call. **No board shows them and R8 gives them no weight** until avo says so.
"""
from __future__ import annotations

import re

from . import call_read, call_third

PROMPT_VERSION = "earnings.call_change-3"
FIELDS = ("held", "again", "asked")
ABOUT = ("figure", "date", "other")
OUTCOMES = ("worse", "later", "given_up", "met", "better", "on_way", "not_told")
NOW = ("there_again", "worse", "turned", "gone", "not_told")
ANSWERS = ("answered", "still_open")
MAX_ITEMS = {"held": 6, "again": 5, "asked": 2}
#: The two calls of one message; a pair longer than this is not asked (the longest of 58 pairs was 153,000).
MAX_CHARS = 2 * call_read.MAX_CHARS
_CALL, _OLD, _NEW = "=== CALL ===", "=== OLD ===", "=== NEW ==="
_TURN = re.compile(r"^\[T(\d+)\]", re.M)
_SOURCE = re.compile(r"^([ON])(\d{1,4})$")
#: The words that call a thing passing. "Hard to predict" and "strong activation" do not.
_PASSING = re.compile(
    r"\b(one[- ]time|non-?recurring|transi\w+|temporar\w+|timing|pull\w*|revers\w+|short[- ]term|will go away|back online|unusual\w*|isolated|"
    r"discrete|unwind\w*|noise|write-?down|delay\w*|push\w*|shift\w*|not (?:expected to )?(?:repeat|recur))\b", re.I)
#: A year or a quarter is no figure.
_PERIOD = re.compile(r"\b(q[1-4]|[1-4]q|h[12]|[12]h|(?:fy|fiscal )?'?(?:20)?2\d)\b", re.I)
_END_OF_RANGE = re.compile(r"\b(lower|low|high|upper|top|bottom|mid\w*)\b", re.I)

#: The tried text, word for word (the version line too): another word is another trial and another version.
SYSTEM = (
    "You compare two earnings calls of one company that follow each other: OLD (the quarter before) and NEW (the newest). Read only the text "
    "you are given; never use what you know about the company. [O<n>] is a turn of OLD, [N<n>] a turn of NEW, each with its role in brackets "
    "(operator, ir, management, analyst) and the speaker. The transcripts are typed by a machine: a name spelled two ways is one thing, and a "
    "figure that differs while management calls it unchanged is a typing error, no finding.\n"
    "You look for three things: whether what management said in OLD came true in NEW, whether what it called passing is there again, and "
    "whether an analyst had to ask the same question again. A different tone is no finding. Empty lists are a full answer and no fault. Quotes "
    "are words copied EXACTLY from the one turn named, at most 200 characters; OLD's from OLD, NEW's from NEW. Never guess the next quarter or "
    "the share price. First write what the texts say, then sort with the labels: each label says what IS, also when that means the item will "
    "not be used. Answer with one JSON object only: {\"notes\": {...}, \"held\": [...], \"again\": [...], \"asked\": [...]}.\n"
    "notes, written first, at most 60 words each, with turn numbers, \"nothing said\" when there is nothing: {told: every thing management in "
    "OLD, in its speech AND in its answers, said would happen in the next quarter or two or by a date; missed: which of these NEW reports as "
    "weaker, later or dropped; passing: what OLD called one-time, temporary, transitional or timing}.\n"
    "held: list, at most 6, what went worse, later or was given up first: {what (at most 12 words), about, period (the quarter or date OLD "
    "spoke of), old_source, old_quote, told (the figure, the time or the direction OLD gave, in at most 8 words), new_source, new_quote, came "
    "(what NEW gives for that very thing and period, in at most 8 words), same, outcome}.\n"
    "  Take a statement only when OLD named a thing of the company AND a figure, a time or a way it goes (\"flattish in Q3 but upside in Q4\", "
    "\"back online within this quarter\", \"breakeven in the fourth quarter\"). \"We expect progress to continue\" and \"a breakout year\" can not be "
    "checked and are no item.\n"
    "  told and came are written before the labels. came is about the same line and the same period as told: a year-over-year change does not "
    "answer a figure told in dollars, one quarter does not answer the whole year, a guide for the next quarter does not answer the quarter "
    "before it.\n"
    "  about: figure (a result, a cost, a margin, a volume, a price or a guide), date (a start, an approval, a closing, a report, a contract), "
    "other.\n"
    "  same: yes (same line, same period, told and came can be laid side by side), no (anything else; say it openly, the item is then not used).\n"
    "  outcome, decided last, by laying came beside told, one of:\n"
    "  worse: came lies outside what was told, on the bad side: below the range or the direction told for sales, profit, volume or price, "
    "above it for a cost or a debt; or NEW now points to the lower part of a range that OLD gave whole. A cost inside or below what was told "
    "is not worse.\n"
    "  later: came is a later time than the LAST time OLD allowed (\"third or fourth quarter\" and now \"fourth quarter\" is on_way, not later).\n"
    "  given_up: NEW says that it will not be done, or takes the time or the target away.\n"
    "  met: it happened as told, or lies within the range told.\n"
    "  better: clearly more, or earlier, than told.\n"
    "  on_way: its time has not come yet and NEW keeps to it.\n"
    "  not_told: NEW does not speak of it; new_source, new_quote and came are \"\".\n"
    "again: list, at most 5: what management in OLD itself called passing and what lifted or lowered OLD's sales, costs or profit: {what (at "
    "most 12 words), passing_words (the words of OLD's quote, copied, that call it one-time, nonrecurring, transient, temporary, transitional, "
    "a matter of timing, or say that it will reverse or end soon), effect (helped or hurt: what it did to OLD's quarter), old_source, "
    "old_quote, new_source, new_quote, new_effect, same, now}.\n"
    "  Without such words in OLD's quote it is no item. No season, no yearly event, no planned maintenance, no exchange rate, no comparison "
    "with last year, nothing that touches only cash, debt or capital spending, nothing that OLD itself said would go on or come in the next "
    "quarter.\n"
    "  new_effect: helped, hurt or none: what the thing did to NEW's quarter by NEW's quote.\n"
    "  same: yes (NEW's quote names the very same cause: the same plant, storm, customer, charge or delay), no (another charge, another "
    "shipment, another quarter's timing, or the quote does not name it).\n"
    "  now, decided last: there_again (NEW's quarter has it too, with the same effect), worse (NEW's quarter has it, larger, with the same "
    "effect), turned (the same thing now works the other way), gone (NEW says that it is over or has reversed), not_told (NEW does not speak "
    "of it; new_source and new_quote are \"\").\n"
    "asked: list, at most 2: the same question asked by an analyst in OLD and again by an analyst in NEW, because OLD's answer had not given "
    "the time, the size or the reason asked for: {topic (at most 12 words), old_source, old_quote (the analyst's words in OLD), new_source, "
    "new_quote (the analyst's words in NEW), answer_source, answer_quote (management's answer in NEW), now}.\n"
    "  Both quotes are ANALYSTS' words and ask the same thing of the same subject; a question on the guide in general, or on another quarter's "
    "figure, is not the same question. Most pairs of calls have none.\n"
    "  now, decided last: answered (NEW gives what was asked), still_open (it does not).\n"
    "\n"
    "Prompt version: earnings.call_change-3 (draft).\n"
)


def build_user(old: str, new: str) -> str:
    """The message from the two calls' own ones (``call_read.build_user``), their turns tagged [O<n>] and [N<n>]."""
    def part(message: str, letter: str) -> tuple[str, str]:
        head, _, call = message.partition(_CALL)
        return re.search(r"^Call: (\S+)", head, re.M)[1], _TURN.sub(rf"[{letter}\1]", call.strip("\n"))

    (was, before), (now, newest) = part(old, "O"), part(new, "N")
    return (f"{new.splitlines()[0]}\nOLD: {was}, NEW: {now} (fiscal quarters as the provider labels them)\n\n"
            f"{_OLD}\n{before}\n\n{_NEW}\n{newest}")


def _sources(message: str) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """``({"O5": (role, words)}, {"O5": speaker})`` of a message :func:`build_user` wrote."""
    words, who = {}, {}
    old, _, new = message.partition(f"\n{_NEW}\n")
    for letter, call in (("O", old), ("N", new)):
        src, speakers = call_read.said(call_read.sources(re.sub(rf"^\[{letter}(\d+)\]", r"[T\1]", call, flags=re.M)))
        words.update({letter + sid[1:]: said for sid, said in src.items()})
        who.update({letter + sid[1:]: name for sid, name in speakers.items()})
    return words, who


def _source(v) -> str:
    sid = str(v or "").strip().upper().strip("[]")
    return sid if _SOURCE.match(sid) else ""


def parse(raw: str) -> dict | None:
    """The reply's three lists in their stored shape, or None for a reply that cannot be used."""
    got = call_third.reply_lists(raw, FIELDS)
    if got is None:
        return None
    choice, text = call_read._choice, call_read._text

    def two(i: dict) -> dict:
        return {k: v for side in ("old", "new") for k, v in ((f"{side}_source", _source(i.get(f"{side}_source"))),
                                                             (f"{side}_quote", call_read.quote_text(i.get(f"{side}_quote"))))}

    shape = {
        "held": lambda i: {"what": text(i.get("what")), "about": choice(i.get("about"), ABOUT), "period": text(i.get("period"), 80),
                           "told": text(i.get("told"), 120), "came": text(i.get("came"), 120), "same": choice(i.get("same"), ("yes", "no")),
                           "outcome": choice(i.get("outcome"), OUTCOMES), **two(i)},
        "again": lambda i: {"what": text(i.get("what")), "passing_words": text(i.get("passing_words")), "effect": text(i.get("effect"), 120),
                            "new_effect": text(i.get("new_effect"), 120), "same": choice(i.get("same"), ("yes", "no")),
                            "now": choice(i.get("now"), NOW), **two(i)},
        "asked": lambda i: {"topic": text(i.get("topic")), "now": choice(i.get("now"), ANSWERS), **two(i),
                            "answer_source": _source(i.get("answer_source")), "answer_quote": call_read.quote_text(i.get("answer_quote"))}}
    return {f: [shape[f](i) for i in got[f][:MAX_ITEMS[f]]] for f in FIELDS}


def _no_figure(told: str) -> bool:
    return not re.search(r"\d", _PERIOD.sub("", told))


def _held(item: dict) -> str:
    if item["same"] != "yes" or item["about"] not in ("figure", "date"):
        return "not the same thing"
    if item["outcome"] in ("", "on_way", "not_told"):
        return item["outcome"] or "no label"
    if item["about"] == "figure" and item["outcome"] in ("worse", "better") and (
            _no_figure(item["told"]) or _no_figure(item["came"]) and not _END_OF_RANGE.search(item["came"])):
        return "no figure"
    return "capital spending" if call_third.CAPITAL_SPENDING.search(item["what"]) else ""


def _again(item: dict) -> str:
    if not _PASSING.search(item["passing_words"]):
        return "not called passing"
    if item["now"] in ("", "not_told"):
        return item["now"] or "no label"
    return "" if item["same"] == "yes" else "not the same thing"


_LEFT_OUT = {"held": _held, "again": _again, "asked": lambda item: "" if item["now"] else "no label"}


def check(answer: dict, message: str) -> dict:
    """The items whose quotes are the right people's own words, each with its speakers and ``left_out``; ``dropped`` names the
    others and why. What NEW does not speak of has no quote from it."""
    src, who = _sources(message)
    out: dict = {"prompt_version": PROMPT_VERSION, **{f: [] for f in FIELDS}, "dropped": []}

    def why_not(item: dict, side: str, letter: str, roles: tuple[str, ...]) -> str:
        sid = item[f"{side}_source"]
        role, text = src.get(sid, ("", ""))
        if role not in roles or not sid.startswith(letter):
            return f"{side} source is {role or 'unknown'}"
        return "" if call_read.quoted(item[f"{side}_quote"], text, whole_numbers=True) else f"{side} quote not in its source"

    for field in FIELDS:
        asks = ("analyst",) if field == "asked" else call_third.SPEAKS
        for item in answer[field]:
            silent = "not_told" in (item.get("outcome"), item.get("now"))
            sides = [("old", "O", asks), *([] if silent else [("new", "N", asks)]), *([("answer", "N", call_third.SPEAKS)] if field == "asked" else [])]
            why = next(filter(None, (why_not(item, *side) for side in sides)), "")
            if not why and field == "again" and not call_read.quoted(item["passing_words"], src[item["old_source"]][1]):
                why = "passing words not in their source"
            if why:
                out["dropped"].append({"field": field, "why": why, **{k: v for k, v in item.items() if k.endswith(("_source", "_quote"))}})
                continue
            out[field].append({**item, **{f"{side}_speaker": who.get(item[f"{side}_source"], "") for side, *_ in sides},
                               "left_out": _LEFT_OUT[field](item)})
    return out
