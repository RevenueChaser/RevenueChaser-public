"""``earnings.against`` (#1932): the evidence against the quarter, read from the same call and release.

It reads exactly what ``earnings.call`` reads (:func:`earnings_call.scope`, :func:`earnings_call.inputs`), so a
call stored once is read both ways and a re-paired release re-asks both. The prompt, parse and check are in
:mod:`rcdata.against_read`; its writer is its own Settings job, ``sec_reads.earnings.against``. A DeepSeek run is
capped at :data:`MAX_CALLS` a run, on top of the day cap, like ``earnings.call``.
"""
from __future__ import annotations

from ... import against_read
from . import earnings_call
from .questions import Question, register, writer_for

ID = "earnings.against"
OWNER = "module_news"
MAX_CALLS = earnings_call.MAX_CALLS

EARNINGS_AGAINST = Question(
    id=ID, owner=OWNER, system=against_read.system_prompt(), prompt_version=against_read.PROMPT_VERSION,
    scope=earnings_call.scope, inputs=earnings_call.inputs, parse=against_read.parse, check=against_read.check,
    provider=writer_for(ID)[0], model=writer_for(ID)[1],
    max_calls=MAX_CALLS if writer_for(ID)[0] == "deepseek" else None, chunk_chars=earnings_call.call_read.MAX_CHARS,
    recheck_ok=True,
    max_tokens=4_000)   # -2 pass: 4 of 113 answers stopped at 3,000 output tokens and came back empty


def register_all() -> None:
    """Register ``earnings.against``. ``rcdata.build`` calls it at import, right after ``earnings_call``'s."""
    register(EARNINGS_AGAINST)
