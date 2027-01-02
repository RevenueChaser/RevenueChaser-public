"""The extra question on a read earnings call (#3513): what an owner must know and the first answer does not tell.

On 30 calls read in full (1 Jan 2027) the first reading (``call_read``) had left out 69 important things, 62 of them because
the model never wrote them down. So it gets the whole call again with its own answer as a summary, and is asked only for what
is missing. On those 30 calls it found 37 of the 69, two of them half wrongly, and 121 lesser points; 4 of its 193 were wrong and
30 told already. The prompt was written from the same calls. So no board shows the points before ten calls nobody had read are counted.

What the trial showed is dealt with in :func:`check`: a point the model itself marks as told already is dropped, at most
:data:`MAX_POINTS` stay, a quote may run over the release's own line ends, each figure of a point is written somewhere in the call
or the release, and a one-time item may not say that it moved an adjusted figure when its quote does not. Of the 193 points 152
stand: 36 of the important things and half of one, 108 lesser ones, 5 told already, 2 wrong.
The list of the analysts' questions, which the model makes first, stays in the raw reply: it calls far too many unanswered.
"""
from __future__ import annotations

import json
import re

from . import call_read

PROMPT_VERSION = "earnings.missed-1"
#: The rules of :func:`check`, stored as ``checked.rules``: a recheck of the stored answers is told from a first check by it.
CHECK_VERSION = 1
SUMMARY_HEAD = "=== SUMMARY ==="
#: The most points an answer keeps, in the model's order: it was asked for six and once gave 19.
MAX_POINTS = 6
#: Characters of a quote the summary carries, as in the trial: of a line of the guide, and of a main number.
GUIDE_QUOTE, NUMBER_QUOTE = 220, 200
KINDS = ("guide", "one_time", "reason", "danger", "dodged", "people", "deal", "misleading")
WEIGHTS = ("must_know", "detail")
TOLD = "told already"
OVER = "over MAX_POINTS"
#: A point that says an item moved an adjusted figure: such a figure leaves one-time items out, so the quote has to say it too. On
#: the trial's calls the model read the sign of a reconciliation table wrongly (Cisco's tax item and its investment gains).
_MOVED = (r"\b(?:add(?:ed|s|ing)?(?! back)|lift(?:ed|s|ing)?|boost(?:ed|s|ing)?|help(?:ed|s|ing)?|flatter(?:ed|s|ing)?|rais(?:ed|es|ing)|rose|"
          r"increas(?:ed|es|ing)|dr(?:ove|ives|iving)|cut(?:s|ting)?|hurt(?:s|ing)?|reduc(?:ed|es|ing)|lower(?:ed|s|ing))\b")
#: Words after which the sentence speaks of the other figure: "lifted GAAP EPS with no impact on non-GAAP EPS".
_CONTRAST = (r"exclud|added back|left out|remov|outside|\bwithout|\bnot?\b|\bvs\b|\bversus\b|\bagainst\b|\bcompared\b|\bwhile\b|\bbut\b|"
             r"\bbetween\b")
_ADJUSTED = r"\b(?:non-gaap|adjusted)\b"
_IN_SENTENCE = r"(?:[^.;,]|[.,]\d)"
_MOVED_ADJUSTED = re.compile(
    rf"{_MOVED}(?:(?!{_CONTRAST}){_IN_SENTENCE}){{0,60}}?{_ADJUSTED}|(?<!not ){_ADJUSTED}{_IN_SENTENCE}{{0,30}}? (?:was|were|is|are) "
    rf"(?:\w+ly )?(?:lifted|boosted|helped|flattered|raised|increased|cut|hurt|reduced|lowered|driven){_IN_SENTENCE}{{0,20}}? by\b", re.I)
#: Words by which a quote without a verb of :data:`_MOVED` names the adjusted figure as one that leaves the item out.
_LEFT_OUT = re.compile(r"exclud|adjustments?\b|reconcil|not includ", re.I)

