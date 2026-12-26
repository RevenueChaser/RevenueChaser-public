"""The analysts' hard questions on an earnings call (#2889): the three instructions, the parse and the check.

**Why three reads.** ``earnings.against``'s ``pushback`` was a plain question in about half of its rows (49 % of 136, 25 Dec
2026). The way that replaced it on the News card reads the analysts' turns alone, twice, and keeps a turn only when both
reads find something weak in it (avo, 26 Dec 2026 03:04 Amsterdam):

1. :data:`ALL`: every analyst turn of the call in one request;
2. :data:`FIVE`: the same turns, five at a time;
3. :data:`AGAIN`: each turn both kept, once more on its own, with the words the second read took for the weak point. Its
   answer is the final one.

**Tried on 29 unused calls** (claude-coordinator ``repos/revenuechaser/board_earnings_radar/logs/
2026-12-25_2040_claude-b_analyst-pushback-trial-over-2889.md``): 8 of the 78 turns shown were plain questions (10.3 %; the
limit was 10 %) and 70 of the 116 right ones were found. That holds for these exact words, the message shapes below and the
model ``evren-deepseek-v4.1-flash-nothink``; a change to any of them is a new prompt version and a new trial. The label
``objection`` alone is not reliable, so the card says "Hard questions" for both labels.

**Nothing is taken on trust** (:func:`check_turns`, :func:`check_again`): words that are not in the turn make it plain.
"""
from __future__ import annotations

import json
import re
import textwrap

from . import call_read as cr

ALL_VERSION, FIVE_VERSION, PROMPT_VERSION = "earnings.hard.all-1", "earnings.hard.five-1", "earnings.hard-1"
LABELS = ("objection", "hard", "plain")
#: Analyst turns in one request of :data:`FIVE`.
PART = 5
#: The longest sentence kept beside the words; of a longer one the part around the words is kept.
MAX_SENTENCE = 300

_ALL_RULES = (
    "You read what analysts said on one company's earnings call. Give each turn ONE label.\n"
    "objection: the analyst SAYS, in their own words, that a result, the outlook, a plan or an answer is weak, "
    "disappointing, inconsistent, too optimistic or hard to believe. The doubt may sit inside a question (\"that seems "
    "light given the backlog, why?\"), but the words of doubt must be there.\n"
    "hard: no words of doubt, but the question is about something weak or getting worse: a decline, a cut, a loss, a "
    "delay, a lost customer, a problem.\n"
    "plain: all the rest: a question about numbers, timing, outlook, drivers or detail, a thank you, praise. A question on "
    "margins, costs, competition or risk in general is plain when nothing weak or worsening is named in it. Restating "
    "management's own figure or guide without judging it is plain.\n"
    "Most turns are plain. Judge only the words written; never use what you know about the company.\n"
    "words: for objection the words of doubt, for hard the words that name the weak point, copied EXACTLY from the turn, "
    "at most 200 characters; for plain \"\". When you can copy no such words, the label is plain.\n")
ALL = _ALL_RULES + ('Return ONE JSON object {"turns": [{"source": "T12", "label": "...", "words": "..."}]} with every turn you '
                 "were given, once, in order. JSON only.")

