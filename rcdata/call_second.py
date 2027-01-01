"""The second look at a read earnings call (#2719): a short question of its own over what the first reading found.

The first reading (``call_read``) goes through a whole call once. On 90 calls nobody had read before, five readers found 24 of
its 207 reasons to be none (a split, a figure beside a figure) or another number's, and the guide's direction wrong in 16 (27 Dec
2026); better words in the long question did not move that. So those two are asked again, each reason with the lines around its
quote and the direction with the lines that speak of the guide. The second look only takes away or changes a label: it writes no
new item, and its words are never shown. A withdrawn guide has no word in the second question, so its direction never stands.
"""
from __future__ import annotations

import json
import re

from . import call_read

PROMPT_VERSION = "earnings.call_second-1"
#: What a reason's second look may say; only the first one keeps it.
KEEPS = "says_why"
VERDICTS = (KEEPS, "split", "figures_only", "progress", "praise", "other_subject")
DIRECTIONS = ("raise", "cut", "mixed", "reaffirm", "initiate", "none", "unclear")
#: Characters of the lines around a quote, of all lines on the guide, and of one line (a table or a turn without full stops is one).
AROUND, GUIDE_CHARS, LINE_CHARS = 700, 9_000, 2_500
_GUIDE = re.compile(r"\bguid(?:e|ance|ing|ed)\b|\boutlook\b|\b(?:reaffirm|reiterat|maintain|rais|narrow|lower|increas|updat|revis|tighten|withdr)\w* (?:\w+ ){0,5}?"
                    r"(?:guid|outlook|range|forecast|target|expect|estimate|midpoint)\w*|\b(?:previous|prior|original|earlier|initial)(?:ly)? (?:\w+ ){0,2}?"
                    r"(?:guid|outlook|range|forecast|target|expect|estimate|communicat)\w*|\bbeat and raise\b|\b(?:high|low|upper|lower|top|bottom)[- ]end\b|\bmidpoint\b|"
                    r"\bno change to\b|\bon track\b|\bnow (?:expect|anticipat|project|see)\w*|\bfull[- ]year\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")

SYSTEM = (
    "You check what a first reader wrote about a company's earnings call. You get the first reader's REASONS, each with the lines around its quote, and "
    "the LINES ON THE GUIDE. Use only these lines. The first reader is wrong in about one reason of eight, so judge each afresh. "
    "Answer with one JSON object only: {\"reasons\": [...], \"direction\": {...}}.\n"
    "reasons: one entry for each reason, in order: {id, moved, why_words, verdict}.\n"
    "  moved: the figure or thing that the quote, read with the line before it, says went up or down (\"The increase was due to ...\" speaks of the figure named just before it; "
    "\"\" when the quote only states a figure).\n"
    "  why_words: the words of the quote, copied, that say WHY it moved (\"\" when there are none).\n"
    "  verdict, decided last, one of:\n"
    "  says_why: management itself ties a cause to the movement of the reader's SUBJECT, or of a figure that is plainly the same: something that happened, was done, was launched, bought, "
    "sold, delayed, repriced, or a market, a cost, a customer, a demand that changed. The tie may be a word (due to, driven by, reflects, as, because, benefited from, offset by) "
    "or two sentences that follow each other.\n"
    "  split: it only names the parts of the figure that rose or fell: volume and price, segments, regions, product groups, lines of the income statement.\n"
    "  figures_only: it only puts figures beside each other or repeats the figure in other words; the tie is the reader's own.\n"
    "  progress: it tells of a step reached or a plan, and does not say that the subject moved because of it.\n"
    "  praise: strong execution, momentum, discipline, and nothing else.\n"
    "  other_subject: it does say why something moved, but that something is not the SUBJECT (the quote explains the rise of expenses, the subject is operating income or net income; "
    "the quote explains revenue, the subject is volumes).\n"
    "direction: {earlier, now, company_says, value}: how the company's guide now stands against its own EARLIER guide for the SAME period.\n"
    "  earlier: the earlier guide for the current year or quarter as these lines tell it, figures or words, or \"\" when none speaks of one.\n"
    "  now: the guide for that same period now.\n"
    "  company_says: the company's own words on it, copied, at most 20 words: \"raising\", \"reiterate\", \"revised ranges\", \"beat and raise\", \"now expects the lower end\"; \"\" when there are none.\n"
    "  value, decided last: raise or cut (revenue, profit, EPS or the measure the company guides on was moved up or down; costs, capital spending and a single small line do not count), "
    "mixed (one of those main figures up and another down), reaffirm (they stand, were only narrowed around the middle, or are only pointed to one end of the same range), "
    "initiate (every guide is the first one for its period and nothing speaks of an earlier one), none (the company gives no guide at all), "
    "unclear (a guide was changed, but these lines do not tell which way). A new quarter's first guide beside a changed full year: the full year decides."
)