_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "mm": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9, "trillion": 1e12}
_UNIT = (r"[\s-]*(?:(?P<pct>%|percent|(?:percentage )?points?\b|pts?\b|ppt?s?\b)|(?P<bp>basis[ -]points?\b|bps?\b)|(?P<cent>cents?\b|¢)|"
         rf"(?P<scale>{'|'.join(k for k in _SCALE if len(k) > 1)}|(?-i:[KkMB])(?!&))(?:(?<=ion|and)s)?\b)")
#: A year, unless it carries a unit or a currency sign.
_YEAR = re.compile(rf"(?<![$€£\d.,])\b(?:19|20)\d\d\b(?![.,]?\d|{_UNIT})", re.I)
#: A period's name or a day, whose digits are no figure: "Q3'27", "2H27", "FY27", "September 30".
_NO_FIGURE = re.compile(
    r"\b(?-i:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|"
    rf"Dec(?:ember)?)\.? \d{{1,2}}(?:st|nd|rd|th)?\b(?![.,]\d|{re.sub(r'[?]P<[a-z]+>', '?:', _UNIT)})|"
    r"\b[QH][1-4](?:['’]\d\d)?\b|\b[1-4][QH](?:['’]?(?:20)?\d\d)?\b|\b(?:FY|CY)\s?['’]?(?:20)?\d\d\b"
    rf"(?![.,]\d|{re.sub(r'[?]P<[a-z]+>', '?:', _UNIT)})|['’]\d\d\b", re.I)
_FIGURE = re.compile(rf"(?:(?<![A-Za-z\d.])|(?<=RMB|USD|EUR|GBP|CAD|CHF|JPY|INR))(?P<n>{call_read._NUMBER.pattern})\)?(?:{_UNIT})?", re.I)
_NUMBER_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
                 "eighteen nineteen twenty").split()
_NUMBER_WORD = re.compile(rf"(?<!ty-)\b(?P<n>{'|'.join(_NUMBER_WORDS)})\b(?!-(?:{'|'.join(_NUMBER_WORDS)})\b)(?:{_UNIT})?", re.I)
#: What stands between the two ends of a range. " -5%" is a minus.
_TO = re.compile(r"(?:-|\s-\s|\s*[–—]\s*|\s(?:to|and)\s)(?:(?:about|almost|nearly|around|approximately|roughly|up to) )?[~$€£]*", re.I)

