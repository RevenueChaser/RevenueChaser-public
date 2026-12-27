"""The third question on a call (#2719): what has been seen since the quarter ended, what does not repeat, and where in its guide
the company says it will land. The instructions and the check are in :mod:`rcdata.call_third`; no board reads the answers.

**The scope and the call** are those of ``earnings.call``; the message is that question's own call text without the release, with the
quarter's last day and the day of the report above it when Alpha Vantage's calendar names the call's quarter as the newest one. The
two days stay out of the staleness hash, so a calendar that comes later asks nothing again. The first pass over the held calls waits
for ``reread`` like every question. ``read`` on each answer says when it was read: R8 may use only what was read before the
company's next report. It is written by the writer of ``earnings.call`` (one Settings job for the four).
"""
from __future__ import annotations

from ... import call_third, read
from ..fundamentals import common
from . import earnings_call
from .questions import Input, Question, register

ID = "earnings.call_third"
#: ``evren.MIN_OUTPUT_TOKENS``; the longest of 60 took under 2,000 (27 Dec 2026).
MAX_TOKENS = 4_096


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    calls, whys = earnings_call.inputs(ciks)
    named = {cik: call.accession.partition("+")[0].rpartition(":")[::2] for cik, call in calls.items()}         # (ticker, quarter)
    days = {(str(r["ticker"]), str(r.get("latest_label") or "").strip().upper()): r
            for r in (read.fiscal_calendar([t for t, _q in named.values()]) if named else [])}
    out = {}
    for cik, call in calls.items():
        row = days.get(named[cik]) or {}
        message = call_third.build_user(call.text, earnings_call._day(row.get("latest_period_end")), earnings_call._day(row.get("latest_report_date")))
        out[common.norm_cik(cik)] = Input(accession=":".join(named[cik]), document="", filing_date=None, text=message, messages=(message,),
                                          hash_text=call_third.build_user(call.text), kind="call", form="transcript", report_date=call.report_date)
    return out, whys


EARNINGS_THIRD = Question(
    id=ID, owner="module_earnings_radar", system=call_third.SYSTEM, prompt_version=call_third.PROMPT_VERSION, scope=earnings_call.scope,
    inputs=inputs, parse=call_third.parse, check=call_third.check, provider=earnings_call.EARNINGS_CALL.provider,
    model=earnings_call.EARNINGS_CALL.model, max_calls=earnings_call.EARNINGS_CALL.max_calls, max_tokens=MAX_TOKENS,
    chunk_chars=earnings_call.EARNINGS_CALL.chunk_chars, order=earnings_call.ask_order, stamp_reading=True)


def register_all() -> None:
    """Register ``earnings.call_third``. ``rcdata.build`` calls it at import, after ``earnings_second.register_all``."""
    register(EARNINGS_THIRD)
