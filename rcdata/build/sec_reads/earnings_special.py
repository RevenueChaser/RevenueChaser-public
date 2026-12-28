"""What does not repeat in a read quarter (#2719): two questions on a call, the second over what the first found. The instructions and
the checks are in :mod:`rcdata.call_special`; no board reads the answers.

**The scope and the call** are those of ``earnings.call``. ``earnings.call_third`` gets that question's call text without the release,
with the quarter's last day and the day of the report above it when Alpha Vantage's calendar names the call's quarter as the
newest one. The two days stay out of both staleness hashes, so a calendar that comes later asks nothing again. ``earnings.call_special``
is made from the stored first answer, like ``earnings.call_second``: a new call is looked at in the run that read it. The first
pass over the held calls waits for ``reread`` like every question, and names both. ``read`` on each answer says when it
was read: R8 may use only what both had read before the company's next report.

**The writer is DeepSeek alone** (job ``sec_reads.earnings.special``; avo, 27 Dec 2026), a paid one, so both are asked only when a
request names them (``Question.by_request``): a new call waits for the next such request. A run sends at most :data:`MAX_CALLS`.
"""
from __future__ import annotations

from ... import call_special, read
from ..fundamentals import common
from . import earnings_call, earnings_second
from .questions import Input, Question, register, writer_for

FIRST, LOOK = "earnings.call_third", "earnings.call_special"
#: ``evren.MIN_OUTPUT_TOKENS``; the longest first reply of 60 took under 2,000, the longest second one far less (27 Dec 2026).
MAX_TOKENS = 4_096
#: Calls one run sends for each question, about 6 USD of the first and 1 USD of the second (estimate).
MAX_CALLS = 2_000
#: Why a company has no second question.
NOT_READ, NOTHING = "its newest call is not read for what does not repeat", "no item to look at again"


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    calls, whys = earnings_call.inputs(ciks)
    named = {cik: call.accession.partition("+")[0].rpartition(":")[::2] for cik, call in calls.items()}         # (ticker, quarter)
    calendars = {str(r["ticker"]): r for r in (read.fiscal_calendar([t for t, _q in named.values()]) if named else [])}
    out = {}
    for cik, call in calls.items():
        row = calendars.get(named[cik][0]) or {}
        if call.report_date is None and str(row.get("latest_label") or "").strip().upper() != named[cik][1]:
            row = {}                                                        # an older call: the calendar has no day of it
        message = call_special.build_user(call.text, earnings_call._day(row.get("latest_period_end")), earnings_call._day(row.get("latest_report_date")))
        out[common.norm_cik(cik)] = Input(accession=":".join(named[cik]), document="", filing_date=None, text=message, messages=(message,),
                                          hash_text=call_special.build_user(call.text), kind="call", form="transcript", report_date=call.report_date)
    return out, whys


def _answers() -> dict[tuple[str, str], dict]:
    return earnings_second.answers(FIRST, call_special.PROMPT_VERSION)


def look_scope() -> list[str]:
    return sorted({cik for cik, _hash in _answers()})


def look_inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    calls, whys = inputs(ciks)
    answers, out = _answers(), {}
    for cik, call in calls.items():
        answer = answers.get((cik, CALL_THIRD.input_hash(call)))
        if answer is None:
            whys[cik] = NOT_READ
        elif not call_special.to_look_at(answer):
            whys[cik] = NOTHING
        else:
            message = call_special.build_look(answer, call.text)
            out[cik] = Input(accession=call.accession, document="", filing_date=None, text=message, messages=(message,),
                             hash_text=call_special.build_look(answer, call.hash_text), kind="what does not repeat", form="transcript", report_date=call.report_date)
    return out, whys


_PROVIDER, _MODEL = writer_for("earnings.special")
CALL_THIRD = Question(
    id=FIRST, owner="module_earnings_radar", system=call_special.SYSTEM, prompt_version=call_special.PROMPT_VERSION, scope=earnings_call.scope,
    inputs=inputs, parse=call_special.parse, check=call_special.check, provider=_PROVIDER, model=_MODEL, max_calls=MAX_CALLS,
    max_tokens=MAX_TOKENS, chunk_chars=earnings_call.EARNINGS_CALL.chunk_chars, order=earnings_call.ask_order, stamp_reading=True, by_request=True)
CALL_SPECIAL = Question(
    id=LOOK, owner="module_earnings_radar", system=call_special.LOOK_SYSTEM, prompt_version=call_special.LOOK_VERSION, scope=look_scope,
    inputs=look_inputs, parse=call_special.parse_look, check=call_special.check_look, provider=_PROVIDER, model=_MODEL,
    max_calls=MAX_CALLS, max_tokens=MAX_TOKENS, recheck_ok=True, order=earnings_call.ask_order, stamp_reading=True, by_request=True)


def register_all() -> None:
    """Register both, the first one first. ``earnings_against.register_all`` calls it."""
    register(CALL_THIRD)
    register(CALL_SPECIAL)
