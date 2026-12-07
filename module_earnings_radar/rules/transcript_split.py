"""Split a provider earnings-call transcript into management's prepared remarks and management's Q&A answers.

The provider (Alpha Vantage ``EARNINGS_CALL_TRANSCRIPT``, measured on the live key 21 Nov 2026) answers a list of
turns, each with exactly ``speaker``, ``title``, ``content`` and ``sentiment``. **It carries no prepared-remarks /
Q&A field**, so the boundary has to be read off ``title``: an earnings call's order is fixed — investor relations
opens, then the CEO and CFO, then the operator opens the line, then analysts ask — so the **first analyst turn is
the split**. Before it the prepared remarks, from it onward the Q&A.

That boundary is **inferred, not labelled**, which is the one thing a caller must respect: a transcript with no
boundary has no Q&A half, and ``management_halves`` then answers ``qa`` None rather than guessing, so no
``tone_delta`` is ever computed on a "Q&A" that is really more prepared remarks.

**Management turns only** (#1868, measured over 56 calls on 7 Dec 2026): a half that keeps the operator, investor
relations' safe-harbor reading and the analysts' questions measures the analysts' "could / maybe / whether" as
management's uncertainty. So every turn gets a role (``role``), the halves keep only management's words, and safe-
harbor sentences are dropped. The boundary is the first analyst turn **or** the first operator / moderator turn that
opens the questions ("first question", "open the line", ...), whichever comes first: on calls whose questions a
moderator reads out there is no analyst title at all (ODC, YRD).

The per-turn ``sentiment`` the provider sends is **not** read here. R8 measures Loughran-McDonald dictionary rates
over our own tokenizer; the provider's number is a different measurement and swapping it in would change what
every threshold means (its own decision, with its own measurement — #1214).
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Optional

#: A turn is an analyst's when its title names one. Matched on the lowercased title so that ``Analyst``,
#: ``Analysts`` and a title that carries a firm name all count; the measured call used the bare ``Analyst``.
ANALYST = "analyst"
OPERATOR = ("operator", "moderator")
IR = ("investor relations", "head of ir", " ir ")
#: Words with which an operator or moderator hands the call to the questions.
#: Only an operator's or moderator's turn counts, and only a hand-over, not the opening's "there will be a
#: question-and-answer session later".
QA_CUES = ("first question", "open the line", "open the call for questions", "open the call up for questions",
           "open it up for questions", "open the floor", "begin the question", "start the question",
           "now take questions", "take our first")
SAFE_HARBOR = re.compile(r"forward[- ]looking statement|safe harbo", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+")

JOIN = "\n\n"


def is_analyst(title) -> bool:
    return ANALYST in str(title or "").strip().lower()


def role(title) -> str:
    """``analyst``, ``operator``, ``ir`` or ``management`` for a turn's title."""
    t = f" {str(title or '').strip().lower()} "
    if ANALYST in t:
        return "analyst"
    if any(k in t for k in OPERATOR):
        return "operator"
    if any(k in t for k in IR):
        return "ir"
    return "management"


def _clean(text) -> str:
    """A turn's words without its safe-harbor sentences."""
    return " ".join(s for s in SENTENCE.split(str(text or "").strip()) if s and not SAFE_HARBOR.search(s)).strip()


def boundary(rows) -> tuple[Optional[int], str]:
    """``(index of the first Q&A turn, how it was found)``: ``analyst``, ``cue``, or ``(None, "none")``."""
    first_analyst = next((i for i, t in enumerate(rows) if is_analyst(t.get("title"))), None)
    # A cue counts only after management has spoken: the operator's opening often reads the whole agenda.
    spoke = next((i for i, t in enumerate(rows) if role(t.get("title")) == "management"), len(rows))
    first_cue = next((i + 1 for i, t in enumerate(rows) if i > spoke and role(t.get("title")) == "operator"
                      and any(c in str(t.get("content") or "").lower() for c in QA_CUES)), None)
    found = [(i, how) for i, how in ((first_analyst, "analyst"), (first_cue, "cue")) if i is not None]
    return min(found) if found else (None, "none")


def management_halves(turns) -> tuple[Optional[str], Optional[str], dict]:
    """``(prepared, qa, meta)``: management's words before and from the boundary, either None when it has none.

    ``meta`` carries ``boundary`` (the turn index), ``split`` (``analyst`` / ``cue`` / ``none``) and the turn count, so
    a stored figure says how its halves were cut. With no boundary there is no Q&A half (``qa`` None), never a guess.
    """
    rows = [t for t in (turns or []) if isinstance(t, Mapping)]
    at, how = boundary(rows)
    end = len(rows) if at is None else at

    def text(part):
        body = JOIN.join(c for c in (_clean(t.get("content")) for t in part
                                     if role(t.get("title")) == "management") if c)
        return body or None
    return text(rows[:end]), (text(rows[end:]) if at is not None else None), {"boundary": at, "split": how,
                                                                              "turns": len(rows)}
