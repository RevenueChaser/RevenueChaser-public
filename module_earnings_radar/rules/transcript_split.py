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
management's uncertainty. So every turn gets a role (``roles``), the halves keep only management's words, and safe-
harbor sentences are dropped.

**Version 2** (#2298): a reader marked 40 calls on 23 Dec 2026 and version 1 had 33 right. Its misses, and what
answers them here:

* questions of shareholders that a host reads out before the first analyst is on the line (COIN, PLTR): such a turn
  is the boundary too (``_reads_question``);
* the operator's hand-over with the first question glued to it (TXN): the boundary is the hand-over turn itself, not
  the turn after it. No operator word is in either half, so the halves are the same;
* a host whose title does not say investor relations (RKLB, KLAC, PLTR): whoever opens the call, reads the safe-harbor
  text and gives no remarks is ``ir`` for the whole call (``_hosts``);
* an analyst's question under a manager's name (D): ``_mislabelled_question``;
* a manager's answer under an analyst's or the operator's name (MET, WDC, MDB): ``_managers_words``.

Two speakers whose names the provider swapped (DE) cannot be seen from the turns and stay wrong.

The per-turn ``sentiment`` the provider sends is **not** read here. R8 measures Loughran-McDonald dictionary rates
over our own tokenizer; the provider's number is a different measurement and swapping it in would change what
every threshold means (its own decision, with its own measurement — #1214).
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Optional

VERSION = 2

#: A turn is an analyst's when its title names one. Matched on the lowercased title so that ``Analyst``,
#: ``Analysts`` and a title that carries a firm name all count; the measured call used the bare ``Analyst``.
ANALYST = "analyst"
#: Somebody who asks for themselves: "Private Investor", "Individual Investor", "Shareholder".
INVESTOR = re.compile(r"^((private|individual|retail) )?(investor|shareholder)$")
OPERATOR = ("operator", "moderator")
#: Investor relations goes before the other two: "Director of Investor Relations / Moderator" is the company's host.
IR = re.compile(r"\binvestor relations\b|\binvestor (and|&) public relations\b|\binvestor communications\b"
                r"|\bshareholder relations\b|\bir\b")
#: The people whose words are the company's remarks. They stay management when they read the safe-harbor text too.
EXECUTIVE = re.compile(r"\bchief\b|\bc[a-z]o\b|(?<!vice )\bpresident\b|\bchair(man|woman|person)?\b|\bfounder\b")
#: Words with which an operator, a moderator or a host hands the call to the questions, not the opening's "there will be
#: a question-and-answer session later".
QA_CUE = re.compile(r"first question|open (up )?the (line|floor|phone)|open (up )?(the call|it)( up)?( now)? (for|to) "
                    r"|(begin|start) (the|our|today's) (question|q&a)|take our first"
                    r"|now (be )?(take|taking|conduct|conducting) (a |your |our )?(brief )?question")
#: The first question named together with who asks it: a hand-over even when no manager has spoken yet.
FIRST_FROM = re.compile(r"first question[^.?!]{0,40}\b(is|comes?|coming)\b[^.?!]{0,20}\bfrom\b")
ANNOUNCES = re.compile(r"\b(first|next|last|final|following) question\b|\bline (of|is)\b"
                       r"|\bquestions? (is|comes?|coming)\b[^.?!]{0,30}\bfrom\b")
#: A sentence with a question mark that only moves the call along.
HOUSEKEEPING = re.compile(r"\boperator,|, operator\b|\bgo ahead\b|\bhear (me|us|you)\b"
                          r"|\b(are|if) (you|we)( are|'re)? ready\b|\bmuted?\b|\byour line\b|\bare you (still )?there\b"
                          r"|\b(can|could|may|shall|should) we (please )?(have|get|take|go|move|start|begin|open)\b"
                          r"|\bwould you (please|like to (start|begin|take|go))\b")
SUBMITTED = re.compile(r"\bquestions?\b[^.?!]{0,60}\b(submitted|received|sent in)\b"
                       r"|\bquestions?\b[^.?!]{0,60}\bfrom (our |an? |the )?((retail|individual) )?"
                       r"(investor|shareholder|stockholder)"
                       r"|\b(investor|shareholder|stockholder)s?\b[^.?!]{0,60}\b(asks?|asked)\b")
#: A read-out question put in reported speech ("the first one asks about ..."): counts without a question mark.
REPORTED = re.compile(r"\bfirst (question|one)\b|\basks\b")
#: An analyst's own voice, which tells their words glued to the hand-over from a question the operator reads out.
OWN_VOICE = re.compile(r"\b(hi|hey|hello|good (morning|afternoon|evening)|thanks|thank you|congrat\w*"
                       r"|my (first |other )?question)\b")
#: What only a telephone operator says; whoever is titled just "Host" and says it is the operator.
TELEPHONE = re.compile(r"\bpress(ing)? (the )?(star|one|\*)|\bstar (one|1|11)\b|\byour lines?\b"
                       r"|\bline of\b|\blisten[- ]only\b|\bbeing recorded\b"
                       r"|\bconference operator\b|\bconference over to\b|\bi will be your\b")
#: A question that came in writing: whoever reads it out keeps their own role.
WRITTEN = re.compile(r"\bweb(cast|site)?\b|\bonline\b|\bsubmitted\b|\bchat\b|\be-?mail(ed)?\b|\bsent in\b")
SAFE_HARBOR = re.compile(r"forward[- ]looking statement|safe harbo", re.I)
#: Any wording of the company's disclaimer: who reads one in the opening is the company's host in that turn.
DISCLAIMER = re.compile(r"\bforward[- ]looking\b|\bsafe harbo|\bcautionary (statement|language|note)"
                        r"|\bdiffer materially\b")
#: The company's own voice, which no telephone operator has.
OURS = re.compile(r"\bour (\w+ ){0,3}(results|website|letter|(press )?release|deck|filings|ceo|cfo|chief|executives)\b"
                  r"|\bwe (announced|published|posted|reported|issued|released)\b")
#: The one office only one person holds: whoever gives it to somebody else does not hold it.
OFFICE = re.compile(r"\b(chair)(?:man|woman|person)?\b|\b(chief executive|ceo)\b")
#: The company's host presents the people beside them; a telephone operator does not say this.
PRESENTS = re.compile(r"\bjoining me\b|\bjoined (today |here )?by\b|\bwith me (today|on|are|is|here)\b")
SENTENCE = re.compile(r"(?<=[.!?])\s+")

#: Under this many words a turn is a courtesy, as in the audit of 23 Dec 2026.
SHORT = 20
#: A host hosts: the opening is at most this long, and no other turn of theirs before the questions reaches ``REMARKS``.
OPENING, REMARKS = 600, 200
#: Presenting colleagues alone, without the safe-harbor text, takes fewer words.
PRESENTING = 450
#: An opening names hardly any figure; whoever gives this many gives results.
FIGURE, FIGURES = re.compile(r"\$ ?\d|\d ?%|\b(percent|million|billion|basis points)\b"), 5
#: An analyst's or an operator's turn of this length without a question is read again: it may be an answer.
STATEMENT, ASIDE = 100, 40
#: This many words in a row that a manager has just said are no other person's.
REPEATED = 10
#: A call-up begins at once; whoever closes the remarks first is the host.
COURTESY_WORDS = 12
#: A management turn longer than this is a speech, not an answer to a question read out.
SPEECH = 450
#: The opening is one of the first turns.
OPENING_TURNS = 4
#: A longer management turn is remarks, even when it quotes a question.
READ_OUT = 150
#: Unless it opens with the first question sent in: within this many words.
LEAD_IN = 60

JOIN = "\n\n"
#: Speaker names that do not name a person, so nothing said under one tells about another turn under it.
NOBODY = re.compile(r"^(|operator|moderator|host|analyst|unknown.*|unidentified.*|company representative|speaker.*)$")


def is_analyst(title) -> bool:
    return ANALYST in str(title or "").strip().lower()


def role(title) -> str:
    """``analyst``, ``operator``, ``ir`` or ``management`` as a turn's title alone gives it."""
    t = str(title or "").strip().lower()
    if IR.search(t):
        return "ir"
    if ANALYST in t or INVESTOR.search(t):
        return "analyst"
    if any(k in t for k in OPERATOR):
        return "operator"
    return "management"


def _said(turn) -> str:
    return re.sub(r"\s+", " ", str(turn.get("content") or "")).strip().lower().replace("\u2019", "'")


def _size(turn) -> int:
    return len(str(turn.get("content") or "").split())


def _questions(said: str) -> list[str]:
    """The sentences that end in a question mark, also where a closing quote mark follows it."""
    return [s for s in SENTENCE.split(said) if s.rstrip("\"')\u201d ").endswith("?")]


def _name(turn) -> str:
    return re.sub(r"\s+", " ", str(turn.get("speaker") or "")).strip().lower()


def _titled_host(rows, out) -> None:
    """A "Host" ("Host", "Host & CEO (another firm)") is the telephone operator when one of their turns says so, else
    the company's host."""
    host = [i for i, t in enumerate(rows) if re.match(r"\s*host\b", str(t.get("title") or "").lower())]
    for name in {_name(rows[i]) for i in host}:
        mine = [i for i in host if _name(rows[i]) == name]
        for i in mine:
            out[i] = "operator" if any(TELEPHONE.search(_said(rows[k])) for k in mine) else "ir"


INTRODUCES = re.compile(r"\bover to\b|\bintroduce\b|\bjoin(ed|ing)\b|\bwith me\b")
#: "As chairman", "this is Ann, the CEO": the office is the speaker's own.
OWN_OFFICE = re.compile(r"\b(i am|i'm|this is)\b[^.?!]{0,60}\b(chair|ceo|chief executive)"
                        r"|\bas (the |your |our )?(executive )?(chair|ceo|chief executive)")


def _borrowed_office(turn) -> bool:
    """Whether the opening gives the office printed beside the speaker to somebody else ("our chairman, John Cash"): the
    printed title is not theirs."""
    mine = {next(g for g in m.groups() if g) for m in OFFICE.finditer(str(turn.get("title") or "").lower())}
    mine = {"ceo" if o == "chief executive" else o for o in mine}
    surname = next(iter(_name(turn).split()[-1:]), "")
    if not mine or not surname or NOBODY.match(_name(turn)) or OWN_OFFICE.search(_said(turn)):
        return False
    for said in SENTENCE.split(_said(turn)):
        named = {next(g for g in m.groups() if g) for m in OFFICE.finditer(said)}
        named = {"ceo" if o == "chief executive" else o for o in named}
        if mine <= named and surname not in said and INTRODUCES.search(said):
            return True
    return False


def _hosts(rows, out) -> None:
    """Mark the company's host as ``ir``: a turn among the first ones that reads the safe-harbor text (or presents the
    people on the call), by nobody of the executive titles, who gives no remarks and answers no analyst. Once a manager
    has given remarks the opening is over. A named host is ``ir`` in every turn, an unnamed one only in that one, unless
    nobody under the operator's title ever speaks of the telephone."""
    asked = next((i for i, r in enumerate(out) if r == "analyst"), len(rows))
    for i, turn in enumerate(rows[:OPENING_TURNS]):
        said, title = _said(turn), str(turn.get("title") or "").lower()
        if i >= asked:
            return
        harbor = bool(DISCLAIMER.search(said))
        # Beside a telephone operator who has spoken already, the second one is the company's moderator.
        second = out[i] == "operator" and any(out[k] == "operator" and _name(rows[k]) != _name(turn) for k in range(i))
        host = (out[i] in ("operator", "management") and _size(turn) <= OPENING
                and (not EXECUTIVE.search(title) or (harbor and _borrowed_office(turn)))
                and len(FIGURE.findall(said)) < FIGURES
                and (harbor or (_size(turn) <= PRESENTING and bool(PRESENTS.search(said)))))
        if not host:
            if out[i] == "management" and _size(turn) >= SHORT:
                return
            continue
        name = _name(turn)
        # The company's words under the only operator's name: the next turn under it is the operator again.
        alone = out[i] == "operator" and not second and not PRESENTS.search(said)
        same = [i] if alone or NOBODY.match(name) else [k for k, t in enumerate(rows) if _name(t) == name]
        if out[i] == "operator" and (OURS.search(said) or PRESENTS.search(said)):
            under = [k for k, r in enumerate(out) if r == "operator" and _name(rows[k]) == name]
            if not any(TELEPHONE.search(_said(rows[k])) or DISCONNECT.search(_said(rows[k])) for k in under):
                same = under
        speaks = any(k < asked and _size(rows[k]) >= REMARKS for k in same if k != i)
        # An analyst's closing thank-you is no question, and what follows it is the host's farewell.
        answers = any(k > asked and out[k - 1] == "analyst" and "?" in _said(rows[k - 1]) and _size(rows[k]) >= SHORT
                      for k in same)
        if speaks or answers:
            return
        for k in same:
            if out[k] in ("operator", "management"):
                out[k] = "ir"


DISCONNECT = re.compile(r"\bdisconnect\b")
#: Said by whoever runs a telephone conference; looked for only where nothing else shows the telephone.
CONFERENCE = re.compile(r"\bplease go ahead\b|\bdisconnect\b|\b(go|move|hear|turn) (first|next) (to|from)\b"
                        r"|\b(earnings|conference|webcast) call\b")


def _live_meeting(rows, out) -> None:
    """An "operator" who never speaks of the telephone and never announces a question, in a call whose analysts ask, is
    the company's host in the room."""
    mine = [i for i, r in enumerate(out) if r == "operator"]
    runs_it = (TELEPHONE, ANNOUNCES, QA_CUE, CONFERENCE)
    if "analyst" in out and not any(k.search(_said(rows[i])) for i in mine for k in runs_it):
        for i in mine:
            out[i] = "ir"


def _calls_next(rows, i) -> bool:
    """Whether the last sentences of a turn call the next speaker, somebody else, by first name."""
    called = next(iter(_name(rows[i + 1]).split()), "") if _name(rows[i]) != _name(rows[i + 1]) else ""
    return bool(called) and bool(re.search(rf"\b{re.escape(called)}\b", " ".join(SENTENCE.split(_said(rows[i]))[-3:])))


def _follow_up(rows, out, i) -> bool:
    """A question between two management turns under the operator's title, by somebody who announces nobody: the analyst
    asks on."""
    said = _said(rows[i])
    return (0 < i < len(rows) - 1 and out[i] == "operator" and out[i - 1] == out[i + 1] == "management"
            and "analyst" in out[:i] and _asks(" ".join(SENTENCE.split(said)[-3:])) and not _calls_next(rows, i)
            and not any(k.search(said) for k in (ANNOUNCES, QA_CUE, TELEPHONE, WRITTEN)))


def _mislabelled_question(rows, out, i) -> bool:
    """The operator has just announced a question, and what follows under a manager's title ends in a question that
    another management turn answers. A manager who ends by calling the next speaker by name is no analyst."""
    if not (0 < i < len(rows) - 1 and out[i] == "management" and out[i - 1] == "operator" and out[i + 1] == "management"
            and _size(rows[i]) >= SHORT and ANNOUNCES.search(_said(rows[i - 1]))):
        return False
    return _asks(" ".join(SENTENCE.split(_said(rows[i]))[-3:])) and not _calls_next(rows, i)


def _glued_question(rows, out, i) -> bool:
    """An operator's turn that announces a question and goes on in the analyst's own voice: management answers at once,
    and more than half of the words stand after the announcement."""
    said = _said(rows[i])
    m = ANNOUNCES.search(said)
    if not (m and out[i] == "operator" and i + 1 < len(rows) and out[i + 1] == "management"):
        return False
    after = said[m.end():]
    return (len(after.split()) * 2 > len(said.split()) and bool(OWN_VOICE.search(after))
            and _asks(" ".join(SENTENCE.split(after)[-3:])))


#: An analyst speaks to the company; a manager's words under their name never do.
TO_COMPANY = re.compile(r"\byou (just )?(said|mentioned|noted|talked|guys)\b")
COURTESY = re.compile(r"\bthank(s| you)\b|\bgot it\b|\bhelpful\b|\bcongrat"
                      r"|\bunderstood\b|^(okay|ok|great|perfect|i see|all right|alright)\b")
#: An operator who fills the time before the next caller.
WAITING = re.compile(r"\bnext up\b|\bwaiting\b|\bqueue\b|\bquestions?\b|\bkindly\b")


def _runs(said: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", said)
    return {tuple(words[k:k + REPEATED]) for k in range(len(words) - REPEATED + 1)}


def _managers_words(rows, out, i) -> bool:
    """A manager's words under an analyst's or the operator's name. An analyst's turn without a question that repeats
    what a manager has just said, or that is a long statement after their own question which nobody else answers; an
    operator's turn that goes on where a manager stopped and calls nobody."""
    said = _said(rows[i])
    if i == 0 or "?" in said or _size(rows[i]) < SHORT:
        return False
    after = out[i + 1] if i + 1 < len(rows) else None
    if out[i] == "analyst":
        if TO_COMPANY.search(said):
            return False
        before = [k for k in range(max(0, i - 4), i) if out[k] == "management"]
        if before and not COURTESY.search(said) and _runs(said) & set().union(*(_runs(_said(rows[k])) for k in before)):
            return True
        return (_size(rows[i]) >= STATEMENT and out[i - 1] == "analyst" and "?" in _said(rows[i - 1])
                and after in ("analyst", "operator"))
    return (out[i] == "operator" and _size(rows[i]) >= ASIDE and out[i - 1] == "management" and after == "analyst"
            and "analyst" in out[:i] and not _calls_next(rows, i)
            and not any(k.search(said) for k in (ANNOUNCES, QA_CUE, TELEPHONE, CONFERENCE, WRITTEN, DISCLAIMER,
                                                 WAITING)))


def _operators_call(rows, out, i) -> bool:
    """The first caller announced under the investor-relations title, where the operator announces the later ones."""
    said = _said(rows[i])
    first = FIRST_FROM.search(said)
    return (out[i] == "ir" and first is not None and len(said[:first.start()].split()) <= COURTESY_WORDS
            and _size(rows[i]) <= LEAD_IN and "prepared remarks" not in said
            and i + 1 < len(rows) and out[i + 1] == "analyst"
            and any(out[k] == "operator" and ANNOUNCES.search(_said(rows[k])) for k in range(i + 1, len(rows))))


def roles(rows) -> list[str]:
    """One role a turn, from its title and, where the title misleads, from what is said."""
    out = [role(t.get("title")) for t in rows]
    _titled_host(rows, out)
    _hosts(rows, out)
    _live_meeting(rows, out)
    for i in range(len(rows)):
        if _mislabelled_question(rows, out, i) or _glued_question(rows, out, i) or _follow_up(rows, out, i):
            out[i] = "analyst"
        elif _managers_words(rows, out, i):
            out[i] = "management"
        elif _operators_call(rows, out, i):
            out[i] = "operator"
    return out


def _clean(text) -> str:
    """A turn's words without its safe-harbor sentences."""
    return " ".join(s for s in SENTENCE.split(str(text or "").strip()) if s and not SAFE_HARBOR.search(s)).strip()


def _asks(said: str) -> bool:
    """Whether a real question is put: a question of six words or more that does not only move the call along."""
    return any(len(s.split()) >= 6 and not HOUSEKEEPING.search(s) for s in _questions(said))


def _reads_question(rows, who, i) -> bool:
    """A question that somebody of the company reads out for a shareholder: the host; a manager who says that it is the
    first of those sent in; or a short turn of a manager that says whose question it is, answered by a colleague."""
    said = _said(rows[i])
    if who[i] == "ir" and SUBMITTED.search(said) and REPORTED.search(said):
        return True
    if "question" not in said or not _asks(said):
        return False
    if who[i] in ("ir", "operator"):
        return True
    if who[i] != "management":
        return False
    if "first question" in " ".join(said.split()[:LEAD_IN]) and SUBMITTED.search(said):
        return True
    return (_size(rows[i]) <= READ_OUT and i + 1 < len(rows) and who[i + 1] == "management"
            and _name(rows[i]) != _name(rows[i + 1]) and bool(ANNOUNCES.search(said) or SUBMITTED.search(said)))


def _manager_asks(rows, who) -> Optional[int]:
    """In a call without any analyst: the first of two or more short turns in which one manager, or the host, puts a
    question that a colleague answers. That is how questions sent in are read out where nobody says so. A speech after
    the first one shows that the questions only lead from one speaker to the next."""
    asked: dict[str, int] = {}
    for i in range(1, len(rows) - 1):
        if (who[i] in ("management", "ir") and who[i + 1] == "management" and _size(rows[i]) <= READ_OUT
                and _asks(_said(rows[i])) and _name(rows[i]) != _name(rows[i + 1])):
            first = asked.setdefault(_name(rows[i]), i)
            if first != i and not any(who[k] == "management" and _size(rows[k]) > SPEECH
                                      for k in range(first + 1, len(rows))):
                return first
    return None


def boundary(rows, who=None) -> tuple[Optional[int], str]:
    """``(index of the turn the questions begin with, how it was found)``: ``analyst``, ``cue`` (the hand-over turn),
    ``read`` (a question the company reads out), or ``(None, "none")``. The earliest one wins."""
    who = roles(rows) if who is None else who
    first_analyst = next((i for i, r in enumerate(who) if r == "analyst"), None)
    # A cue counts only after management has spoken: the operator's opening often reads the whole agenda.
    spoke = next((i for i, r in enumerate(who) if r == "management"), len(rows))

    def remarks_follow(i) -> bool:
        """Management still speaks between turn ``i`` and the first analyst: a host's word was only the agenda. With no
        analyst in the call every answer would look like that, so there the host's word is taken."""
        return any(who[k] == "management" and _size(rows[k]) >= SHORT for k in range(i + 1, first_analyst or i + 1))

    def cue(i) -> bool:
        said = _said(rows[i])
        if who[i] == "operator":
            return bool(FIRST_FROM.search(said)) or (i > spoke and bool(QA_CUE.search(said)))
        if who[i] != "ir" or i <= spoke:
            return False
        return bool(FIRST_FROM.search(said)) or (bool(QA_CUE.search(said)) and not remarks_follow(i))

    first_cue = next((i for i in range(len(rows)) if cue(i)), None)
    def more_remarks(i) -> bool:
        """The next manager holds a speech, not an answer: the question read out only led over to them. Not so when the
        same reader comes back with another question."""
        if any(_name(rows[k]) == _name(rows[i]) and _reads_question(rows, who, k)
               for k in range(i + 1, first_analyst or i + 1)):
            return False
        after = (rows[k] for k in range(i + 1, first_analyst or i + 1) if who[k] == "management")
        return _size(next(after, {})) > SPEECH

    first_read = next((i for i in range(spoke + 1, len(rows)) if _reads_question(rows, who, i) and not more_remarks(i)),
                      None)
    if first_analyst is None:
        first_read = min((i for i in (first_read, _manager_asks(rows, who)) if i is not None), default=None)
    found = [(i, how) for i, how in ((first_analyst, "analyst"), (first_cue, "cue"), (first_read, "read"))
             if i is not None]
    return min(found) if found else (None, "none")


def management_halves(turns) -> tuple[Optional[str], Optional[str], dict]:
    """``(prepared, qa, meta)``: management's words before and from the boundary, either None when it has none.

    ``meta`` carries ``boundary`` (the turn index), ``split`` (``analyst`` / ``cue`` / ``read`` / ``none``) and the turn
    count, so a stored figure says how its halves were cut. With no boundary there is no Q&A half (``qa`` None), never a
    guess.
    """
    rows = [t for t in (turns or []) if isinstance(t, Mapping)]
    who = roles(rows)
    at, how = boundary(rows, who)
    end = len(rows) if at is None else at

    def text(start, stop):
        said = (_clean(rows[k].get("content")) for k in range(start, stop) if who[k] == "management")
        body = JOIN.join(c for c in said if c)
        return body or None
    return text(0, end), (text(end, len(rows)) if at is not None else None), {"boundary": at, "split": how,
                                                                             "turns": len(rows)}
