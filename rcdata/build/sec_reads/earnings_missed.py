"""The extra question on a read call (#3513): what the first reading left out. The prompt and the check are in
:mod:`rcdata.call_missed`; no board shows the points yet.

**The scope** is the watch lists' companies whose newest call was read under the prompt of today (avo, 2 Jan 2027: the watch lists
first, the rest when ten new companies are counted). The first pass waits for a request's ``reread``, like every question's. Once it
has one answer, later runs finish it when at most ``reads.NEW_COMPANY_LIMIT`` companies are left (more wait for ``reread``), and a
new call is asked about in the run that read it. Written by the writer of ``earnings.call`` (one Settings job for the two).

**The hash** is the call's text with the first prompt's version, not the summary made from the stored answer: when the check of the
first answer changes, its summary does too, and the same call would be asked about again for nothing.
"""
from __future__ import annotations

from ....core.identity.sources import norm_ticker
from ... import call_missed, call_read, read
from ..fundamentals import transcripts
from . import earnings_call, earnings_second
from .questions import Input, Question, register

ID = "earnings.missed"
#: The longest reply of 30 took 3,592 (1 Jan 2027).
MAX_TOKENS = 8_000


def scope() -> list[str]:
    listed = transcripts.watch_tickers()
    held = {str(r.get("ticker") or "").strip().upper() for r in read.earnings_transcript_calls()}
    wanted = sorted(t for t in held if t and norm_ticker(t) in listed)
    if not wanted:
        return []                                               # no list can be read: nobody is asked
    return sorted({cik for cik, _hash in earnings_second.answers()} & set(earnings_call._tickers_by_cik(wanted)))


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    calls, whys = earnings_call.inputs(ciks)
    first, out = earnings_second.answers(), {}
    for cik, call in calls.items():
        answer = first.get((cik, earnings_call.EARNINGS_CALL.input_hash(call)))
        if answer is None:
            whys[cik] = earnings_second.NOT_READ
            continue
        message = call_missed.build_user(answer, call.text)
        out[cik] = Input(accession=call.accession, document=call.document, filing_date=call.filing_date, text=message, messages=(message,),
                         hash_text=f"{call_read.PROMPT_VERSION}\n{call.hash_text}", kind="what was left out", form="transcript",
                         report_date=call.report_date)
    return out, whys


EARNINGS_MISSED = Question(
    id=ID, owner=earnings_call.OWNER, system=call_missed.SYSTEM, prompt_version=call_missed.PROMPT_VERSION, scope=scope, inputs=inputs,
    parse=call_missed.parse, check=call_missed.check, provider=earnings_call.EARNINGS_CALL.provider, model=earnings_call.EARNINGS_CALL.model,
    max_calls=earnings_call.EARNINGS_CALL.max_calls, max_tokens=MAX_TOKENS, recheck_ok=True, order=earnings_call.ask_order)


def register_all() -> None:
    """Register ``earnings.missed``. ``earnings_against.register_all`` calls it."""
    register(EARNINGS_MISSED)