def _window(quote: str, source: str, src: dict[str, tuple[str, str]]) -> str:
    """The lines around ``quote``: of a turn its sentences before and after, of the release the paragraphs beside its own."""
    if source.startswith("R"):
        n = int(source[1:])
        near = [f"[{k}] {src[k][1].strip()}" for k in (f"R{i}" for i in range(n - 3, n + 4)) if k in src and src[k][1].strip()]
        own = next((i for i, line in enumerate(near) if line.startswith(f"[{source}]")), 0)
        while len(" ".join(near)) > 2 * AROUND + len(quote) and len(near) > 1:
            far = 0 if own > len(near) - 1 - own else len(near) - 1
            near.pop(far)
            own -= far == 0
        return "\n".join(near)
    text = src.get(source, ("", ""))[1]
    head = call_read._fold(quote)[:40]
    lines = [line[:LINE_CHARS] for line in _SENTENCE.split(text)]
    # The quote's beginning, within two sentences or, when they are very short, four; else any piece of a quote cut by "...".
    tries = [(head[:25], 2), (head[:25], 4), *((call_read._fold(p).strip()[:25], 2) for p in re.split(r"\.\.\.|…", quote))]
    at = next((i for part, n in tries if part for i in range(len(lines)) if part in call_read._fold(" ".join(lines[i:i + n]))), 0)
    first, last = at, at
    while first > 0 and len(" ".join(lines[first - 1:at])) < AROUND:
        first -= 1
    while last < len(lines) - 1 and len(" ".join(lines[at:last + 2])) < AROUND + len(quote):
        last += 1
    return f"[{source}] " + " ".join(lines[first:last + 1])


def _guide_lines(src: dict[str, tuple[str, str]]) -> str:
    """What the release and the company's speakers say on the guide, the release first, within :data:`GUIDE_CHARS`."""
    out, size = [], 0
    for sid, (role, text) in sorted(src.items(), key=lambda kv: ("RT".find(kv[0][0]), int(kv[0][1:]))):
        if role not in ("release", "management", "ir"):
            continue
        lines = [line[:LINE_CHARS] for line in _SENTENCE.split(text.strip())]
        hit = [i for i, line in enumerate(lines) if _GUIDE.search(line)]
        keep = sorted({j for i in hit for j in (i, i + 1) if j < len(lines)} if role != "release" else set(hit))
        if not keep:
            continue
        line = f"[{sid}] " + " ".join(lines[i] for i in keep)
        if size + len(line) > GUIDE_CHARS:
            line = line[:GUIDE_CHARS - size]
        out.append(line)
        size += len(line)
        if size >= GUIDE_CHARS:
            break
    return "\n".join(out)


def _subject(c: dict) -> str:
    return f"{c.get('subject')} {c.get('direction') or ''}"


def build_user(answer: dict, message: str) -> str:
    """The second question's message for a checked ``answer`` over its first ``message``."""
    src, _who = call_read.said(call_read.sources(message))
    parts = ["REASONS"]
    for i, c in enumerate(answer.get("cause") or [], 1):
        parts.append(f"C{i}\nSUBJECT: {_subject(c)}\nREASON: {c.get('reason')}\nQUOTE: {c.get('quote') or ''}\n"
                     f"LINES AROUND IT:\n{_window(c.get('quote') or '', c.get('source') or '', src)}")
    if len(parts) == 1:
        parts.append("none")
    guide = [f"- {g.get('metric')} {g.get('period')}: {g.get('quote')}" for g in (answer.get("guide") or [])[:12]]
    parts.append("GUIDE NOW, as the first reader found it\n" + ("\n".join(guide) or "none"))
    parts.append("LINES ON THE GUIDE\n" + (_guide_lines(src) or "none"))
    return "\n\n".join(parts)


#: One reason as :func:`build_user` writes it.
_ASKED = re.compile(r"^C(\d+)\nSUBJECT: (.*?)\nREASON: (.*?)\nQUOTE: (.*?)\nLINES AROUND IT:\n", re.M | re.S)


def parse(raw: str) -> dict | None:
    """``{"reasons": {number: verdict}, "direction": value}``, or None for a reply that cannot be used (never raises)."""
    from .sec_locator import strip_fence
    try:
        data = json.loads(strip_fence(raw))
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("reasons"), list):
        return None
    reasons = {re.sub(r"\D", "", str(r.get("id"))): call_read._choice(r.get("verdict"), VERDICTS) for r in data["reasons"] if isinstance(r, dict)}
    d = data.get("direction")
    return {"reasons": reasons, "direction": call_read._choice(d.get("value"), DIRECTIONS) if isinstance(d, dict) else ""}


def check(answer: dict, message: str) -> dict | None:
    """The verdicts beside the reasons ``message`` asked about, which is how they are found again on the first answer. None when
    the reply leaves out a reason or the direction: it is asked again, else a true reason would stay hidden for good."""
    reasons = [{"subject": subject, "reason": reason, "quote": quote, "verdict": answer["reasons"].get(n, "")}
               for n, subject, reason, quote in _ASKED.findall(message)]
    if not answer["direction"] or not all(r["verdict"] for r in reasons):
        return None
    return {"prompt_version": PROMPT_VERSION, "direction": answer["direction"], "reasons": reasons}


def settle(answer: dict, second: dict | None) -> dict:
    """The first reading's ``answer`` as the second look leaves it: only the reasons it confirms, and the guide's direction only
    when both readings name the same one. Without a second look neither stands. A reason it confirmed before the check read a
    direction from the quote (#3481) is the same reason."""
    said = {(r["subject"], r["reason"], r["quote"]) for r in (second or {}).get("reasons") or [] if r["verdict"] == KEEPS}
    direction = answer.get("guide_direction") or {}
    same = second is not None and direction.get("value") and direction["value"] == second.get("direction")
    return {**answer, "cause": [c for c in answer.get("cause") or []
                                if any((subject, str(c.get("reason")), c.get("quote") or "") in said
                                       for subject in (_subject(c), _subject({**c, "direction": ""})))],
            "guide_direction": direction if same else {"value": "", "source": "", "quote": ""}}