_RULES = (
    "You read what analysts said on one company's earnings call. For each turn, find out whether the analyst brings up a WEAK POINT.\n"
    "A weak point is something about this company that the turn itself names as lower, slower, lost, late, short, costlier, "
    "riskier or not as planned: a decline, a guide below what came before, margins under pressure, a cost or tariff burden, "
    "a slowdown, a gap between two figures, a delay, a lost customer, a restatement, a cautious customer.\n"
    "A turn often holds several questions and starts with praise. Read every sentence: one weak point anywhere in it counts, "
    "also in half a sentence.\n"
    "NOT a weak point:\n"
    "- a question on margins, costs, demand, competition, capital or risk that names nothing weak;\n"
    "- a fall that is good or neutral for the company (lower costs, lower debt, a mix effect management explained);\n"
    "- something named as improving, easing or behind them, unless the analyst asks whether it is really over;\n"
    "- a possible problem the analyst only imagines (\"any risk of\", \"what if\", \"missing data\");\n"
    "- the share price, or a target or guide the analyst finds too cautious;\n"
    "- a goal, a priority or a to-do of management; a request to repeat or explain a number.\n"
    "Label each turn:\n"
    "objection: the analyst also SAYS, in their own words, that a result, the outlook, a plan or an answer is weak, "
    "disappointing, inconsistent, too optimistic or hard to believe;\n"
    "hard: a weak point is named, without such words of doubt;\n"
    "plain: no weak point.\n"
    "Judge only the words written; never use what you know about the company.\n"
    "words: the words that name the weak point or the doubt, copied EXACTLY from the turn, at most 200 characters; \"\" for "
    "plain. When you can copy no such words, the label is plain.\n")
FIVE = _RULES + ('Return ONE JSON object {"turns": [{"source": "T12", "words": "...", "label": "..."}]} with every turn you were '
              "given, once, in order. JSON only.")
AGAIN = _RULES + ("You get ONE turn, and the words a first reader took for a weak point. The first reader is sometimes wrong. First "
               "say in \"why\", in one short sentence, what is weak for the company, or why nothing is. Return ONE JSON object "
               '{"why": "...", "words": "...", "label": "..."}. JSON only.')

_TURN = re.compile(r"^\[(T\d{1,4})\] (.*)$")
_SENTENCE = re.compile(r"(?<=[.?!])\s+")
_AGAIN = re.compile(r"\ATurn: (.*)\nFirst reader's words: .*\Z", re.DOTALL)


def analyst_turns(message: str) -> dict[str, str]:
    """``{"T12": text}`` of the analysts' turns in an ``earnings.call`` message, in call order."""
    return {sid: text for sid, (role, text) in cr.sources(message).items() if role == "analyst"}


def turns_message(turns: dict[str, str]) -> str:
    return "\n".join(f"[{sid}] {text}" for sid, text in turns.items())


def parts(turns: dict[str, str]) -> tuple[str, ...]:
    """The messages of :data:`FIVE`."""
    items = list(turns.items())
    return tuple(turns_message(dict(items[n:n + PART])) for n in range(0, len(items), PART))


def again_message(text: str, words: str) -> str:
    return f"Turn: {text}\nFirst reader's words: {words}"


def _item(raw) -> dict | None:
    label = str(raw.get("label")).strip().lower() if isinstance(raw, dict) else ""
    return {"label": label, "words": str(raw.get("words") or "")} if label in LABELS else None


def _data(raw) -> dict | None:
    from .sec_locator import strip_fence  # here, as call_read does
    try:
        data = json.loads(strip_fence(raw))
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def parse_turns(raw: str) -> dict | None:
    """A reply of :data:`ALL` or :data:`FIVE` as ``{"turns": {source: {label, words}}}``; None when it is not one, or
    when any turn carries another label (as in the trial). A turn it left out is absent, which counts as plain."""
    data = _data(raw)
    if data is None or not isinstance(data.get("turns"), list):
        return None
    turns = {}
    for one in data["turns"]:
        item = _item(one)
        if item is None:
            return None
        turns[str(one.get("source"))] = item
    return {"turns": turns}


def parse_again(raw: str) -> dict | None:
    """A reply of :data:`AGAIN` as ``{"asked": [{label, words}]}``: a list, so the replies of a call join in order."""
    data = _data(raw)
    item = _item(data) if data is not None else None
    return None if item is None else {"asked": [item]}


def _checked(item: dict, text: str) -> dict:
    """``item``, plain when its words are not in ``text``; else with the sentence they stand in."""
    if item["label"] == "plain":
        return {"label": "plain", "words": ""}
    if not (item["words"].strip() and cr.quoted(item["words"], text)):
        return {"label": "plain", "words": "", "was": item["label"]}
    return {**item, "sentence": sentence(item["words"], text.split(": ", 1)[-1])}     # without "<speaker>: "