#: The text that was tried, word for word: another word is another trial and another version.
SYSTEM = (
    "You check a summary of one company's earnings call against the full text. Another reader wrote the summary. What it says is mostly right; your work "
    "is to find what it LEFT OUT or tells in a misleading way. You return ONE JSON object.\n"
    "\n"
    "The text comes first: [R<n>] is a paragraph of the earnings release, [T<n>] a turn of the call with its role in brackets (operator, ir, management, "
    "analyst) and the speaker. After the line \"=== SUMMARY ===\" comes the summary. Read only this; never use what you know about the company. Never "
    "compute a number.\n"
    "\n"
    "Work in two steps.\n"
    "\n"
    "Step 1, \"questions\": go through the analysts' questions one after the other, EVERY one, in the order of the call. An analyst turn with two questions "
    "gives two lines. For each: {turn (the analyst's turn, \"T7\"), asked (what was wanted, at most 12 words), got (what ALL management turns up to the next "
    "question say about it, at most 15 words, \"nothing\" when they say nothing about it), answered: yes, partly or no}. no: management refuses, says it "
    "will not give it, puts it off, or speaks of something else. partly: the main thing asked for, such as the number, the date or the reason, is not "
    "given. A direction, a rough size, a time or a reason is an answer when no exact figure was asked.\n"
    "\n"
    "Step 2, \"points\": what a person who owns the share must know and would NOT know, or would believe wrongly, after reading only the summary. At most 6, "
    "the most important first. Go through this list, and for each line look first at the text and then at the summary:\n"
    "  guide: a statement of management about where sales, profit, margin, cash or an important segment goes, in figures or only in words, for the next "
    "quarter, the year or the long term, also when it is said only in an answer to an analyst: a direction, a target, a peak or a low, a condition (only "
    "after a deal closes, without an extra week), a one-time item inside the guided figure, or a guide that was raised, lowered or moved to a later year.\n"
    "  one_time: a charge, gain, write-off, tax or insurance item, extra week or early order that made this quarter's profit or sales look better or "
    "worse, with its size as told.\n"
    "  reason: why sales or profit of the whole company moved, when the summary gives no reason, or only a small one.\n"
    "  danger: what may hurt the company: short of cash, debt due, a broken loan term, doubt about going on, cash burned, a dividend above earnings, a "
    "customer, contract or market share lost, a cost that eats the gain, a loan or borrower in trouble. Look also at the release's own words.\n"
    "  dodged: a question of step 1 with no or partly whose answer matters for the value of the share.\n"
    "  people: a CEO, CFO or other officer who comes, goes or speaks for the first time in the role.\n"
    "  deal: a purchase, sale, merger, financing, buyback or large contract of the company.\n"
    "  misleading: a line of the summary that is wrong or true only for a part of the company, a condition or another period.\n"
    "For each point, in this order: {kind (one of the words above), source (the one paragraph or turn that says it, \"R12\" or \"T30\"), quote (words copied "
    "EXACTLY from that source, at most 300 characters, never joined from two places), in_summary (the words of the summary that come closest to it, or "
    "\"nothing\"), known (yes when in_summary already tells it, no when it does not), point (one plain sentence of at most 200 characters with the figure as "
    "the quote writes it), weight (must_know: it can change what an owner thinks the share is worth; detail: all else)}.\n"
    "Leave out a point whose known is yes, a point without a source, general praise, and plain facts of the business. Few are better than six: an empty "
    "list is a good answer when the summary tells all that matters.\n"
    "\n"
    "Return JSON only: {\"questions\": [...], \"points\": [...]}.\n"
)


def _n(v) -> str:
    return "" if v is None else f"{v:.10f}".rstrip("0").rstrip(".")


def summary(answer: dict) -> str:
    """The stored ``earnings.call`` answer as the plain lines the trial sent, each item by its own text."""
    def items(head: str, rows: list[str]) -> list[str]:
        return [f"{head}:", *(f"- {r}" for r in rows)] if rows else [f"{head}: none"]

    def cut(quote, n: int) -> str:
        return str(quote or "")[:n]

    def guide(g: dict) -> str:
        low, high = g.get("low"), g.get("high")
        value = "" if low is None and high is None else f"{_n(low)} {g.get('unit')}" if low == high else f"{_n(low)} to {_n(high)} {g.get('unit')}"
        return f"{g.get('metric')}, {g.get('period')}: {value} {g.get('words')} | \"{cut(g.get('quote'), GUIDE_QUOTE)}\""

    def number(k: dict) -> str:
        then = "" if k.get("prior") is None else f", last year {_n(k['prior'])}"
        moved = "" if k.get("change") is None else f", change {_n(k['change'])} {k.get('change_unit')}"
        return f"{k.get('name')} ({k.get('period')}): {_n(k.get('value'))} {k.get('unit')}{then}{moved} | \"{cut(k.get('quote'), NUMBER_QUOTE)}\""

    def each(field: str) -> list[dict]:
        return answer.get(field) or []

    tone = [(answer.get(f) or {}).get("value") or "not known" for f in call_read.TONE_FIELDS]
    return "\n".join([
        f"Direction of the guide: {(answer.get('guide_direction') or {}).get('value') or 'not known'}",
        *items("Guide", [guide(g) for g in each("guide")]),
        *items("Left out of the guide", [str(x.get("item")) for x in each("not_in_guide")]),
        *items("Main numbers", [number(k) for k in each("key_numbers")]),
        *items("Reasons", [f"{c.get('subject')} {c.get('direction')}: {c.get('reason')}" for c in each("cause")]),
        *items("Risks", [str(x.get("risk")) for x in each("risks")]),
        *items("Questions not answered", [f"{u.get('topic')} ({u.get('question_source')})" for u in each("unanswered")]),
        *items("Officer changes", [f"{m.get('person')}, {m.get('role')}: {m.get('change')} {m.get('effective')}" for m in each("management_change")]),
        *items("Promises", [f"{p.get('promise')} (due {p.get('due')})" for p in each("promises")]),
        f"Tone: speech {tone[0]}, answers {tone[1]}"]) + "\n"


