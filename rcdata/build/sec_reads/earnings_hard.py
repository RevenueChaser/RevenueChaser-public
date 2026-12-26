"""The analysts' hard questions on a call (#2889): three questions, asked in this order after ``earnings.call``.

``earnings.hard.all`` and ``earnings.hard.five`` each read every analyst turn of the call (all at once; five at a time),
``earnings.hard`` asks each turn both kept once more on its own, and the News card shows its answer. The instructions, the
check and the numbers of the trial are in :mod:`rcdata.hard_questions`.

**The scope is the cards avo chose** (26 Dec 2026 03:04 Amsterdam: "Kartlarda yeni yola geç", 117 companies): the companies
whose call had been read before :data:`CARDS_BEFORE`, and their later calls. The rest of the calls being read for #2719
was a separate option he did not take, so a company read later is not in it; widening it is his word and this one line.

**The accession** is ``<ticker>:<quarter>`` without the release: only the call is read, so a release that arrives after it
changes nothing here. ``document`` of an ``earnings.hard`` row names the turns it asked (``T12,T30``), in the order of its
answer.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ... import hard_questions as hq
from ..fundamentals import common
from . import asker, earnings_call, reads
from .questions import Input, Question, register, writer_for

ALL_ID, FIVE_ID, ID = "earnings.hard.all", "earnings.hard.five", "earnings.hard"
OWNER = "module_news"
CARDS_BEFORE = datetime(2026, 12, 26, 2, 4, tzinfo=timezone.utc)
#: What the trial sent (``evren.MIN_OUTPUT_TOKENS``); a cut reply gets twice the room, once (``asker.CUT_RETRY_TIMES``).
MAX_TOKENS = 4_096
#: Why a company has no input.
NO_ANALYST, NOT_READ, NONE_KEPT = "no analyst turn in the call", "the first two reads are not complete", "no hard question"


def scope() -> list[str]:
    before = CARDS_BEFORE.timestamp()
    return sorted({common.norm_cik(r["cik"]) for r in reads.held(earnings_call.ID).values()
                   if r["status"] == asker.OK and (r["fetched_at"] or 0) < before})


def _input(call: Input, messages: tuple[str, ...], document: str = "") -> Input:
    return Input(accession=call.accession.split("+")[0], document=document, filing_date=None, text="\n".join(messages),
                 messages=messages, kind="analyst turns", form="transcript",
                 # The turn numbers are not in the messages: a call whose turns moved is asked again, not shown under old ones.
                 hash_text=f"{document}\n" + "\n".join(messages) if document else None)


def _turns(ciks: list[str]) -> tuple[dict[str, tuple[Input, dict[str, str]]], dict[str, str]]:
    calls, whys = earnings_call.inputs(ciks)
    out = {}
    for cik, call in calls.items():
        turns = hq.analyst_turns(call.text)
        if turns:
            out[cik] = call, turns
        else:
            whys[cik] = NO_ANALYST
    return out, whys


def all_inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    got, whys = _turns(ciks)
    return {cik: _input(call, (hq.turns_message(turns),)) for cik, (call, turns) in got.items()}, whys


def five_inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    got, whys = _turns(ciks)
    return {cik: _input(call, hq.parts(turns)) for cik, (call, turns) in got.items()}, whys


def _answers(q: Question) -> dict[tuple[str, str], dict]:
    """The complete answers of ``q`` by ``(cik, input hash)``, from the Parquet tree: they are minutes old here."""
    return {(r["cik"], r["input_hash"]): json.loads(r["answer"]) for r in reads.held(q.id).values()
            if r["status"] == asker.OK and r["prompt_version"] == q.prompt_version}


def again_inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    got, whys = _turns(ciks)
    first, second = _answers(HARD_ALL), _answers(HARD_FIVE)
    out = {}
    for cik, (call, turns) in got.items():
        one = first.get((cik, HARD_ALL.input_hash(_input(call, (hq.turns_message(turns),)))))
        two = second.get((cik, HARD_FIVE.input_hash(_input(call, hq.parts(turns)))))
        if one is None or two is None:
            whys[cik] = NOT_READ
            continue
        kept = hq.kept(one, two)
        if kept:
            out[cik] = _input(call, tuple(hq.again_message(turns[s], words) for s, words in kept.items()), ",".join(kept))
        else:
            whys[cik] = NONE_KEPT
    return out, whys


def _question(id_: str, system: str, version: str, inputs, parse, check, merge) -> Question:
    provider, model = writer_for(ID)            # one Settings job for the three
    return Question(id=id_, owner=OWNER, system=system, prompt_version=version, scope=scope, inputs=inputs, parse=parse,
                    check=check, merge=merge, provider=provider, model=model, max_tokens=MAX_TOKENS, recheck_ok=True,
                    max_calls=earnings_call.MAX_CALLS if provider == "deepseek" else None, order=earnings_call.ask_order)


HARD_ALL = _question(ALL_ID, hq.ALL, hq.ALL_VERSION, all_inputs, hq.parse_turns, hq.check_turns, hq.join_turns)
HARD_FIVE = _question(FIVE_ID, hq.FIVE, hq.FIVE_VERSION, five_inputs, hq.parse_turns, hq.check_turns, hq.join_turns)
HARD = _question(ID, hq.AGAIN, hq.PROMPT_VERSION, again_inputs, hq.parse_again, hq.check_again, hq.join_again)


def register_all() -> None:
    """Register the three, in run order. ``rcdata.build`` calls it at import, after ``earnings_against``'s."""
    for q in (HARD_ALL, HARD_FIVE, HARD):
        register(q)
