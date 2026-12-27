"""The question over two calls in a row (#2719): what the quarter before said that did not come true, what it called passing and is
there again, and what an analyst had to ask twice. The instructions and the check are in :mod:`rcdata.call_change`; no board reads the answers.

**The scope** is that of ``earnings.call``; a company without the call of the quarter before its newest one says so and is not asked
(3,115 of 3,497 held one on 27 Dec 2026). The message is the two calls' own turns, without a release. It is written by the writer of
``earnings.call`` (one Settings job for the four).

**No text is held between the plan and the asking**: two calls of 3,000 companies are 250 million characters, so ``inputs`` keeps each
message's hash and ``fill`` reads the two calls of the one company being asked.
"""
from __future__ import annotations

from dataclasses import replace

from ... import call_change, call_read, read
from .. import base
from ..fundamentals import common
from . import earnings_call
from .questions import Input, Question, register

ID = "earnings.call_change"
#: ``evren.MIN_OUTPUT_TOKENS``; the longest reply of 30 took under 2,000 (27 Dec 2026).
MAX_TOKENS = 4_096
#: Why a company has no input.
NO_PAIR, TOO_LONG = "no stored call of the quarter before", "the two calls are too long"


def quarter_before(label: str) -> str:
    n = earnings_call._quarter_number(label)
    return "" if n is None else f"{(n - 2) // 4}Q{(n - 2) % 4 + 1}"


def _pairs(ciks: list[str]) -> tuple[dict[str, tuple[Input, str]], dict[str, str]]:
    """``({cik: (the newest call's input, the message of both calls)}, why a company has none)``."""
    calls, whys = earnings_call.inputs(ciks)
    named = {cik: call.accession.partition("+")[0].rpartition(":")[::2] for cik, call in calls.items()}         # (ticker, quarter)
    by_quarter: dict[str, list[str]] = {}
    for ticker, quarter in named.values():
        by_quarter.setdefault(quarter_before(quarter), []).append(ticker)
    before = {}
    for quarter, tickers in by_quarter.items():
        if quarter:
            before.update(earnings_call._grouped(read.earnings_transcript(tickers, quarter), "ticker", str))
    out = {}
    for cik, call in calls.items():
        ticker, quarter = named[cik]
        if ticker not in before:
            whys[cik] = NO_PAIR
            continue
        message = call_change.build_user(call_read.build_user(ticker, quarter_before(quarter), before[ticker]), call.text)
        if len(message) > call_change.MAX_CHARS:
            whys[cik] = TOO_LONG
        else:
            out[cik] = (call, message)
    return out, whys


def inputs(ciks: list[str]) -> tuple[dict[str, Input], dict[str, str]]:
    out, whys = {}, {}
    for at in range(0, len(ciks), earnings_call.BATCH):
        pairs, why = _pairs(ciks[at:at + earnings_call.BATCH])
        whys.update(why)
        for cik, (call, message) in pairs.items():
            asked = Input(accession=call.accession.partition("+")[0], document="", filing_date=None, text=message, messages=(message,))
            out[cik] = Input(accession=asked.accession, document="", filing_date=None, text="", hash=EARNINGS_CHANGE.input_hash(asked),
                             kind="two calls", form="transcript", report_date=call.report_date)
    return out, whys


def fill(cik: str, inp: Input) -> Input:
    pairs, whys = _pairs([cik])
    if cik not in pairs:
        raise base.SourceError(f"{ID}: cik {cik}: {whys.get(cik, NO_PAIR)}; its calls changed during the run")
    message = pairs[cik][1]
    return replace(inp, text=message, messages=(message,))


EARNINGS_CHANGE = Question(
    id=ID, owner="module_earnings_radar", system=call_change.SYSTEM, prompt_version=call_change.PROMPT_VERSION, scope=earnings_call.scope,
    inputs=inputs, fill=fill, parse=call_change.parse, check=call_change.check, provider=earnings_call.EARNINGS_CALL.provider,
    model=earnings_call.EARNINGS_CALL.model, max_calls=earnings_call.EARNINGS_CALL.max_calls, max_tokens=MAX_TOKENS,
    chunk_chars=call_change.MAX_CHARS, order=earnings_call.ask_order, stamp_reading=True)


def register_all() -> None:
    """Register ``earnings.call_change``. ``rcdata.build`` calls it at import, after ``earnings_third.register_all``."""
    register(EARNINGS_CHANGE)