def build_user(answer: dict, text: str) -> str:
    """The message: the first question's message as it was sent, then its answer's :func:`summary`."""
    return f"{text}\n{SUMMARY_HEAD}\n{summary(answer)}"


def _known(v) -> str:
    """ "yes" when the model says the summary tells the point already, as a word or as a JSON boolean."""
    return "yes" if v is True or str(v).strip().lower().startswith("yes") else "no"


def parse(raw) -> dict | None:
    """``{"points": [...]}`` in the model's order, or None for a reply that cannot be used (never raises)."""
    from .sec_locator import strip_fence
    try:
        data = json.loads(strip_fence(raw)) if isinstance(raw, str) else raw
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("points"), list):
        return None
    points = []
    for p in data["points"]:
        p = p if isinstance(p, dict) else {}
        points.append({"kind": call_read._choice(p.get("kind"), KINDS), "source": call_read._source(p.get("source")),
                       "quote": call_read.quote_text(p.get("quote")), "point": call_read._text(p.get("point"), 300),
                       "weight": call_read._choice(p.get("weight"), WEIGHTS), "known": _known(p.get("known"))})
    return {"points": points}


def _unit(m: re.Match) -> tuple[str, float] | None:
    """The kind of a match's figure and the number its unit stands for, or None for a bare one."""
    return (("%", 1.0) if m["pct"] else ("%", 0.01) if m["bp"] else ("plain", 0.01) if m["cent"] else
            ("scaled", _SCALE[m["scale"].lower()]) if m["scale"] else None)


def _without_days(text: str) -> str:
    return _YEAR.sub(" ; ", _NO_FIGURE.sub(" ; ", text))


def _figures(text: str) -> list[tuple[str, float, float]]:
    """``(kind, value, half of its last digit)`` of every figure ``text`` writes in digits: ``%`` (points and basis points too),
    ``scaled`` (with its thousand, million ...) or ``plain``; cents are 0.01 of a plain one. The low end of a range takes the unit
    of its high end ("$70-75 million"). A period's name, a year and a digit in a word ("HBM4") are none."""
    text = _without_days(text)
    out, kind, by, start = [], "plain", 1.0, None
    for m in reversed(list(_FIGURE.finditer(text))):
        own = _unit(m)
        if own or start is None or not _TO.fullmatch(text[m.end("n"):start]):
            kind, by = own or ("plain", 1.0)
        start = m.start("n")
        out.append((kind, float(m["n"].replace(",", "")) * by, 0.5 * 10.0 ** -len(m["n"].partition(".")[2]) * by))
    return out


def _written(text: str) -> list[tuple[str, float]]:
    """``(kind, value)`` of all ``text`` writes, in each way it can be read: a bare figure is ``cell`` too (a table's: percent,
    thousands, millions), and so is one before a loose letter, which may be a note's mark ("$ 213 B Stock-based"); a number word and a year are a ``plain`` count and never an amount of millions."""
    out = [(kind, value) for kind, value, _half in _figures(text)]
    for m in _FIGURE.finditer(_without_days(text)):
        if not _unit(m) or len(m["scale"] or "") == 1 and m[0][-2].isspace():
            out.append(("cell", float(m["n"].replace(",", ""))))
    for m in _NUMBER_WORD.finditer(text):
        kind, by = _unit(m) or ("plain", 1.0)
        out.append((kind, _NUMBER_WORDS.index(m["n"].lower()) * by))
    return out + [("plain", float(m[0])) for m in _YEAR.finditer(text)]


