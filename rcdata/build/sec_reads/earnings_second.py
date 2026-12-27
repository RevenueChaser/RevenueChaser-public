"""The second look at a read call (#2719), asked after ``earnings.call`` in the same run: are its reasons reasons, and which
way did the guide move. The instructions and the check are in :mod:`rcdata.call_second`; the News card shows a reason or a
direction of an ``earnings.call-5`` read only as this answer leaves it.

**The scope** is the companies whose newest call was read under the prompt of today. The message is made from that stored
answer: a new call, or a release that joins it, is asked about by the run itself; another answer to the same call waits for
``reread``, and so does a backlog of more than ``reads.NEW_COMPANY_LIMIT`` companies, so a long read of ``earnings.call`` names
both questions. An answer with neither a reason nor a direction is not asked about. It is written by the writer of
``earnings.call`` (one Settings job for the two).
"""
from __future__ import annotations

import json

from ... import call_read, call_second
from ..fundamentals import common
from . import asker, earnings_call, reads
from .questions import Input, Question, register

ID = "earnings.call_second"
#: ``evren.MIN_OUTPUT_TOKENS``; the longest reply of 90 took under 1,000 (27 Dec 2026).
MAX_TOKENS = 4_096
#: Why a company has no input.
NOT_READ, NOTHING = "its newest call is not read", "no reason and no direction to check"


def answers(question: str = earnings_call.ID, version: str = call_read.PROMPT_VERSION) -> dict[tuple[str, str], dict]:
    """The usable answers to ``question`` by ``(cik, input hash)``, from the Parquet tree: they are minutes old here."""
    return {(common.norm_cik(r["cik"]), r["input_hash"]): json.loads(r["answer"]) for r in reads.held(question).values()
            if r["status"] == asker.OK and r["prompt_version"] == version}


def scope() -> list[str]:
    return sorted({cik for cik, _hash in answers()})


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    calls, whys = earnings_call.inputs(ciks)
    first, out = answers(), {}
    for cik, call in calls.items():
        answer = first.get((cik, earnings_call.EARNINGS_CALL.input_hash(call)))
        if answer is None:
            whys[cik] = NOT_READ
        elif not answer.get("cause") and not (answer.get("guide_direction") or {}).get("value"):
            whys[cik] = NOTHING
        else:
            message = call_second.build_user(answer, call.text)
            out[cik] = Input(accession=call.accession, document=call.document, filing_date=call.filing_date, text=message,
                             messages=(message,), kind="reasons and guide", form="transcript", report_date=call.report_date)
    return out, whys


EARNINGS_SECOND = Question(
    id=ID, owner=earnings_call.OWNER, system=call_second.SYSTEM, prompt_version=call_second.PROMPT_VERSION, scope=scope,
    inputs=inputs, parse=call_second.parse, check=call_second.check, provider=earnings_call.EARNINGS_CALL.provider,
    model=earnings_call.EARNINGS_CALL.model, max_calls=earnings_call.EARNINGS_CALL.max_calls, max_tokens=MAX_TOKENS,
    recheck_ok=True, order=earnings_call.ask_order)


def register_all() -> None:
    """Register ``earnings.call_second``. ``rcdata.build`` calls it at import, after ``earnings_call.register_all``."""
    register(EARNINGS_SECOND)