def sentence(words: str, text: str) -> str:
    """The fewest whole sentences of ``text`` that hold ``words``; when they are longer than :data:`MAX_SENTENCE`, the
    part of them around the words, with "…" where it is cut. "" when ``words`` are not in ``text``."""
    pieces, long = _SENTENCE.split(text), ""
    for size in range(1, len(pieces) + 1):
        for at in range(len(pieces) - size + 1):
            run = " ".join(pieces[at:at + size])
            if cr.quoted(words, run):
                if len(run) <= MAX_SENTENCE:
                    return run
                long = long or run
    return _around(words, long) if long else ""


def _around(words: str, run: str) -> str:
    """``words`` in ``run`` with as many whole words on both sides as fit in :data:`MAX_SENTENCE`. Words quoted in two
    pieces ("a ... b") can stand further apart than that: then the start and the end of the stretch, which hold them."""
    tokens = run.split()
    end = next(n for n in range(1, len(tokens) + 1) if cr.quoted(words, " ".join(tokens[:n])))
    start = next(n for n in range(end - 1, -1, -1) if cr.quoted(words, " ".join(tokens[n:end])))
    room = MAX_SENTENCE - len(" ".join(tokens[start:end])) - 2       # the two "…"
    if room < 0:
        stretch, half = " ".join(tokens[start:end]), (MAX_SENTENCE - 5) // 2            # "…" + half + " … " + half + "…"
        head, tail = (textwrap.shorten(t, half, placeholder="", break_on_hyphens=False) for t in (stretch, stretch[::-1]))
        return f"{'…' if start else ''}{head} … {tail[::-1]}{'…' if end < len(tokens) else ''}"
    grew = True
    while grew:
        grew = False
        if start and len(tokens[start - 1]) < room:
            start, grew = start - 1, True
            room -= len(tokens[start]) + 1
        if end < len(tokens) and len(tokens[end]) < room:
            room -= len(tokens[end]) + 1
            end, grew = end + 1, True
    return ("…" if start else "") + " ".join(tokens[start:end]) + ("…" if end < len(tokens) else "")


def check_turns(answer: dict, message: str) -> dict | None:
    """The labels whose words stand in their turn; a source that was not in ``message`` is dropped."""
    given = {m[1]: m[2] for m in map(_TURN.match, message.split("\n")) if m}
    return {"turns": {sid: _checked(item, given[sid]) for sid, item in answer["turns"].items() if sid in given}}


def check_again(answer: dict, message: str) -> dict | None:
    m = _AGAIN.match(message)
    return None if m is None else {"asked": [_checked(item, m[1]) for item in answer["asked"]]}


def join_turns(got: list[tuple[dict, int]]) -> dict:
    return {"turns": {sid: item for answer, _chars in got for sid, item in answer["turns"].items()}}


def join_again(got: list[tuple[dict, int]]) -> dict:
    return {"asked": [item for answer, _chars in got for item in answer["asked"]]}


def kept(first: dict, second: dict) -> dict[str, str]:
    """``{source: the second read's words}`` of the turns neither read called plain, in call order (a stored
    answer is written with sorted keys, so T10 stands before T2 in it)."""
    return {sid: item["words"] for sid, item in sorted(second["turns"].items(), key=lambda one: int(one[0][1:]))
            if item["label"] != "plain" and first["turns"].get(sid, {}).get("label", "plain") != "plain"}


def shown(sources: str, answer: dict) -> list[dict]:
    """``[{source, words, sentence}]`` the card shows: ``sources`` names the turns asked again, in order."""
    return [{"source": sid, "words": item["words"], "sentence": item.get("sentence") or ""}
            for sid, item in zip(sources.split(","), answer.get("asked") or [], strict=True) if item["label"] != "plain"]