def _all_written(point: str, text: str) -> bool:
    """Whether ``text`` writes every figure of ``point``, as it is or rounded as the point rounds it ("$41.8M" is the 41,774 of a
    table in thousands). Only a cell with a decimal point is read as billions."""
    have = _written(text)

    def scales(its: str, other: float, kind: str) -> tuple[float, ...]:
        if its == "cell":
            return ((1.0, 1e3, 1e6) if other.is_integer() else (1.0, 1e3, 1e6, 1e9)) if kind == "scaled" else (1.0,)
        return (1.0,) if (its == "%") == (kind == "%") else ()

    def found(kind: str, value: float, half: float) -> bool:
        near = min(half, 0.2 * abs(value)) + 1e-9 * abs(value)      # "about 3%" for 3.4, but not "1" for 1.4 or "0" for 0.4
        return any(abs(other * by - value) <= near for its, other in have for by in scales(its, other, kind))

    return all(found(*figure) for figure in _figures(point))


def _why_not(p: dict, src: dict[str, tuple[str, str]], whole: str) -> str:
    """Why a point does not stand, or "". ``whole`` is all the company and the analysts said."""
    if p["known"] == "yes":
        return TOLD
    if not p["kind"] or not p["point"] or not p["weight"]:
        return "not the asked shape"
    role, text = src.get(p["source"], ("", ""))
    if not role:
        return "unknown source"
    if role not in call_read._COMPANY and not (role == "analyst" and (
            p["kind"] == "dodged" or p["kind"] == "people" and call_read._GREETS_AN_OFFICER.search(p["quote"]))):
        return f"source is {role}"
    quote = p["quote"]
    if not call_read.quoted(quote, text, whole_numbers=True) and not (
            role == "release" and call_read._one_row(call_read._lines(quote, p["source"], src), src)):
        return "quote not in its source"
    if not _all_written(p["point"], whole):
        return "a number the call never writes"
    if p["kind"] == "one_time" and _MOVED_ADJUSTED.search(p["point"]) and (
            not call_read._ADJUSTED.search(quote) or _LEFT_OUT.search(quote) and not re.search(_MOVED, quote, re.I)):
        return "moves an adjusted figure, the quote does not say so"
    return ""


def check(answer: dict, message: str) -> dict:
    """The points that stand, each with the speaker of its turn, ``from`` and ``in_quote`` (False when the point names a number its
    quote does not carry: the call writes it elsewhere, and a card has to say so); the others beside their reason in ``dropped``."""
    src, who = call_read.said(call_read.sources(message.rpartition(f"\n{SUMMARY_HEAD}\n")[0]))
    # Not the promises of the previous call and the 8-K lines: they ride outside the hash, so a recheck would find others.
    whole = " ".join(text for role, text in src.values() if role not in ("promise", "filing"))
    points, dropped = [], []
    for i, p in enumerate(answer["points"]):
        why = _why_not(p, src, whole) or (OVER if len(points) >= MAX_POINTS else "")
        if why:
            dropped.append({"field": "points", "index": i, "why": why})
            continue
        if not call_read.quoted(p["quote"], src[p["source"]][1], whole_numbers=True):       # it stands in lines beside the one named
            p = {**p, "source": call_read._lines(p["quote"], p["source"], src)[0]}
        points.append({**{k: p[k] for k in ("kind", "weight", "point", "source", "quote")},
                       "in_quote": _all_written(p["point"], p["quote"]),
                       "from": "release" if p["source"].startswith("R") else "call",
                       **call_read._who(p, src, who, {})})
    told, over = (sum(d["why"] == w for d in dropped) for w in (TOLD, OVER))
    return {"prompt_version": PROMPT_VERSION, "points": points, "dropped": dropped,
            "checked": {"kept": len(points), "dropped": len(dropped) - told - over, "told": told, "capped": over,
                        "release": any(k.startswith("R") for k in src), "rules": CHECK_VERSION}}
